#
# review_drafts.py - which of the assertions that a model drafted are any good? A person decides.
#
# draft_assertions.py compares a model's assertions with the maintainer's, which shows agreement and
# not whether either is right. This tool lists every separate statement (claims.py) that anyone made
# about each report, one row each, for a person to answer one question about: does it follow from the
# report? Both things worth knowing about a model come from those answers:
#   - usable: of the statements it wrote, how many follow from the report
#   - complete: of all the statements that follow from the report, how many it made
#
# `build` writes two files:
#   - --review, a CSV to edit in any spreadsheet application. `follows_from_report` takes one of VERDICTS,
#     and blank means not reviewed yet. That column and `notes` are the reviewer's: no agent
#     fills them in, or a model would be marking its own kind of work. If the reviewer asks an agent for a
#     recommendation, it goes in `notes` and the verdict stays blank. Building again keeps both columns, and
#     never drops a row that has either, so a new model's drafts add only what nobody has judged.
#     A row can be added by hand for a statement that nobody made.
#   - --reports, a Markdown page with each report as the models saw it, to read beside the CSV.
#
# A row is read by its `statement`, which has the names of its identifiers, and known by its `assertion`,
# the exact text that is run and that verdicts are matched on: names change from one release to the next.
# `not_in_original_report` and the reports page's list of unused identifiers compare text and are not verdicts.
# Both use the report as the models were given it, from before any assertion was added to it, and not the
# issue as it is today, which `url` opens.
#
# `names` saves what Babel's downloads call the review's CURIEs, for `build --names` to use where no
# Babel release names one (babel_names.py).
#
# `extract` saves what an older Babel build, restored from backup, holds about the review's CURIEs, so
# that `build --extract` can add a column for a release that NodeNorm no longer serves (babel_build.py).
#
# `check` compares an edited CSV with the last commit, for changes to anything but the reviewer's columns.
# Run it before `build`, which writes most columns again but takes a row whose `issue` or `assertion`
# changed for one that the reviewer added.
#
# `score` prints the two numbers for each writer from an edited CSV.
#
# What the other columns do and do not mean:
#   - A writer's column is `yes` if it made the statement, and `implied` if the statement must hold
#     whenever what it did write holds: implied() has the rules. A statement that is only implied
#     counts towards complete, not towards usable.
#   - `result_<release>` is whether the assertion passes on that Babel release today. It does not say
#     whether the assertion is right: one that describes an unfixed problem should fail. NodeNorm ES
#     answers for each release it holds, and an extract for one it does not; NameRes serves one, so its
#     assertions are `n/a` on the others.
#     `unclear` is one that depends on which of two cliques an old build's NodeNorm used for a CURIE.
#     `invalid` is an assertion that can never pass, such as one with a malformed CURIE.
#   - Nothing is built for a pull request, so a fix shows only from the first release that contains it,
#     which is `fix_in_build`. GitHub is asked whether that release contains the merge, because a
#     release's name is not a cut-off date. Babel records both a tag and a code version for each
#     build, and the answer is `unclear` where they disagree or one is missing.
#
# Reports, assertions and what the services return are untrusted (see AGENTS.md, "Untrusted Input").
# Both files are meant to be committed, so Google links are replaced in them (links.py) and characters
# that do not print are escaped, and a cell that a spreadsheet would run as a formula is quoted.
#
# Needs GITHUB_TOKEN, as assertion_authors.py does. Run as:
#   uv run python -m babel_validation.tools.review_drafts build \
#       --draft opus=docs/draft-assertions/2026dec22/draft-assertions-opus.json \
#       --draft sonnet=docs/draft-assertions/2026dec22/draft-assertions-sonnet.json \
#       --review docs/draft-assertions/2026dec22/review.csv --reports docs/draft-assertions/2026dec22/reports.md
#   uv run python -m babel_validation.tools.review_drafts score docs/draft-assertions/2026dec22/review.csv

import argparse
import collections
import csv
import datetime
import io
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

import requests
import yaml

from babel_validation.assertions import ASSERTION_HANDLERS, CONFLATIONS_KEY, NameResTest
from babel_validation.core.babel_release import babel_release_date
from babel_validation.core.testrow import TestStatus
from babel_validation.services.nameres import CachedNameRes
from babel_validation.services.nodenorm import CONFLATION_FLAGS, CachedNodeNorm, ConflatedNodeNorm, ReleaseNodeNorm
from babel_validation.services.service_checks import (
    biolink_model_version,
    get_status,
    offered_babel_releases,
    parse_babel_version,
)
from babel_validation.sources.github.github_issues_test_cases import _NoAliasSafeLoader
from babel_validation.tools.assertion_authors import GitHub, check_can_write, get_token
from babel_validation.tools.babel_build import BuildNodeNorm, NotExtracted, ancestors_in, extract
from babel_validation.tools.babel_names import find_names
from babel_validation.tools.claims import claim_key, claim_text, claims, curie_key, parse, percent_decoded
from babel_validation.tools.draft_assertions import _spellings_in
from babel_validation.tools.draft_assertions import curies as curies_in
from babel_validation.tools.generate_report import read_targets
from babel_validation.tools.links import link_warnings, without_google_links

# Right about the issue, but because of something that the models were not given: a comment, or text added later.
SUPPORTED_ELSEWHERE = ("yes, from comment", "yes for full text, but not the original report")
# The reporter asked for the opposite, and may be the one who is wrong.
OPPOSITE = "opposite, might be right"
VERDICTS = ("yes", *SUPPORTED_ELSEWHERE, OPPOSITE, "no", "unsure", "")
# The note on a row whose verdict came from the maintainer's rule and not from reading it (docs/draft-assertions).
MARKED_BY_RULE = "same as the maintainer's"
MAINTAINER = "maintainer"
STATEMENT = "statement (both conflations unless noted)"
# In the file, the writers come after these, then the results, ISSUE_COLUMNS and `assertion`.
REVIEW_COLUMNS = ("issue", "url", STATEMENT, "follows_from_report", "notes", "not_in_original_report")
# Earlier names of columns: a copy that was open in a spreadsheet when one changed is saved with the old name.
RENAMED_COLUMNS = {"not_in_report": "not_in_original_report"}
ISSUE_COLUMNS = ("issue_state", "fix_in_build")
# The columns that the reviewer fills in.
ANSWER_COLUMNS = ("follows_from_report", "notes")
# What read_review() cannot do without. The rest is written again by every build.
NEEDED_COLUMNS = {"issue", "assertion", *ANSWER_COLUMNS}
RESULT_PREFIX = "result_"
BIOLINK_MODEL_URL = "https://raw.githubusercontent.com/biolink/biolink-model/{version}/biolink-model.yaml"
BABEL = "NCATSTranslator/Babel"
CURIES_PER_REQUEST = 200
# An identifier without its prefix is still recognisable at this length: C0650607, but not the 77 of CHEBI:77.
RECOGNISABLE = 5
# Some of CHEBI's names are systematic ones of hundreds of characters.
LONGEST_NAME = 90


