"""Expectations that differ from what a test case's own source says: tests/expectations.yaml.

A Google Sheet row says in the sheet whether it is expected to pass NodeNorm and NameRes, and a
GitHub issue's assertions are expected to fail while it is open and pass once it is closed. Both
are statements about the test case. What a deployment actually does changes with every Babel
release, and this file records where the two disagree, each entry with a reason:

    google_sheet:
      nodenorm:                     # or nameres
        - row: 318
          query_id: "UMLS:C0000001" # and/or query_label, preferred_id: must match the row
          expect: fail              # or pass
          reason: NodeNorm ES returns null for a CURIE that NodeNorm Redis resolves
          issue: biothings/NodeNormalizationAPI#99    # optional: where the reason is tracked
          checked_on: 2026jul22     # the Babel release the ci target served when this entry was last checked
    github_issues:
      - issue: NCATSTranslator/Babel#900
        expect: pass
        reason: BabelTests pass; held open until the whole issue is verified
        checked_on: 2026jul22

The file is checked in, so it is trusted in the way tests/targets.ini is, but it decides which
tests are allowed to fail, so nothing in it is ignored: an unknown key, a missing reason or a
second entry for the same row is an error. The dashboard publishes every entry's reason, so a
reason may not link to a Google Sheet. docs/release-triage.md describes when to add and remove
entries.

This module only reads and checks the file. Applying an entry is done where the expectation is
set: GoogleSheetTestCases.test_rows() for sheet rows, tests/github_issues/test_github_issues.py
for issues.
"""

import re
from dataclasses import dataclass, field

import yaml

from ..services.service_checks import truncated_repr
from ..sources.github.github_issues_test_cases import _NoAliasSafeLoader
from .babel_release import babel_release_date

# What messages call the file. The library is handed its entries, not its path.
EXPECTATIONS_FILE = "tests/expectations.yaml"

# The target the file is kept for (docs/release-triage.md). Its entries apply on every target,
# so on any other one a test that does not do what its entry or source expects is a difference
# from this target, not a reason to change the file.
REFERENCE_TARGET = "ci"

# The services a sheet row is tested against, with the name each goes by in messages.
SHEET_SERVICES = {"nodenorm": "NodeNorm", "nameres": "NameRes"}

# The fields of an entry that are compared with its sheet row, with the sheet column and the
# TestRow attribute each is compared against. Rows are identified by position, so without these
# an inserted or deleted row would move every later override onto its neighbour.
SHEET_ROW_MATCH_FIELDS = {
    "query_id": ("Query ID", "QueryID"),
    "query_label": ("Query Label", "QueryLabel"),
    "preferred_id": ("Preferred ID", "PreferredID"),
}

# The pytest marker GoogleSheetTestCases.test_rows() puts on a row whose entry cannot be applied
# (it names different cells, or says what the sheet already says). tests/conftest.py fails any
# test carrying it.
EXPECTATION_PROBLEM_MARK = "expectation_problem"

# The pytest marker GoogleSheetTestCases.test_rows() puts on a row whose entry it applied, with
# "pass" or "fail". tests/conftest.py records it as the test's "row_expectation" property, so that
# release_triage can tell how a run read the row's outcome: the sheet's xfail and the entry's look
# alike, and the file may have changed since the run.
ROW_EXPECTATION_MARK = "row_expectation"

_EXPECT_VALUES = {"pass": True, "fail": False}
_COMMON_KEYS = {"expect", "reason", "checked_on"}
_SHEET_KEYS = _COMMON_KEYS | {"row", "issue"} | set(SHEET_ROW_MATCH_FIELDS)
_ISSUE_KEYS = _COMMON_KEYS | {"issue"}
# "org/repo#N". Each part is a disjoint character class or a literal, so nothing backtracks.
_ISSUE_ID_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+")


class ExpectationsError(ValueError):
    """tests/expectations.yaml could not be read, or holds something the loader rejects."""


@dataclass(frozen=True)
class SheetRowExpectation:
    """What one Google Sheet row is expected to do in one service, overriding the sheet."""

    service: str
    row: int
    expect_pass: bool
    reason: str
    checked_on: str
    query_id: str | None = None
    query_label: str | None = None
    preferred_id: str | None = None
    issue: str | None = None

    def mismatch(self, test_row) -> str | None:
        """
        Compare this entry with the sheet row it names.

        :param test_row: The TestRow at this entry's row number.
        :return: None if every matching field the entry gives equals the row's cell (ignoring
            surrounding whitespace), otherwise a description of the first one that does not.
        """
        for key, (column, attribute) in SHEET_ROW_MATCH_FIELDS.items():
            expected = getattr(self, key)
            if expected is None:
                continue
            actual = getattr(test_row, attribute).strip()
            if actual != expected.strip():
                # The cell is untrusted and the message reaches public Actions logs, so shorten it.
                return f"{column} is {truncated_repr(actual)}, not {expected.strip()!r}"
        return None


