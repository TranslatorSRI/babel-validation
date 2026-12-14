#
# release_triage.py - turn one target's pytest outcomes into a list of what to do about them.
#
# After a new Babel release reaches the ci target, sheet rows and issue assertions change
# outcome. This reads the JSONL that `pytest --report-jsonl` wrote for a run against that
# target and sorts every test that failed, errored or unexpectedly passed by what it calls for:
# an entry to add to tests/expectations.yaml, an entry to delete from it, an issue to look at,
# a regression to report, or a test someone has to read. It proposes the entries, with `reason: TODO` for a person to
# replace; the loader rejects TODO, so a proposal cannot be committed unexplained.
# docs/release-triage.md is the procedure this is one step of.
#
# Everything in the records is untrusted (sheet cells, issue bodies and service responses end
# up in IDs, properties and messages), so, as in generate_report.py, whose functions this
# uses, all text is escaped and truncated before it is printed, links come only from validated
# parts, and blocklist tests are counted but never described.
#
# Run as:
#   uv run python -m babel_validation.tools.release_triage \
#       --jsonl data/triage-2026jul22/ci.jsonl --target ci [--baseline older.jsonl]
#
# It exits 0 if nothing on the target needs attention, 1 if something does, and 2 if the file
# holds no results for the target at all.

import argparse
import collections
import json
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path

from babel_validation.core.babel_release import babel_release_date
from babel_validation.core.expectations import SHEET_SERVICES, Expectations, load_expectations
from babel_validation.tools.generate_report import (
    OUTCOME_SEVERITY,
    OUTCOMES_WITH_MESSAGES,
    annotate_result,
    classify_record,
    fetch_status,
    is_blocklist,
    parse_nodeid,
    read_targets,
    sanitize,
    service_links,
)

logger = logging.getLogger(__name__)

# The outcomes that mean a test needs attention; the rest (passed, xfailed, skipped) are as
# expected.
PROBLEM_OUTCOMES = ("failed", "xpassed", "error")

MAX_MESSAGE_CHARS = 320
MAX_MESSAGES = 3
MAX_KEY_CHARS = 300


def shorten(message: str, max_chars: int = MAX_MESSAGE_CHARS) -> str:
    """
    The first line of a failure message, sanitised, with its middle left out if it is long.

    The middle rather than the end, because a sheet row's message opens with what was queried
    and closes with what went wrong ("...but normalized to X, not expected identifier Y"), with
    the whole row in between.
    """
    lines = message.strip().splitlines()
    line = lines[0] if lines else ""
    if len(line) > max_chars:
        head = max_chars // 3
        line = line[:head] + " … " + line[-(max_chars - head) :]
    # Sanitised after cutting, so an escape sequence is never cut in half into something else.
    return sanitize(line, max_chars + 16)


def one_line(text, max_chars: int = MAX_MESSAGE_CHARS) -> str:
    """
    Untrusted text sanitised and kept to one line, for printing beside a test's label.

    sanitize() keeps newlines and tabs readable, so a Query Label with a newline in it would
    print as several lines, and could pass for a proposed entry just above the block people
    paste from. Escaping them keeps it on its own line, visibly.
    """
    return sanitize(text, max_chars).replace("\n", "\\n").replace("\t", "\\t")


@dataclass
class Item:
    """One test's result on the target: the worst outcome among its records."""

    key: str  # The node ID without tests/ and without the target, as generate_report keys it.
    outcome: str
    kind: str  # gsheet, issue, blocklist or other, from annotate_result().
    info: dict  # annotate_result()'s validated metadata: row, query_id, issue, source_url...
    props: dict  # The test's user properties, as recorded: untrusted.
    message: str | None = None  # Sanitised; None for blocklist tests and expected outcomes.

    @property
    def service(self) -> str | None:
        """ "nodenorm" or "nameres" for a sheet row's test, from the directory it lives in."""
        service = self.key.partition("/")[0]
        return service if service in SHEET_SERVICES else None

    @property
    def label(self) -> str:
        """What to call this test in a list. Only validated or sanitised text."""
        if self.kind == "gsheet":
            return f"{SHEET_SERVICES.get(self.service, self.service)} row {self.info['row']}"
        if self.kind == "issue":
            return self.info["issue"]
        return one_line(self.key, MAX_KEY_CHARS)