def implied(claim: tuple, written: set[tuple]) -> bool:
    """
    Whether a claim must hold whenever all of the `written` claims do.

    Only what follows whatever Babel says, so a false `implied` cannot hide a statement that a writer
    left out. A type or a label is never implied: a conflation can change either.
    """
    name, conflations, *params = claim_key(claim)
    others = [claim_key(other) for other in written]
    if name == "resolveswith":
        # Whatever shares a clique still does with more conflations on. Groups that have a CURIE in
        # common are one group.
        reached = set()
        groups = [o[2] for o in others if o[0] == name and o[1] <= conflations]
        [wanted] = params
        frontier = {next(iter(wanted))} if wanted else set()
        while frontier - reached:
            reached |= frontier
            frontier = set().union(*(group for group in groups if group & reached))
        return bool(wanted) and wanted <= reached
    if name == "doesnotresolvewith":
        # Whatever is separate still is with fewer conflations on. Only for the same CURIEs, as
        # the assertion says that they are not all the same, not that every two of them differ.
        return any(o[0] == name and o[1] >= conflations and o[2:] == tuple(params) for o in others)
    if name in ("resolves", "doesnotresolve"):
        # Conflations join cliques; they do not decide whether a CURIE is in one.
        if any(o[0] == name and o[2:] == tuple(params) for o in others):
            return True
        [curie] = params
        return name == "resolves" and any(
            (o[0] == "resolveswith" and curie in o[2])
            or (o[0] == "resolveswithtype" and curie == o[3])
            or (o[0] == "haslabel" and curie == o[2])
            for o in others
        )
    return False


def _params(claim: tuple) -> list[str]:
    """A claim's params as a flat list, without its conflations."""
    return [p for param in claim[2:] for p in (sorted(param) if isinstance(param, frozenset) else [param])]


def _curies(claim: tuple) -> list[str]:
    """The CURIEs that a claim is about."""
    return ASSERTION_HANDLERS[claim[0]].curie_params(_params(claim))


def statement(claim: tuple, describe) -> str:
    """
    A claim for a person to read, with what `describe` says about each CURIE after it.

    Conflations are named only if they are not both on, as STATEMENT says, and before the CURIEs, where
    a narrow column does not hide them.
    """
    name, conflations, *_ = claim
    handler, params = ASSERTION_HANDLERS[name], _params(claim)

    def named(curie):
        return f"{curie} {describe(curie)}"

    start = handler.display_name()
    if handler.TAKES_CONFLATIONS and conflations != frozenset(CONFLATION_FLAGS):
        start += f" ({' + '.join(sorted(conflations))} only)" if conflations else " (no conflation)"
    if name in ("resolves", "doesnotresolve", "resolveswith", "doesnotresolvewith"):
        return f"{start} {', '.join(map(named, params))}"
    if name == "resolveswithtype":
        return f"{start} {named(params[1])} is a {params[0]}"
    if name == "haslabel":
        return f'{start} {params[0]} is labelled "{params[1]}"'
    if name == "searchbyname":
        return f'{start} "{params[0]}" finds {named(params[1])}'
    if name == "shouldnothavesynonym":
        return f'{start} {named(params[0])} does not have the synonym "{params[1]}"'
    return claim_text(claim)


def _public_text(item: dict) -> str:
    return percent_decoded(f"{item['title']}\n{item['report']}")


def _mentions(text: str, curie: str) -> bool:
    """Whether a report, with no percent-encoding, has a CURIE, or its identifier without the prefix."""
    if _spellings_in(text, curie):
        return True
    local = curie.partition(":")[2]
    if len(local) < RECOGNISABLE:
        return False
    # A number after another prefix is another vocabulary's.
    before = r"(?<![A-Za-z0-9:])" if local.isdigit() else r"(?<![A-Za-z0-9])"
    return bool(re.search(rf"{before}{re.escape(local)}(?![A-Za-z0-9])", text, re.IGNORECASE))


def _unused(text: str, used: set[str]) -> list[str]:
    """The identifiers in a report that are not among the `used` CURIEs, whatever prefix each is given."""
    bare = {f"UMLS:{concept}" for concept in re.findall(r"(?<![A-Za-z0-9])C\d{7}(?![A-Za-z0-9])", text)}
    known = {curie_key(curie).partition(":")[2] for curie in used}
    found = {}
    for curie in sorted(curies_in(text)) + sorted(bare):
        local = curie_key(curie).partition(":")[2]
        # One with no digit is an RDF property or the like, and one with a slash is part of a URL.
        if local not in known and any(c.isdigit() for c in local) and "/" not in local:
            found.setdefault(local, curie)
    return sorted(found.values())


def _quoted(name: str) -> str:
    return f'"{name if len(name) <= LONGEST_NAME else name[: LONGEST_NAME - 1] + "…"}"'


