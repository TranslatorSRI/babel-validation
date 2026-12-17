# Test whether the test environment is functional.
import json

from babel_validation.core.expectations import EXPECTATIONS_FILE
from babel_validation.sources.google_sheets.google_sheet_test_cases import GoogleSheetTestCases


def test_google_sheet_has_test_cases():
    gsheet = GoogleSheetTestCases()
    assert gsheet.rows, f"Invalid value for Google Sheets: {gsheet.rows}"
    assert len(gsheet.rows) > 1000, f"Too few test cases in {gsheet}"

    # If something has gone wrong, writing out the first 10 lines can help figure out what's going wrong.
    print(f"Found {len(gsheet.rows)} test cases in {gsheet}: {json.dumps(gsheet.rows[:10], indent=2)}")

    categories = gsheet.categories()
    assert "Unit Tests" in categories


def test_sheet_expectations_name_rows_with_tests(expectations):
    """
    Every Google Sheet entry in tests/expectations.yaml has to name a row that gets a test.

    An entry is only looked at when its row's test is built, so one for a blank row, or a row
    past the end of the sheet, would otherwise sit there unnoticed. (An entry for the wrong
    non-blank row fails that row's own test instead.)
    """
    unmatched = GoogleSheetTestCases().unmatched_expectations(expectations)
    assert not unmatched, (
        f"{EXPECTATIONS_FILE} has entries for sheet rows that are blank or past the end of the sheet: "
        f"{[(entry.service, entry.row) for entry in unmatched]}. Delete them, or correct the row numbers."
    )