@dataclass(frozen=True)
class IssueExpectation:
    """What one GitHub issue's assertions are expected to do, overriding its open/closed state."""

    issue: str
    expect_pass: bool
    reason: str
    checked_on: str


@dataclass(frozen=True)
class Expectations:
    """Every entry in an expectations file. Build one with load_expectations()."""

    _sheet_rows: dict = field(default_factory=dict)
    _issues: dict = field(default_factory=dict)

    @classmethod
    def none(cls):
        """An Expectations with no entries, under which every test case keeps its own expectation."""
        return cls()

    def for_sheet_row(self, service: str, row: int) -> SheetRowExpectation | None:
        """
        :param service: "nodenorm" or "nameres".
        :param row: The row's number in the sheet (the header is row 1).
        :return: The entry for that row in that service, or None.
        """
        return self._sheet_rows.get(service, {}).get(row)

    def sheet_rows(self, service: str) -> list[SheetRowExpectation]:
        """Every sheet row entry for a service, in file order."""
        return list(self._sheet_rows.get(service, {}).values())

    def all_sheet_rows(self) -> list[SheetRowExpectation]:
        """Every sheet row entry, a service at a time, in file order."""
        return [entry for by_row in self._sheet_rows.values() for entry in by_row.values()]

    def for_issue(self, issue_id: str) -> IssueExpectation | None:
        """
        :param issue_id: An "org/repo#N" issue ID, in any case.
        :return: The entry for that issue, or None.
        """
        return self._issues.get(issue_id.lower())

    def issues(self) -> list[IssueExpectation]:
        """Every GitHub issue entry, in file order."""
        return list(self._issues.values())


def load_expectations(path, repositories=None) -> Expectations:
    """
    Read and check an expectations file.

    :param path: The file, normally tests/expectations.yaml.
    :param repositories: The "org/repo" names GitHub issue entries may name, normally the
        targets.ini Repositories list; None skips that check.
    :return: The file's entries.
    :raises ExpectationsError: If the file cannot be read, or anything in it is rejected. A
        missing file is an error rather than no entries, which would turn every override off
        silently, and so is one with neither top-level key, such as an empty one.
    """
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise ExpectationsError(f"{path} could not be read: {e}") from e
    return parse_expectations(text, repositories, source=str(path))