class Runner:
    """Runs claims against one target's services, remembering what went wrong in `errors`."""

    def __init__(
        self,
        nodenorm,
        nameres,
        nameres_release: str | None,
        builds: dict[str, BuildNodeNorm] | None = None,
        names: dict | None = None,
    ):
        """
        :param builds: the releases to answer from an extract of the build's files, not from NodeNorm.
        :param names: what save_names() saved, for the CURIEs that no release names.
        """
        self.nodenorm = nodenorm
        self.nameres = nameres
        self.nameres_release = nameres_release
        self.builds = builds or {}
        self.errors: list[str] = []
        self.not_extracted: set[str] = set()
        self.use_names(names or {"looked_for": [], "names": {}})
        self.names_not_looked_for: set[str] = set()

    def use_names(self, saved: dict) -> None:
        self.names = {curie_key(curie): found["name"] for curie, found in saved["names"].items()}
        self.names_looked_for = set(map(curie_key, saved["looked_for"]))

    def warm(self, all_claims, releases: list[str]) -> None:
        """Ask NodeNorm about every CURIE in a few large requests, so that run() and describe() need none."""
        wanted = {frozenset(CONFLATION_FLAGS): set()}
        for claim in all_claims:
            curies = _curies(claim)
            wanted[frozenset(CONFLATION_FLAGS)].update(curies)
            wanted.setdefault(claim[1], set()).update(curies)
        for release in releases:
            if release in self.builds:
                continue
            for conflations, curies in wanted.items():
                nodenorm = ConflatedNodeNorm(ReleaseNodeNorm(self.nodenorm, release), conflations)
                ordered = sorted(curies)
                for start in range(0, len(ordered), CURIES_PER_REQUEST):
                    try:
                        nodenorm.normalize_curies(ordered[start : start + CURIES_PER_REQUEST])
                    except Exception as error:
                        # run() asks again for each claim, and reports what still fails.
                        print(f"Warning: a bulk request failed ({type(error).__name__}).", file=sys.stderr)

    def run(self, claim: tuple, release: str) -> str:
        """
        pass, fail, error, invalid (it can never pass), n/a (nothing to ask on this release) or unclear.

        Only a restored build can be `unclear`: it has a CURIE in two cliques, and the result depends on
        which of them NodeNorm would have used.
        """
        if release not in self.builds:
            return self._run_on(ReleaseNodeNorm(self.nodenorm, release), claim, release)
        curies = _curies(claim)
        results = {self._run_on(nodenorm, claim, release) for nodenorm in self.builds[release].readings(curies)}
        return results.pop() if len(results) == 1 else "unclear"

    def _run_on(self, nodenorm, claim: tuple, release: str) -> str:
        name, conflations = claim[:2]
        handler = ASSERTION_HANDLERS[name]
        params = _params(claim)
        if handler.TAKES_CONFLATIONS:
            params.append(f"{CONFLATIONS_KEY}={'+'.join(sorted(conflations)) or 'none'}")
        if handler.why_rejected(params):
            return "invalid"
        try:
            if isinstance(handler, NameResTest):
                if release != self.nameres_release:
                    return "n/a"
                results = list(handler.test_with_nameres([params], nodenorm, self.nameres))
            else:
                results = list(handler.test_with_nodenorm([params], nodenorm))
        except NotExtracted as error:
            self.not_extracted.add(str(error))
            return "n/a"
        except Exception as error:
            # The type and claim only: the message can hold anything a service returned.
            self.errors.append(f"{claim_text(claim)!r} on {release}: {type(error).__name__}")
            return "error"
        if not results:
            return "n/a"
        return "pass" if all(result.status == TestStatus.Passed for result in results) else "fail"

    def describe(self, curie: str, releases: list[str]) -> str:
        """
        A CURIE's own name, or that it has none and which clique it is in.

        The name is from the newest release that has one for it, then from Babel's downloads.
        """
        clique = None
        for release in reversed(releases):
            nodenorm = ConflatedNodeNorm(
                self.builds.get(release) or ReleaseNodeNorm(self.nodenorm, release), CONFLATION_FLAGS
            )
            try:
                node = nodenorm.normalize_curie(curie)
            except NotExtracted:
                self.not_extracted.add(curie)
                continue
            except Exception as error:
                self.errors.append(f"the name of {curie!r} on {release}: {type(error).__name__}")
                return "(error)"
            if not node:
                continue
            for identifier in node.get("equivalent_identifiers") or []:
                # Babel repeats some identifiers as their own labels.
                label = identifier.get("label")
                own = curie_key(identifier.get("identifier", "")) == curie_key(curie)
                if own and label and curie_key(label) != curie_key(curie).partition(":")[2]:
                    return _quoted(label)
            clique = clique or node["id"].get("label")
        if curie_key(curie) in self.names:
            return _quoted(self.names[curie_key(curie)])
        if curie_key(curie) not in self.names_looked_for:
            self.names_not_looked_for.add(curie)
        return f"(no name; in the {_quoted(clique)} clique)" if clique else "(no name)"


def _issue_name(item: dict) -> str:
    return f"{item['repository'].rpartition('/')[2]}#{item['number']}"


def _printable(text: str, keep: str = "") -> str:
    return "".join(c if c.isprintable() or c in keep else repr(c)[1:-1] for c in text)


def _cell(text: str) -> str:
    """Text from outside as a cell: a leading apostrophe is what stops a spreadsheet running a formula."""
    text = _printable(text)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@") else text


def _claim_in(text: str) -> tuple | None:
    """The one claim that a row's assertion makes, or None if it is not one the harness could run."""
    parsed = parse(text if "{{" in text else f"{{{{BabelTest|{text}}}}}", "a row of the review")
    found = [] if parsed["unknown"] else list(claims(parsed["assertions"]))
    return found[0] if len(found) == 1 else None