@dataclass
class Triage:
    """A target's problem tests, sorted by what each calls for."""

    target: str
    counts: collections.Counter = field(default_factory=collections.Counter)
    # Sheet rows with no entry, to give one.
    rows_to_expect_fail: list = field(default_factory=list)
    rows_to_expect_pass: list = field(default_factory=list)
    # Sheet rows whose entry already expects what they did: the run predates the entry.
    rows_with_newer_entries: list = field(default_factory=list)
    # Open issues whose assertions all pass, and closed ones with a failing assertion.
    issues_passing_while_open: list = field(default_factory=list)
    issues_failing_while_closed: list = field(default_factory=list)
    # Issues whose entry already expects what they did, but which ran without it.
    issues_with_newer_entries: list = field(default_factory=list)
    # (item, why) for entries that no longer hold.
    entries_to_delete: list = field(default_factory=list)
    # (item, why) for rows and issues with an `expect: pass` entry that fail again. The entry no
    # longer holds either, but deleting it makes the failure an expected one, so these are kept
    # apart from entries_to_delete: the regression has to be reported first.
    regressions: list = field(default_factory=list)
    # Issue tests that failed without getting as far as a failing assertion.
    issue_errors: list = field(default_factory=list)
    # Sheet rows that failed in setup, which is where a bad entry is reported.
    row_errors: list = field(default_factory=list)
    other: list = field(default_factory=list)
    blocklist: collections.Counter = field(default_factory=collections.Counter)

    @property
    def needs_attention(self) -> bool:
        return any(self.counts[outcome] for outcome in PROBLEM_OUTCOMES)


def read_jsonl(path) -> list:
    """Read one --report-jsonl file. A bad line is logged and skipped, as read_raw_records does."""
    records = []
    with open(path, encoding="utf-8") as f:
        for line_number, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
                if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                    raise ValueError("not a record object")
                records.append(record)
            except (json.JSONDecodeError, ValueError) as e:
                logger.warning("Skipping bad line %s:%d: %s", path, line_number, e)
    return records


def collect(records, target, targets, allowlist) -> dict:
    """
    Reduce raw records to one Item per test, for one target.

    A test with no target at all (the checks that every expectations.yaml entry names something)
    is kept too: it ran once for the whole run, and its failure is part of what the run found.

    :param records: Raw --report-jsonl records.
    :param target: The target to keep.
    :param targets: Every target name in targets.ini, so that 'ci' is not found in 'ci-nameres-es'.
    :param allowlist: The lower-cased Repositories allowlist.
    :return: {key: Item}, in the order tests first appear.
    """
    grouped = {}
    for record in records:
        key, record_target, rest = parse_nodeid(record["id"], targets)
        if record_target not in (target, "?"):
            continue
        grouped.setdefault(key, (rest, []))[1].append(record)

    items = {}
    for key, (rest, test_records) in grouped.items():
        outcome = max((classify_record(r) for r in test_records), key=lambda o: OUTCOME_SEVERITY[o])
        props = {}
        for record in test_records:
            if isinstance(record.get("props"), dict):
                props.update(record["props"])
        info = annotate_result(key, rest, props, allowlist)
        message = None
        # Blocklist messages are never shown: that sheet may not be public.
        if outcome in OUTCOMES_WITH_MESSAGES and not is_blocklist(key):
            # One record per failing subtest for a closed issue, so there may be many.
            messages = [str(r["msg"]) for r in test_records if str(r.get("msg") or "").strip()]
            if messages:
                message = " | ".join(shorten(m) for m in messages[:MAX_MESSAGES])
                if len(messages) > MAX_MESSAGES:
                    message += f" | … and {len(messages) - MAX_MESSAGES} more"
        items[key] = Item(key=key, outcome=outcome, kind=info["kind"], info=info, props=props, message=message)
    return items


