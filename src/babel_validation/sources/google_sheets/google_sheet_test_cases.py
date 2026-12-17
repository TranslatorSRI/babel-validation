# We store Babel test cases in the Babel Validation Google Sheet.
#
# The sheet ID is deliberately not checked in: it is the capability that grants
# access to the sheet, so it lives in the BABEL_VALIDATION_SHEET_ID environment
# variable (via .env locally, a repository secret in GitHub Actions) and must
# never appear in the code, the Git history, or anything we publish.
#
# This library contains classes and methods for accessing those test cases.
import csv
import io
from collections import Counter

import pytest
from _pytest.mark import ParameterSet

from ...core.expectations import (
    EXPECTATION_PROBLEM_MARK,
    EXPECTATIONS_FILE,
    ROW_EXPECTATION_MARK,
    SHEET_SERVICES,
    Expectations,
    SheetRowExpectation,
)
from ...core.testrow import TestRow
from . import fetch_sheet_csv


class GoogleSheetTestCases:
    """
    A class wrapping a Google Sheet that contains test cases.
    """

    def __str__(self):
        # No sheet ID here: this string ends up in assertion messages and pytest
        # output, which the dashboard publishes.
        return f"Google Sheet Test Cases ({len(self.rows)} test cases)"

    def __init__(self, google_sheet_id=None, cache_ttl_seconds: int = 3600):
        """Create a Google Sheet test case.

        :param google_sheet_id: The Google Sheet identifier to download test cases from. Defaults to
            the BABEL_VALIDATION_SHEET_ID environment variable (loaded from .env if present).
        :param cache_ttl_seconds: How long a cached download stays valid. pytest deletes the cache at the
            start of every run (see tests/conftest.py), so this TTL mainly protects other consumers
            (e.g. csv-to-babeltests) from reading stale data forever.
        """

        # The ID is deliberately not kept on the instance: nothing reads it, and
        # this object's str() ends up in assertion messages the dashboard publishes.
        self.csv_content = fetch_sheet_csv(
            "BABEL_VALIDATION_SHEET_ID",
            "Tests",
            sheet_id=google_sheet_id,
            cache_ttl_seconds=cache_ttl_seconds,
        )

        self.rows = []
        with io.StringIO(self.csv_content) as f:
            reader = csv.DictReader(f)
            for row in reader:
                self.rows.append(row)

    def test_rows(
        self,
        test_id_prefix: str,
        test_nodenorm: bool = False,
        test_nameres: bool = False,
        expectations: Expectations | None = None,
    ) -> list[ParameterSet]:
        """
        self.rows is the raw list of rows we got back from the Google Sheets. This method transforms that into
        a list of TestRows.

        :param test_id_prefix: The prefix for the row ID.
        :param expectations: Entries from tests/expectations.yaml, which override the sheet's own
            "Passes in NodeNorm" / "Passes in NameRes" cell for the rows they name. None leaves
            every row to the sheet.

        :return: A list of TestRows for the rows in this file.
        """

        wanted = {"nodenorm": test_nodenorm, "nameres": test_nameres}

        trows = []
        for row_count, row in self._numbered_rows():
            row_id = f"{test_id_prefix}:row={row_count}"
            tr = TestRow.from_data_row(row)
            for service in SHEET_SERVICES:
                if wanted[service]:
                    entry = expectations.for_sheet_row(service, row_count) if expectations else None
                    marks = tuple(_row_marks(tr, row_count, service, entry))
                    trows.append(pytest.param(tr, marks=marks, id=row_id))

        return trows

    def unmatched_expectations(self, expectations: Expectations) -> list[SheetRowExpectation]:
        """
        Return the sheet entries in `expectations` that name a row test_rows() generates no test
        for: a blank row, or one past the end of the sheet. Nothing else would report them, since
        an entry is otherwise only looked at when its row's test is built.
        """
        rows = {row_count for row_count, _ in self._numbered_rows()}
        return [
            entry for service in SHEET_SERVICES for entry in expectations.sheet_rows(service) if entry.row not in rows
        ]

    def _numbered_rows(self):
        """Yield (row number in the sheet, row) for every row that isn't blank."""
        for count, row in enumerate(self.rows):
            # count is off by two: one for the header row, and one because we count from zero but
            # Google Sheets counts from one. Blank rows are left out without renumbering the rest.
            if not all(not s for s in row.values()):
                yield count + 2, row

    def categories(self):
        """Return a dict of all the categories of tests available with their counts."""
        return Counter(map(lambda t: t.get("Category", ""), self.rows))


def _row_marks(tr: TestRow, row_count: int, service: str, entry: SheetRowExpectation | None) -> list:
    """
    The pytest marks for one sheet row's test in one service.

    :param tr: The row.
    :param row_count: Its number in the sheet.
    :param service: "nodenorm" or "nameres".
    :param entry: The row's entry in tests/expectations.yaml for that service, or None.
    :return: Nothing for a row expected to pass, a strict xfail for one expected to fail, or an
        EXPECTATION_PROBLEM_MARK alone for a row whose entry cannot be applied. A row whose entry
        was applied also gets a ROW_EXPECTATION_MARK saying what the entry expects.
    """
    name = SHEET_SERVICES[service]
    sheet_expects_pass = tr.ExpectPassInNodeNorm if service == "nodenorm" else tr.ExpectPassInNameRes

    if entry is None:
        if sheet_expects_pass:
            return []
        return [
            pytest.mark.xfail(
                reason=f"Test row {row_count} is marked as not expected to pass {name} in the Google Sheet: {tr}",
                strict=True,
            )
        ]

    # An entry that cannot be applied fails the row (tests/conftest.py acts on the mark) instead
    # of being ignored, and gets no xfail beside it: a strict xfail absorbs a failure in setup,
    # where the problem is reported, so it would read as the expected XFAIL.
    mismatch = entry.mismatch(tr)
    if mismatch:
        problem = (
            f"{EXPECTATIONS_FILE} has an entry for row {row_count} in {name}, but in the Google Sheet that "
            f"row's {mismatch}. Rows are numbered by position, so the sheet has probably had rows added or "
            f"removed: find the row the entry was written for and correct its row number, or delete the entry."
        )
        return [getattr(pytest.mark, EXPECTATION_PROBLEM_MARK)(problem)]
    if entry.expect_pass == sheet_expects_pass:
        outcome = "pass" if sheet_expects_pass else "fail"
        problem = (
            f"{EXPECTATIONS_FILE} expects row {row_count} to {outcome} {name}, but the sheet already expects "
            f"row {row_count} to {outcome} {name}: delete the entry."
        )
        return [getattr(pytest.mark, EXPECTATION_PROBLEM_MARK)(problem)]

    applied = getattr(pytest.mark, ROW_EXPECTATION_MARK)("pass" if entry.expect_pass else "fail")
    if entry.expect_pass:
        return [applied]
    return [
        applied,
        pytest.mark.xfail(
            reason=f"Test row {row_count} is expected to fail {name} by {EXPECTATIONS_FILE} (checked on Babel "
            f"{entry.checked_on}): {entry.reason}" + (f" ({entry.issue})" if entry.issue else "") + f": {tr}",
            strict=True,
        ),
    ]