def build_rows(items, drafts, earlier, releases, run, describe, states) -> list[dict]:
    """
    The rows of the review: one for each statement that anyone made about each issue.

    :param items: the issues, as draft_assertions.py records them.
    :param drafts: for each model, the text it drafted for each issue's URL.
    :param earlier: read_review()'s rows, whose verdicts, notes and added rows are kept.
    :param run: called with a claim and a release, for its result.
    :param describe: called with a CURIE, for what to say about it in a statement.
    :param states: for each issue's URL, its ISSUE_COLUMNS.
    """
    names = [_issue_name(item) for item in items]
    unknown = sorted({row["issue"] for row in earlier} - set(names))
    if unknown:
        sys.exit(f"The review has rows for issues with no draft: {unknown!r}")
    rows = []
    for item, name in zip(items, names, strict=True):
        texts = {MAINTAINER: "\n".join(item["reference"])} | {
            model: text[item["url"]] for model, text in drafts.items()
        }
        written = {writer: claims(parse(text, name)["assertions"]) for writer, text in texts.items()}
        # One row for each statement, in the spelling of the first to write it.
        statements = {}
        for found in written.values():
            for claim in sorted(found, key=claim_text):
                if claim[0] in ASSERTION_HANDLERS:
                    statements.setdefault(claim_key(claim), claim)
        by_text = {_cell(claim_text(claim)): key for key, claim in statements.items()}

        report = _public_text(item)

        def row_for(assertion, claim, verdict="", notes="", typed="", item=item, name=name, written=written, report=report):  # fmt: skip
            row = {"issue": name, "url": item["url"], STATEMENT: _cell(statement(claim, describe)) if claim else typed}
            row["follows_from_report"], row["notes"] = verdict, notes
            absent = [curie for curie in _curies(claim) if not _mentions(report, curie)] if claim else []
            row["not_in_original_report"] = _cell(", ".join(sorted(absent)))
            for writer, found in written.items():
                same = claim and claim_key(claim) in set(map(claim_key, found))
                row[writer] = "yes" if same else "implied" if claim and implied(claim, found) else ""
            for release in releases:
                row[f"{RESULT_PREFIX}{release}"] = run(claim, release) if claim else "n/a"
            row |= {column: _cell(states[item["url"]][column]) for column in ISSUE_COLUMNS}
            return row | {"assertion": assertion}

        judged, kept = {}, []
        for row in earlier:
            if row["issue"] != name:
                continue
            # In a row that the reviewer added, the assertion can be in either column, or be plain English.
            typed = row.get(STATEMENT, "")
            assertion = row["assertion"] or (typed if _claim_in(typed) else "")
            typed = typed or assertion
            claim = _claim_in(assertion)
            if not claim and assertion == typed:
                assertion = ""
            key = by_text.get(assertion) or (claim and claim_key(claim))
            entered = (row["follows_from_report"], row["notes"])
            if key in statements:
                if any(entered) and judged.setdefault(key, entered) != entered:
                    sys.exit(f"The review judges one statement twice, differently: {name}, {assertion!r}")
            elif any(entered) or not any(row[writer] for writer in writers_of(row)):
                kept.append((assertion, claim, *entered, typed))
        for key, claim in sorted(statements.items(), key=lambda entry: claim_text(entry[1])):
            rows.append(row_for(_cell(claim_text(claim)), claim, *judged.get(key, ())))
        rows.extend(row_for(*entry) for entry in kept)
    return rows


def writers_of(row: dict) -> list[str]:
    """The columns that say who wrote a statement, which are all that have no other meaning."""
    # A review saved before it had statements has `labels`, and may still be open in a spreadsheet.
    others = (*REVIEW_COLUMNS, *ISSUE_COLUMNS, "assertion", "labels")
    return [c for c in row if c not in others and not c.startswith(RESULT_PREFIX)]


def read_review(path: Path) -> list[dict]:
    """The rows of a review, as a spreadsheet application may have saved it. Exits on a bad verdict."""
    return _review_in(path.read_bytes(), str(path))


def _review_in(saved: bytes, source: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(saved.decode("utf-8-sig"), newline=""))
    missing = NEEDED_COLUMNS - set(reader.fieldnames or ())
    if missing:
        sys.exit(f"{source} is not a review: it has no column {sorted(missing)!r}")
    rows = []
    for row in reader:
        row = {RENAMED_COLUMNS.get(column, column): value or "" for column, value in row.items() if column}
        if not any(value.strip() for value in row.values()):
            continue
        row["follows_from_report"] = row["follows_from_report"].strip().lower()
        if row["follows_from_report"] not in VERDICTS:
            verdict = row["follows_from_report"][:100]
            sys.exit(
                f"{source}, line {reader.line_num}: follows_from_report is {verdict!r}, not one of {VERDICTS[:-1]!r}"
            )
        rows.append(row)
    return rows


def _row_name(row: dict) -> str:
    return f"{row['issue']!r} {row['assertion'] or row.get(STATEMENT, '')!r}"


def edits(before: list[dict], after: list[dict]) -> dict:
    """
    What a reviewer changed in a review.

    `new` is how many verdicts there are where there was none, `answers` lists the verdicts and notes that
    were there and are now different, `added` the rows that the reviewer added, and `problems` everything
    that a reviewer has no reason to change. The order of rows and columns does not matter.
    """
    found = {"new": 0, "answers": [], "added": [], "problems": []}
    columns = [column for column in before[0] if column in after[0]]
    if lost := [column for column in before[0] if column not in after[0]]:
        found["problems"].append(f"no column {', '.join(map(repr, lost))}")

    def identity(row):
        return row["issue"], row["assertion"]

    left = {}
    for row in after:
        left.setdefault(identity(row), []).append(row)
    pairs, unmatched = [], []
    for row in before:
        same = left.pop(identity(row), [])
        if len(same) > 1:
            found["problems"].append(f"{_row_name(row)}: there are {len(same)} rows for it")
        if same:
            pairs.append((row, same[0]))
        else:
            unmatched.append(row)
    others = [row for rows in left.values() for row in rows]
    for row in unmatched:
        # One whose issue or assertion was changed still says the same thing in its other columns.
        alike = [o for o in others if sum(row[c] != o[c] for c in columns if c not in ANSWER_COLUMNS) == 1]
        if alike:
            others.remove(alike[0])
            pairs.append((row, alike[0]))
        else:
            found["problems"].append(f"{_row_name(row)}: this row is gone, or more than one of its cells changed")
    for old, new in pairs:
        for column in columns:
            if old[column] == new[column]:
                continue
            change = f"{_row_name(old)}: {column} was {old[column]!r}, and is {new[column]!r}"
            if column not in ANSWER_COLUMNS:
                found["problems"].append(change)
            elif old[column]:
                found["answers"].append(change)
            elif column == "follows_from_report":
                found["new"] += 1
    found["added"] = [f"{_row_name(row)}: {row['follows_from_report'] or 'no verdict'}" for row in others]
    return found