def triage(items: dict, target: str, expectations: Expectations) -> Triage:
    """
    Sort a target's Items by what each calls for.

    :param items: collect()'s result.
    :param expectations: The entries currently in tests/expectations.yaml, which decide whether
        a changed outcome means "add an entry" or "delete the one that is there".
    """
    result = Triage(target=target)
    for item in items.values():
        result.counts[item.outcome] += 1
        if item.outcome not in PROBLEM_OUTCOMES:
            continue

        if item.kind == "blocklist":
            result.blocklist[item.outcome] += 1

        elif item.kind == "gsheet" and item.service:
            entry = expectations.for_sheet_row(item.service, item.info["row"])
            if item.outcome == "error":
                result.row_errors.append(item)
            elif entry is not None and entry.expect_pass == (item.outcome != "failed"):
                # The entry already expects this outcome, so the run predates the entry: it is the
                # one this row called for. A run made with the entry would have xfailed or passed.
                # Starting from the dashboard's raw-jsonl, which ran with main's file, hits this.
                result.rows_with_newer_entries.append(item)
            elif item.outcome == "failed":
                # Any entry left here expects a pass.
                if entry is not None:
                    result.regressions.append((item, "the entry expects a pass, but the row fails"))
                else:
                    result.rows_to_expect_fail.append(item)
            elif entry is not None:
                result.entries_to_delete.append((item, "the entry expects a failure, but the row now passes"))
            else:
                result.rows_to_expect_pass.append(item)

        elif item.kind == "issue":
            state = item.props.get("issue_state")
            # `issue_expectation` is the entry the run applied, which says how to read its
            # outcome; the file's entry now says whether what that outcome calls for is done yet.
            # A run older than the file (the dashboard's raw-jsonl) has none for an issue whose
            # entry was written since, and proposing that entry again would name the issue twice.
            expectation = item.props.get("issue_expectation")
            entry = expectations.for_issue(item.info["issue"])
            current = None if entry is None else ("pass" if entry.expect_pass else "fail")
            failing = item.props.get("issue_failing_assertions")
            has_failing_assertions = isinstance(failing, int) and not isinstance(failing, bool) and failing > 0
            if item.outcome == "xpassed":
                if expectation == "fail":
                    result.entries_to_delete.append(
                        (item, "the entry expects a failure, but every assertion now passes")
                    )
                elif current == "pass":
                    result.issues_with_newer_entries.append(item)
                else:
                    result.issues_passing_while_open.append(item)
            elif item.outcome == "failed" and has_failing_assertions and expectation == "pass":
                # Only an open issue can have an `expect: pass` entry: on a closed one it repeats
                # the state, and the test fails before any assertion runs.
                result.regressions.append((item, "the entry expects a pass, but an assertion fails"))
            elif item.outcome == "failed" and has_failing_assertions and expectation != "fail" and state == "closed":
                # Not one with an `expect: fail` entry: its failing assertions xfail, so a failure
                # is an outage or a broken assertion after them, and it already has its entry.
                if current == "fail":
                    result.issues_with_newer_entries.append(item)
                else:
                    result.issues_failing_while_closed.append(item)
            else:
                result.issue_errors.append(item)

        else:
            result.other.append(item)
    return result


def diff_runs(before: dict, after: dict) -> dict:
    """
    Compare two runs of the same target.

    :param before: collect()'s result for the earlier run.
    :param after: collect()'s result for the later one.
    :return: {(outcome before, outcome after): [Item from the later run, or the earlier one for
        a test that is gone]}, for every test whose outcome differs. A test in only one run has
        "absent" for the other.
    """
    changes = {}
    for key in list(after) + [k for k in before if k not in after]:
        old = before[key].outcome if key in before else "absent"
        new = after[key].outcome if key in after else "absent"
        if old != new:
            changes.setdefault((old, new), []).append(after.get(key) or before[key])
    return changes


def _yaml_string(value) -> str:
    """A string as a double-quoted YAML scalar. JSON's string syntax is valid YAML."""
    return json.dumps(value, ensure_ascii=False)


def proposed_row_entry(item: Item, expect: str, since: str) -> list:
    """
    The lines of a tests/expectations.yaml entry for a sheet row, with `reason: TODO`.

    The cells the entry is matched on come from the test's recorded properties. A cell that
    sanitising would change (a control character, or more than 200 characters) cannot be written
    here faithfully, so it is left out; if that leaves none, the proposal says so and the entry
    has to be written by hand.
    """
    match_lines = []
    for prop in ("query_id", "query_label", "preferred_id"):
        value = item.props.get(prop)
        if isinstance(value, str) and value.strip() and sanitize(value, 200) == value:
            match_lines.append(f"      {prop}: {_yaml_string(value.strip())}")
    # The Preferred ID is only needed for a row with neither a Query ID nor a Query Label.
    if len(match_lines) > 1:
        match_lines = [line for line in match_lines if not line.startswith("      preferred_id:")]
    lines = []
    if item.message:
        lines.append(f"    # {item.message}")
    if item.info.get("source_url"):
        lines.append(f"    # Source: {item.info['source_url']}")
    if not match_lines:
        lines.append(
            f"    # Row {item.info['row']}: its cells cannot be written here safely. Write this entry by hand."
        )
        return lines
    lines.append(f"    - row: {item.info['row']}")
    lines.extend(match_lines)
    lines.extend([f"      expect: {expect}", "      reason: TODO", f"      since: {since}"])
    return lines


def proposed_issue_entry(item: Item, expect: str, since: str) -> list:
    """The lines of a tests/expectations.yaml entry for a GitHub issue, with `reason: TODO`."""
    lines = [f"  # {item.message}"] if item.message else []
    lines.extend(
        [f"  - issue: {item.info['issue']}", f"    expect: {expect}", "    reason: TODO", f"    since: {since}"]
    )
    return lines