def parse_expectations(text: str, repositories=None, source: str = "expectations.yaml") -> Expectations:
    """
    Check the text of an expectations file and return its entries.

    :param text: The file's YAML.
    :param repositories: As for load_expectations().
    :param source: What to call the file in error messages.
    :raises ExpectationsError: On anything not described in this module's docstring.
    """

    def fail(where, problem):
        raise ExpectationsError(f"{source}: {where}: {problem}")

    try:
        # Not safe_load, which keeps the last of two equal keys: a reviewer would read one
        # `expect:` and the run would use the other.
        data = yaml.load(text, Loader=_NoAliasSafeLoader)
    except yaml.YAMLError as e:
        raise ExpectationsError(f"{source}: not valid YAML: {str(e)[:500]}") from e

    def mapping(value, where, allowed):
        if value is None:
            return {}
        if not isinstance(value, dict):
            fail(where, f"must be a mapping, not {type(value).__name__}")
        for key in value:
            if key not in allowed:
                fail(where, f"unknown key {key!r} (expected one of {sorted(allowed)})")
        return value

    def entries(value, where):
        if value is None:
            return []
        if not isinstance(value, list):
            fail(where, f"must be a list of entries, not {type(value).__name__}")
        return value

    def common(entry, where):
        """The expect, reason and checked_on of an entry already known to be a mapping with known keys."""
        if "expect" not in entry:
            fail(where, "needs 'expect'")
        expect = entry["expect"]
        if not isinstance(expect, str) or expect not in _EXPECT_VALUES:
            fail(where, f"'expect' must be 'pass' or 'fail', not {expect!r}")
        reason = entry.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            fail(where, "needs 'reason': a sentence saying why the expectation differs")
        if reason.strip().lower().startswith("todo"):
            fail(where, "'reason' still says TODO: say why the expectation differs")
        # The dashboard publishes every reason (generate_report.py), and neither Google Sheet may
        # be linked from a public page. Rejected here rather than there, so the unit test that
        # loads the checked-in file fails the pull request instead of the daily report.
        if "docs.google.com" in reason.lower():
            fail(where, "'reason' links to docs.google.com: name the Babel Validation Google Sheet, do not link it")
        if "checked_on" not in entry:
            fail(where, "needs 'checked_on': the Babel release the ci target served when this entry was last checked")
        checked_on = entry["checked_on"]
        if babel_release_date(checked_on) is None:
            fail(where, f"'checked_on' must be a Babel release such as '2026jul22', not {checked_on!r}")
        return _EXPECT_VALUES[expect], reason.strip(), checked_on

    def issue_id(value, where):
        if not isinstance(value, str) or not _ISSUE_ID_RE.fullmatch(value):
            fail(where, f"'issue' must look like 'org/repo#123', not {value!r}")
        return value

    data = mapping(data, "the file", {"google_sheet", "github_issues"})
    # A missing file is refused by load_expectations() because no entries would turn every
    # override off silently, and an emptied one, or one holding only comments, would do the
    # same. A file that really has no entries says so with a key: `github_issues: []`.
    if not data:
        fail(
            "the file",
            "has no 'google_sheet' or 'github_issues' key, as if emptied by mistake; "
            "a file with no entries says so with `github_issues: []`",
        )

    sheet_rows = {}
    services = mapping(data.get("google_sheet"), "google_sheet", set(SHEET_SERVICES))
    for service, service_entries in services.items():
        by_row = sheet_rows.setdefault(service, {})
        for index, entry in enumerate(entries(service_entries, f"google_sheet.{service}")):
            where = f"google_sheet.{service}[{index}]"
            if isinstance(entry, dict) and "row" in entry:
                where += f" (row {entry['row']!r})"
            entry = mapping(entry, where, _SHEET_KEYS)
            if "row" not in entry:
                fail(where, "needs 'row'")
            row = entry["row"]
            # Row 1 is the header. bool is an int in Python, and YAML reads `yes` as one.
            if isinstance(row, bool) or not isinstance(row, int) or row < 2:
                fail(where, f"'row' must be a row number in the sheet (2 or more), not {row!r}")
            expect_pass, reason, checked_on = common(entry, where)
            match_fields = {}
            for key in SHEET_ROW_MATCH_FIELDS:
                if key in entry:
                    value = entry[key]
                    if not isinstance(value, str) or not value.strip():
                        fail(where, f"{key!r} must be a non-empty string (quote it), not {value!r}")
                    match_fields[key] = value
            if not match_fields:
                fail(
                    where,
                    f"needs at least one of {sorted(SHEET_ROW_MATCH_FIELDS)}, to check that row "
                    f"{row} is still the row this entry was written for",
                )
            if row in by_row:
                fail(where, f"more than one entry for row {row} in {SHEET_SERVICES[service]}")
            by_row[row] = SheetRowExpectation(
                service=service,
                row=row,
                expect_pass=expect_pass,
                reason=reason,
                checked_on=checked_on,
                issue=issue_id(entry["issue"], where) if "issue" in entry else None,
                **match_fields,
            )

    allowed_repositories = None if repositories is None else {r.lower() for r in repositories}
    issues = {}
    for index, entry in enumerate(entries(data.get("github_issues"), "github_issues")):
        where = f"github_issues[{index}]"
        if isinstance(entry, dict) and "issue" in entry:
            where += f" ({entry['issue']!r})"
        entry = mapping(entry, where, _ISSUE_KEYS)
        if "issue" not in entry:
            fail(where, "needs 'issue'")
        issue = issue_id(entry["issue"], where)
        expect_pass, reason, checked_on = common(entry, where)
        repository = issue.partition("#")[0].lower()
        if allowed_repositories is not None and repository not in allowed_repositories:
            fail(
                where,
                f"{issue.partition('#')[0]!r} is not one of the Repositories in tests/targets.ini, "
                "so the GitHub issue tests never collect it",
            )
        if issue.lower() in issues:
            fail(where, f"more than one entry for issue {issue}")
        issues[issue.lower()] = IssueExpectation(
            issue=issue, expect_pass=expect_pass, reason=reason, checked_on=checked_on
        )

    return Expectations(sheet_rows, issues)