def check(args) -> int:
    """Compare a review with its last committed version, and fail if anything but the answers changed."""
    path = args.review.resolve()
    committed = subprocess.run(
        ["git", "-C", str(path.parent), "show", f"HEAD:./{path.name}"], capture_output=True, check=False
    )
    if committed.returncode:
        sys.exit(f"{args.review} is not in the last commit, so there is nothing to compare it with")
    after = read_review(args.review)
    if not after:
        sys.exit(f"{args.review} has no rows")
    found = edits(_review_in(committed.stdout, f"{args.review} in the last commit"), after)
    print(f"{found['new']} new verdicts")
    for heading, key in (
        ("Answers that were already there and changed", "answers"),
        ("Rows added", "added"),
        ("Changes to what is not yours to fill in", "problems"),
    ):
        if found[key]:
            print(f"{heading}: {len(found[key])}")
            for line in found[key]:
                print(f"  {line}")
    return 1 if found["problems"] else 0


def write_review(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def report_section(item: dict, filed: str, rows: list[dict]) -> str:
    """One issue's part of the reports page: the report as the models saw it, its statements, and what they leave out."""
    report = _printable(f"{item['title']}\n\n{item['report']}".replace("\r\n", "\n"), keep="\n\t").rstrip("\n")
    statements = "\n".join(row[STATEMENT] for row in rows)
    # Longer than any run of backticks in the text, so that nothing in it can end the block.
    longest = max(map(len, re.findall("`+", report + statements)), default=0)
    fence = "`" * max(3, longest + 1)
    used = {curie for row in rows if (claim := _claim_in(row["assertion"])) for curie in _curies(claim)}
    # A CURIE has no backtick or line break, so each can be shown as code.
    unused = ", ".join(f"`{curie}`" for curie in _unused(_public_text(item), used))
    return (
        f"## {_issue_name(item)}\n\nFiled {filed}: <{item['url']}>\n\n{fence}text\n{report}\n{fence}\n\n"
        f"Statements to judge:\n\n{fence}text\n{statements}\n{fence}\n"
        + (f"\nIn the report, but no statement uses them: {unused}\n" if unused else "")
    )


def issue_state(state: str, closer: dict | None) -> str:
    """How an issue stands, and how it was last closed. `closer` is from issue_facts()."""
    if not closer:
        return state.lower()
    pull_request, commit = closer.get("pull_request"), closer.get("commit")
    if pull_request:
        number = f"{pull_request['repository']['name']}#{pull_request['number']}"
        how = f"{number}, merged {(pull_request['mergedAt'] or 'never')[:10]}"
    elif commit:
        how = f"commit {commit[:9]}, {closer['closedAt'][:10]}"
    else:
        how = None
    if state == "OPEN":
        return f"open, reopened after {how}" if how else "open, reopened"
    return f"closed by {how}" if how else f"closed by hand {closer['closedAt'][:10]}"


def fix_in_build(releases: list[str], in_releases: dict[str, bool | None]) -> str:
    """The first of these releases that contains a fix, naming any before it that we cannot tell about."""
    unclear = []
    for release in releases:
        if in_releases[release] is False:
            unclear = []  # If this release lacks it, so does every one before.
        if in_releases[release]:
            return "; ".join([release, *([f"unclear for {', '.join(unclear)}"] if unclear else [])])
        if in_releases[release] is None:
            unclear.append(release)
    return f"unclear for {', '.join(unclear)}" if unclear else "none yet"


ISSUE_FIELDS = """
  createdAt state
  timelineItems(itemTypes: [CLOSED_EVENT], last: 1) { nodes { ... on ClosedEvent {
    createdAt
    closer {
      __typename
      ... on PullRequest { ...fix }
      ... on Commit { oid associatedPullRequests(first: 1) { nodes { ...fix } } }
    }
  } } }
"""
FIX_FRAGMENT = """
fragment fix on PullRequest { number createdAt mergedAt mergeCommit { oid } repository { name nameWithOwner } }
"""
CONTAINS_QUERY = """
query($owner: String!, $name: String!, $tag: String!, $commit: String!) {
  repository(owner: $owner, name: $name) { ref(qualifiedName: $tag) { compare(headRef: $commit) { status } } }
}
"""
MANIFEST_QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    object(expression: "HEAD:releases/releases.yaml") { ... on Blob { text } }
  }
}
"""


class Releases:
    """Which Babel releases contain a commit, asking GitHub once for each pair."""

    def __init__(self, github: GitHub):
        self.github = github
        owner, _, name = BABEL.partition("/")
        self.babel = {"owner": owner, "name": name}
        manifest = github.graphql(MANIFEST_QUERY, self.babel)["repository"]["object"]
        entries = yaml.load(manifest["text"], Loader=_NoAliasSafeLoader)["releases"]
        self.code_versions = {entry["id"]: entry.get("babel") for entry in entries}
        self.answers = {}

    def _tag_contains(self, tag: str, commit: str) -> bool | None:
        if (tag, commit) not in self.answers:
            variables = self.babel | {"tag": f"refs/tags/{tag}", "commit": commit}
            ref = self.github.graphql(CONTAINS_QUERY, variables)["repository"]["ref"]
            # The commit is compared with the tag, so it is behind the tag that contains it.
            self.answers[tag, commit] = ref and ref["compare"]["status"] in ("BEHIND", "IDENTICAL")
        return self.answers[tag, commit]

    def contains(self, release: str, pull_request: dict) -> bool | None:
        """
        Whether a build has a merged pull request. None if its tag and the code version in its release
        notes disagree, or one is missing, unless the build is older than the pull request.
        """
        if babel_release_date(release) < datetime.date.fromisoformat(pull_request["createdAt"][:10]):
            return False
        commit = pull_request["mergeCommit"]["oid"]
        code_version = self.code_versions.get(release)
        if not isinstance(code_version, str):
            return None
        answers = {self._tag_contains(release, commit), self._tag_contains(code_version, commit)}
        return answers.pop() if len(answers) == 1 else None


def issue_facts(items: list[dict], releases: list[str]) -> dict[str, dict]:
    """For each issue's URL, its ISSUE_COLUMNS and the date it was `filed`, from GitHub."""
    github = GitHub(get_token())
    babel = Releases(github)
    facts = {}
    for repository in sorted({item["repository"] for item in items}):
        owner, _, name = repository.partition("/")
        ours = [item for item in items if item["repository"] == repository]
        numbered = " ".join(
            f"i{int(item['number'])}: issueOrPullRequest(number: {int(item['number'])}) {{ "
            f"... on Issue {{ {ISSUE_FIELDS} }} ... on PullRequest {{ createdAt state }} }}"
            for item in ours
        )
        query = f"query($owner: String!, $name: String!) {{ repository(owner: $owner, name: $name) {{ {numbered} }} }}"
        answer = github.graphql(query + FIX_FRAGMENT, {"owner": owner, "name": name})["repository"]
        for item in ours:
            node = answer[f"i{item['number']}"]
            if node is None:
                sys.exit(f"GitHub returned nothing for {item['url']!r}")
            closer, fix = _closer(node), ""
            pull_request = closer and closer["pull_request"]
            if pull_request and pull_request["repository"]["nameWithOwner"] != BABEL:
                fix = "not a Babel change"
            elif pull_request and pull_request["mergeCommit"]:
                fix = fix_in_build(releases, {release: babel.contains(release, pull_request) for release in releases})
            facts[item["url"]] = {
                "issue_state": issue_state(node["state"], closer),
                "fix_in_build": fix,
                "filed": node["createdAt"][:10],
            }
    return facts