def render(result: Triage, since: str | None) -> str:
    """
    The triage as text, ending with the entries it proposes for tests/expectations.yaml.

    :param since: The Babel release the target serves, to stamp proposed entries with. None
        leaves `since: TODO`, which the loader rejects, so it has to be filled in.
    """
    out = []
    total = sum(result.counts.values())
    out.append(f"Triage of {total:,} tests on {result.target}" + (f" (Babel {since})" if since else ""))
    since = since or "TODO"
    out.append("  " + " · ".join(f"{outcome} {result.counts[outcome]:,}" for outcome in OUTCOME_SEVERITY))
    if not result.needs_attention:
        out.append("")
        out.append(f"Nothing needs attention: {result.target} is clear.")
        return "\n".join(out) + "\n"

    def section(title, advice, items, describe=lambda item: item.message):
        if not items:
            return
        out.append("")
        out.append(f"== {title}: {len(items)}")
        out.extend(f"   {line}" for line in advice)
        for item in items:
            extra = [one_line(item.info[k]) for k in ("query_id", "query_label", "category") if item.info.get(k)]
            link = item.info.get("source_url")
            out.append(
                f"   - {item.label}" + (f"  ({'; '.join(extra)})" if extra else "") + (f"  {link}" if link else "")
            )
            description = describe(item)
            if description:
                out.append(f"       {description}")

    section(
        "Sheet rows that fail but are expected to pass",
        [
            "Find out why (the row's source issue, another target, the other backend), then add an",
            "`expect: fail` entry with that reason. If the service is simply wrong and about to be",
            "fixed, leave the row failing instead.",
        ],
        result.rows_to_expect_fail,
    )
    section(
        "Sheet rows that pass but are expected to fail",
        ["Add an `expect: pass` entry saying what fixed them."],
        result.rows_to_expect_pass,
    )
    section(
        "Sheet rows that already have the entry they call for",
        ["The run predates the entry. Rerun with the current tests/expectations.yaml to confirm."],
        result.rows_with_newer_entries,
    )
    section(
        "Open issues whose assertions all pass",
        [
            "Do NOT close them from here: passing assertions do not show the whole issue is fixed, and",
            "an upstream report may need closing with it. Add an `expect: pass` entry, which keeps the",
            "issue on the list of ones to verify and close.",
        ],
        result.issues_passing_while_open,
    )
    section(
        "Closed issues with a failing assertion",
        [
            "Either the fix is merged but not in this Babel release (add an `expect: fail` entry saying",
            "so), or the bug is back (say so on the issue; reopening it is a maintainer's decision).",
        ],
        result.issues_failing_while_closed,
    )
    section(
        "Issues that already have the entry they call for",
        ["The run predates the entry. Rerun with the current tests/expectations.yaml to confirm."],
        result.issues_with_newer_entries,
    )
    if result.regressions:
        out.append("")
        out.append(
            f"== Rows and issues that passed under an `expect: pass` entry and fail again: {len(result.regressions)}"
        )
        for line in (
            "A regression: an earlier release fixed these, and this one broke them again. Find out what",
            "changed and tell the maintainer, drafting a comment on the issue (for a row, its Source",
            "issue) for them to post. Only then delete the entry: deleting it alone makes the failure an",
            "expected one, an XFAIL, and nobody hears of the regression.",
        ):
            out.append(f"   {line}")
        for item, why in result.regressions:
            out.append(
                f"   - {item.label}: {why}" + (f"  {item.info['source_url']}" if item.info.get("source_url") else "")
            )
            if item.message:
                out.append(f"       {item.message}")
    if result.entries_to_delete:
        out.append("")
        out.append(f"== Entries in tests/expectations.yaml to delete: {len(result.entries_to_delete)}")
        for item, why in result.entries_to_delete:
            out.append(f"   - {item.label}: {why}")
    section(
        "Sheet rows that failed before they ran",
        ["Usually an entry in tests/expectations.yaml that no longer matches its row; the message says."],
        result.row_errors,
    )
    section(
        "Issue tests that failed without reaching a failing assertion",
        [
            "An assertion the issue's body gets wrong, an entry that repeats the issue's state, or an",
            "outage. Fix the issue body or the entry; these are not findings about Babel.",
        ],
        result.issue_errors,
    )
    section(
        "Other tests",
        [
            "Read each one. A legitimate data change means updating the test; a bug means a strict xfail",
            "with a narrow raises= tied to an issue; a fix in a newer service version means a version gate.",
        ],
        result.other,
    )
    if result.blocklist:
        out.append("")
        counted = ", ".join(f"{count} {outcome}" for outcome, count in sorted(result.blocklist.items()))
        out.append(f"== Blocklist tests: {counted} (details are withheld; run tests/nameres/test_blocklist.py)")

    row_proposals = {service: [] for service in SHEET_SERVICES}
    for expect, items in (("fail", result.rows_to_expect_fail), ("pass", result.rows_to_expect_pass)):
        for item in items:
            row_proposals[item.service].extend(proposed_row_entry(item, expect, since))
    issue_proposals = []
    for item in result.issues_passing_while_open:
        issue_proposals.extend(proposed_issue_entry(item, "pass", since))
    for item in result.issues_failing_while_closed:
        issue_proposals.extend(proposed_issue_entry(item, "fail", since))
    if any(row_proposals.values()) or issue_proposals:
        out.append("")
        out.append("== Proposed entries for tests/expectations.yaml")
        out.append("   Merge these into the file, replacing every TODO with the reason; the loader rejects TODO.")
        out.append("")
        if any(row_proposals.values()):
            out.append("google_sheet:")
            for service, lines in row_proposals.items():
                if lines:
                    out.append(f"  {service}:")
                    out.extend(lines)
        if issue_proposals:
            out.append("github_issues:")
            out.extend(issue_proposals)
    return "\n".join(out) + "\n"