def _closer(node: dict) -> dict | None:
    """What last closed an issue: the pull request or, failing that, the commit, if it was either."""
    events = [event for event in node.get("timelineItems", {}).get("nodes", []) if event]
    if not events:
        return None
    closer = events[-1]["closer"] or {}
    found = {"closedAt": events[-1]["createdAt"], "pull_request": None, "commit": None}
    if closer.get("__typename") == "PullRequest":
        found["pull_request"] = closer
    elif closer.get("__typename") == "Commit":
        found["pull_request"] = next(iter(closer["associatedPullRequests"]["nodes"]), None)
        found["commit"] = closer["oid"]
    return found


def load_drafts(paths: dict[str, Path]) -> tuple[list[dict], dict[str, dict[str, str]]]:
    """The issues, and each model's text for each. Exits unless every run was about the same assertions."""
    items, drafts = None, {}
    for model, path in paths.items():
        ran = without_google_links(json.loads(path.read_text(encoding="utf8"))["items"])
        about = [(item["url"], item["report"], item["reference"]) for item in ran]
        items = items or ran
        if about != [(item["url"], item["report"], item["reference"]) for item in items]:
            sys.exit(f"{path} is about other reports or assertions than the first --draft: --rescore both first.")
        drafts[model] = {item["url"]: item["draft"]["text"] or "" for item in ran}
        failed = [item["url"] for item in ran if parse(item["draft"]["text"], item["url"])["error"]]
        if failed:
            print(f"Warning: {model}'s drafts for {failed!r} do not parse, so they have no rows.", file=sys.stderr)
    return items, drafts


def _target(targets_ini: str, target: str):
    targets, _, config = read_targets(targets_ini)
    if target not in targets:
        sys.exit(f"No target {target!r} in {targets_ini}: it has {targets!r}")
    return config[target]


def connect(targets_ini: str, target: str) -> tuple[Runner, list[str]]:
    """A Runner for a target, and the Babel releases it can be asked about, oldest first."""
    info = _target(targets_ini, target)
    releases = sorted(offered_babel_releases(info)[1], key=babel_release_date)
    nameres_release = parse_babel_version(*get_status(info, "NameResURL"))
    nodenorm, nameres = CachedNodeNorm.from_url(info["NodeNormURL"]), CachedNameRes.from_url(info["NameResURL"])
    return Runner(nodenorm, nameres, nameres_release), releases


def biolink_model(targets_ini: str, target: str) -> tuple[str, dict]:
    """The Biolink Model that a target's NodeNorm loads: its version, and the parsed model."""
    version = "v" + ".".join(map(str, biolink_model_version(_target(targets_ini, target))))
    response = requests.get(BIOLINK_MODEL_URL.format(version=version), timeout=60)
    response.raise_for_status()
    return version, yaml.load(response.text, Loader=_NoAliasSafeLoader)


def _curies_in_review(path: Path) -> set[str]:
    made = [claim for row in read_review(path) if (claim := _claim_in(row["assertion"] or row.get(STATEMENT, "")))]
    return {curie for claim in made for curie in _curies(claim)}


def _check_can_save(out: Path) -> None:
    """Fail now if a command could not save its output, as finding out at its end would lose up to ten minutes."""
    without_google_links("")  # raises if a sheet ID in .env is malformed
    check_can_write(out)


def save_names(args) -> int:
    """Save what Babel's downloads call every CURIE in a review."""
    curies = _curies_in_review(args.review)
    _check_can_save(args.out)
    # The reports as filed, not the reports page: its statements have names that came from here.
    items = json.loads(args.draft.read_text(encoding="utf8"))["items"]
    names = find_names(args.downloads, curies, "\n".join(map(_public_text, items)))
    record = without_google_links({"looked_for": sorted(curies), "names": names})
    args.out.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf8")
    for warning in link_warnings([record]):
        print(f"Warning, check before committing: {warning}", file=sys.stderr)
    print(
        f"Wrote {len(names)} names to {args.out}. {len(curies) - len(names)} of {len(curies)} CURIEs have none there:"
    )
    print(f"  {', '.join(map(ascii, sorted(curies - names.keys())))}")
    return 0


def extract_build(args) -> int:
    """Save what a build restored from backup holds about every CURIE in a review."""
    if not babel_release_date(args.release):
        sys.exit(f"{args.release!r} is not a Babel release name such as '2022dec2'")
    curies = _curies_in_review(args.review)
    _check_can_save(args.out)
    version, model = biolink_model(args.targets_ini, args.target)
    found = extract(args.build, curies)
    types = sorted({clique["type"] for clique in found["cliques"]})
    ancestors = {biolink_type: ancestors_in(model, biolink_type) for biolink_type in types}
    record = {"release": args.release, "biolink_model": version, "ancestors": ancestors} | found
    record = without_google_links(record)
    args.out.write_text(json.dumps(record, indent=1) + "\n", encoding="utf8")

    holding = {}
    for clique in record["cliques"]:
        for identifier in clique["identifiers"]:
            holding.setdefault(identifier["i"].upper(), []).append(clique["compendium"])
    absent = [curie for curie in record["looked_for"] if curie.upper() not in holding]
    for warning in link_warnings([record]):
        print(f"Warning, check before committing: {warning}", file=sys.stderr)
    for curie, compendia in holding.items():
        if len(compendia) > 1:
            print(f"{curie!a} is in {len(compendia)} cliques, in {', '.join(compendia)}: results may be unclear")
    print(f"Read {', '.join(record['compendia'])}")
    print(f"Conflations: {', '.join(record['conflations'])}")
    print(f"Wrote {len(record['cliques'])} cliques to {args.out}. {len(absent)} of {len(curies)} CURIEs are in none:")
    print(f"  {', '.join(map(ascii, absent))}")
    return 0


def load_builds(paths: list[Path], offered: list[str]) -> dict[str, BuildNodeNorm]:
    """For each release that extract_build() saved, what answers for it."""
    builds = {}
    for path in paths:
        build = BuildNodeNorm(json.loads(path.read_text(encoding="utf8")))
        if build.release in (*offered, *builds):
            sys.exit(f"{path} is a second source of answers for Babel {build.release}")
        builds[build.release] = build
    return builds


REPORTS_HEADER = """\
# The reports behind the drafted assertions

Each report as the models were given it: the title it was filed under and its text before any assertion was
added. Read it beside the rows for the same issue in [`{review}`](./{review}), where the verdicts go. The
[README](./README.md) says how.

This page is written by `review_drafts build` (`src/babel_validation/tools/review_drafts.py`), so edits to it
are lost.
"""


def build(args) -> int:
    paths = {}
    for draft in args.draft:
        model, separator, path = draft.partition("=")
        if not separator or not re.fullmatch(r"[a-z0-9.-]+", model) or model in (*paths, MAINTAINER):
            sys.exit(f"--draft takes a new lower-case name for the model and a file, as opus=FILE, not {draft!r}")
        paths[model] = Path(path)
    items, drafts = load_drafts(paths)
    # Now, because finding out at the end would lose every answer from GitHub and the services.
    check_can_write(args.review, "--review")
    check_can_write(args.reports, "--reports")
    earlier = without_google_links(read_review(args.review)) if args.review.exists() else []
    runner, releases = connect(args.targets_ini, args.target)
    runner.builds = load_builds(args.extract, releases)
    if args.names:
        runner.use_names(json.loads(args.names.read_text(encoding="utf8")))
    releases = sorted([*releases, *runner.builds], key=babel_release_date)
    facts = issue_facts(items, releases)

    texts = [
        text for item in items for text in ("\n".join(item["reference"]), *(d[item["url"]] for d in drafts.values()))
    ]
    known = {c for text in texts for c in claims(parse(text, "x")["assertions"]) if c[0] in ASSERTION_HANDLERS}
    runner.warm(known, releases)
    rows = build_rows(
        items,
        drafts,
        earlier,
        releases,
        run=runner.run,
        describe=lambda curie: runner.describe(curie, releases),
        states=facts,
    )
    rows = without_google_links(rows)
    sections = [
        report_section(item, facts[item["url"]]["filed"], [r for r in rows if r["url"] == item["url"]])
        for item in items
    ]
    page = without_google_links("\n".join([REPORTS_HEADER.format(review=args.review.name), *sections]))

    write_review(args.review, rows)
    args.reports.write_text(page, encoding="utf8")
    for warning in link_warnings([rows, page]):
        print(f"Warning, check before committing: {warning}", file=sys.stderr)
    for error in runner.errors:
        print(f"Error: could not run {error}", file=sys.stderr)
    if runner.not_extracted:
        print(
            f"Warning: n/a on a restored build, which was not searched for {sorted(runner.not_extracted)!r}: "
            "extract it again",
            file=sys.stderr,
        )
    if args.names and runner.names_not_looked_for:
        unknown = sorted(runner.names_not_looked_for)
        print(f"Warning: {args.names} was made without {unknown!r}: run `names` again", file=sys.stderr)
    print(f"Wrote {len(rows)} rows about {len(items)} issues to {args.review}, on Babel {', '.join(releases)}")
    return 1 if runner.errors else 0


def _share(rows: list[dict], counted) -> tuple[int, int]:
    return sum(1 for row in rows if counted(row)), len(rows)


def _mean_by_issue(rows: list[dict], counted) -> float | None:
    issues = dict.fromkeys(row["issue"] for row in rows)
    shares = [_share([row for row in rows if row["issue"] == issue], counted) for issue in issues]
    return statistics.mean(some / total for some, total in shares) if shares else None


def score(rows: list[dict]) -> dict:
    """
    How usable and how complete each writer's statements are, by the reviewer's verdicts.

    Each is counted over all the rows, as (how many, of how many), and as the mean of each issue's
    share, because an issue that lists 25 identifiers has 25 rows. `unsure` and blank count for nothing.

    Only a plain `yes` is usable, or counts towards complete, because the models saw nothing but the original
    report. `supported` also counts the statements that something else on the issue supports.
    """
    verdicts = [row["follows_from_report"] for row in rows]
    result = {
        "rows": len(rows),
        "judged": sum(1 for verdict in verdicts if verdict not in ("unsure", "")),
        "unsure": verdicts.count("unsure"),
        "blank": verdicts.count(""),
        "writers": {},
    }
    supported = [row for row in rows if row["follows_from_report"] == "yes"]
    for writer in writers_of(rows[0]) if rows else []:
        written = [row for row in rows if row[writer] == "yes"]
        wrote = [row for row in written if row["follows_from_report"] not in ("unsure", "")]

        def follows(row):
            return row["follows_from_report"] == "yes"

        def holds(row):
            return row["follows_from_report"] in ("yes", *SUPPORTED_ELSEWHERE)

        def made(row, writer=writer):
            return row[writer] in ("yes", "implied")

        result["writers"][writer] = {
            "verdicts": dict(collections.Counter(row["follows_from_report"] for row in written)),
            "supported": _share(wrote, holds),
            "supported_by_issue": _mean_by_issue(wrote, holds),
            "usable": _share(wrote, follows),
            "usable_by_issue": _mean_by_issue(wrote, follows),
            "complete": _share(supported, made),
            "complete_by_issue": _mean_by_issue(supported, made),
        }
    return result