def render_changes(changes: dict) -> str:
    """diff_runs()'s result as text: each change of outcome, with the tests that made it."""
    if not changes:
        return "\n== Since the baseline: no test changed outcome.\n"
    out = ["", f"== Since the baseline: {sum(len(items) for items in changes.values())} tests changed outcome"]
    for (old, new), items in sorted(changes.items(), key=lambda change: (-len(change[1]), change[0])):
        out.append(f"   {old} → {new}: {len(items)}")
        described = [item for item in items if item.kind != "blocklist"]
        out.extend(f"     - {item.label}" for item in described)
        if len(described) < len(items):
            out.append(f"     - {len(items) - len(described)} blocklist tests (details are withheld)")
    return "\n".join(out) + "\n"


def current_babel_release(config, target) -> str | None:
    """The Babel release a target's NodeNorm /status reports, or None if it cannot be read."""
    section = config[target]
    _, status_url = service_links(section.get("NodeNormURL"), section.get("NodeNormBackend"))
    release = fetch_status(status_url, "nodenorm").get("babel_version")
    return release if babel_release_date(release) else None


def main(argv=None):
    logging.basicConfig(level=logging.ERROR)
    parser = argparse.ArgumentParser(
        description="Sort one target's pytest outcomes by what to do about them, and propose "
        "entries for tests/expectations.yaml. See docs/release-triage.md."
    )
    parser.add_argument("--jsonl", required=True, help="The file pytest --report-jsonl wrote for the run")
    parser.add_argument("--target", default="ci", help="The target to triage (default: ci)")
    parser.add_argument("--targets-ini", default="tests/targets.ini", help="Path to targets.ini")
    parser.add_argument("--expectations", default="tests/expectations.yaml", help="Path to expectations.yaml")
    parser.add_argument("--baseline", default=None, help="An earlier run's JSONL, to list what changed since")
    parser.add_argument(
        "--since",
        default=None,
        help="The Babel release to stamp proposed entries with (default: what the target's NodeNorm /status reports)",
    )
    args = parser.parse_args(argv)

    targets, allowlist, config = read_targets(args.targets_ini)
    if args.target not in targets:
        parser.error(f"--target {args.target!r} is not one of {targets} in {args.targets_ini}")
    if args.since is not None and babel_release_date(args.since) is None:
        parser.error(f"--since {args.since!r} is not a Babel release name such as 2026jul22")
    expectations = load_expectations(args.expectations, allowlist)

    items = collect(read_jsonl(args.jsonl), args.target, targets, allowlist)
    if not any(item.props.get("target") == args.target for item in items.values()):
        print(f"{Path(args.jsonl).name} holds no results for target {args.target!r}.", file=sys.stderr)
        return 2

    # Fetched only when there is something to stamp, so a clear run needs no network.
    result = triage(items, args.target, expectations)
    since = args.since or (current_babel_release(config, args.target) if result.needs_attention else None)
    sys.stdout.write(render(result, since))
    if args.baseline:
        before = collect(read_jsonl(args.baseline), args.target, targets, allowlist)
        sys.stdout.write(render_changes(diff_runs(before, items)))
    return 1 if result.needs_attention else 0


if __name__ == "__main__":
    sys.exit(main())