def redundancy(rows: list[dict]) -> dict:
    """
    How many rows say no more than another row about the same issue does, by implied().

    `left` is how many rows there are without them, and `left_ignoring_conflations` how many if the same
    statement with other conflations were one row too. `under_a_yes` is how the reviewer judged the rows that
    a row with a `yes` implies: whether that `yes` could have stood for them. It leaves out those marked by rule.
    """
    implied_rows, under, merged = 0, collections.Counter(), 0
    for issue in dict.fromkeys(row["issue"] for row in rows):
        about = [(row, _claim_in(row["assertion"])) for row in rows if row["issue"] == issue]
        merged += sum(1 for _, claim in about if not claim)
        about = [(row, claim) for row, claim in about if claim]
        for row, claim in about:
            broader = [other for other, says in about if other is not row and implied(claim, {says})]
            implied_rows += bool(broader)
            judged = row["follows_from_report"] and row["notes"] != MARKED_BY_RULE
            if judged and any(other["follows_from_report"] == "yes" for other in broader):
                under[row["follows_from_report"]] += 1
        plain = {claim_key(same): same for _, claim in about for same in [(claim[0], frozenset(), *claim[2:])]}
        merged += sum(
            1
            for key, claim in plain.items()
            if not any(other != key and implied(claim, {says}) for other, says in plain.items())
        )
    return {
        "implied": implied_rows,
        "left": len(rows) - implied_rows,
        "left_ignoring_conflations": merged,
        "under_a_yes": dict(under),
    }


def print_score(args) -> int:
    rows = read_review(args.review)
    result = score(rows)
    print(
        f"{result['judged']} of {result['rows']} rows judged, {result['unsure']} unsure, {result['blank']} not reviewed"
    )

    def show(result, measures):
        for writer, measured in result["writers"].items():
            found = measured["verdicts"]
            counts = ", ".join(f"{found[v]} {v or 'not reviewed'}" for v in VERDICTS if v in found)
            print(f"{writer} wrote {sum(found.values())}: {counts}")
            for measure in measures:
                some, total = measured[measure]
                share = f"{some}/{total} = {some / total:.0%}, by issue {measured[f'{measure}_by_issue']:.0%}" if total else "nothing judged"  # fmt: skip
                print(f"  {measure}: {share}")

    show(result, ("usable", "supported", "complete"))
    one_by_one = [row for row in rows if row["notes"] != MARKED_BY_RULE and row["follows_from_report"]]
    if by_rule := sum(row["notes"] == MARKED_BY_RULE for row in rows):
        # Those rows are what a model shares with the maintainer, so without them `complete` would say nothing.
        print(f"\nWithout the {by_rule} rows marked by rule, the {len(one_by_one)} judged one by one:")
        show(score(one_by_one), ("usable", "supported"))
    repeats = redundancy(rows)
    under = ", ".join(f"{count} {verdict}" for verdict, count in repeats["under_a_yes"].items()) or "none"
    print(
        f"\n{repeats['implied']} rows say no more than another row about the same issue. Without them there are "
        f"{repeats['left']}, or {repeats['left_ignoring_conflations']} if conflations are ignored too.\n"
        f"Where the other row is a yes, and this one was read and not marked by rule: {under}"
    )
    if result["unsure"] or result["blank"]:
        print("These will change as the remaining rows are judged.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="List drafted assertions for a person to judge, and score them.")
    commands = parser.add_subparsers(required=True)
    builder = commands.add_parser("build", help="write the review, keeping the verdicts already in it, and the reports")
    builder.add_argument("--draft", required=True, action="append", metavar="MODEL=FILE", help="from draft_assertions")
    builder.add_argument("--review", required=True, type=Path, help="the CSV to write, or to bring up to date")
    builder.add_argument("--reports", required=True, type=Path, help="the Markdown page of reports to write")
    builder.add_argument(
        "--extract", default=[], action="append", type=Path, metavar="FILE", help="an older release, from extract"
    )
    builder.add_argument(
        "--names", type=Path, metavar="FILE", help="names for CURIEs that Babel has none for, from names"
    )
    builder.set_defaults(command=build)
    namer = commands.add_parser("names", help="save what Babel's downloads call a review's CURIEs")
    namer.add_argument("--downloads", required=True, type=Path, help="the babel_downloads/ of a Babel checkout")
    namer.add_argument("--review", required=True, type=Path, help="the CSV whose CURIEs to look for")
    namer.add_argument("--draft", required=True, type=Path, help="any model's drafts, for the reports they are about")
    namer.add_argument("--out", required=True, type=Path, help="the JSON file to write, for build --names")
    namer.set_defaults(command=save_names)
    extractor = commands.add_parser("extract", help="save what an old Babel build holds about a review's CURIEs")
    extractor.add_argument("--build", required=True, type=Path, help="a directory with its compendia/ and conflation/")
    extractor.add_argument("--release", required=True, help="the Babel release it is, such as 2022dec2")
    extractor.add_argument("--review", required=True, type=Path, help="the CSV whose CURIEs to look for")
    extractor.add_argument("--out", required=True, type=Path, help="the JSON file to write, for build --extract")
    extractor.set_defaults(command=extract_build)
    for command in (builder, extractor):
        command.add_argument("--target", default="prod", help="whose services, or whose Biolink Model, to use")
        command.add_argument("--targets-ini", default="tests/targets.ini")
    checker = commands.add_parser("check", help="list what changed in a review since it was last committed")
    checker.add_argument("review", type=Path)
    checker.set_defaults(command=check)
    scorer = commands.add_parser("score", help="print how usable and how complete each writer's assertions are")
    scorer.add_argument("review", type=Path)
    scorer.set_defaults(command=print_score)
    args = parser.parse_args(argv)
    return args.command(args)


if __name__ == "__main__":
    sys.exit(main())
