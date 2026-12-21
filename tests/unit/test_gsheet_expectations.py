"""Offline tests for applying tests/expectations.yaml to Google Sheet rows.

GoogleSheetTestCases.test_rows() decides which rows carry a strict xfail. An entry in the
expectations file overrides the sheet's own y/n cell for one row, and an entry that cannot be
applied must fail that row's test rather than be skipped, because a skipped override looks
exactly like a passing suite. The sheet download is replaced with a canned CSV.
"""

from types import SimpleNamespace

import pytest

from babel_validation.core.expectations import EXPECTATION_PROBLEM_MARK, ROW_EXPECTATION_MARK, parse_expectations
from babel_validation.sources.google_sheets import google_sheet_test_cases as gsheet_module
from babel_validation.sources.google_sheets.google_sheet_test_cases import GoogleSheetTestCases
from tests._pytest_helpers import category_selected, expectation_problem

pytestmark = pytest.mark.unit

# Row 2 passes both services, row 3 passes neither, row 4 is blank, row 5 passes NodeNorm only.
SHEET_CSV = (
    "Category,Passes in NodeNorm,Passes in NameRes,Query Label,Query ID,Preferred ID\n"
    "Unit Tests,y,y,diabetes,MONDO:0005148,MONDO:0005148\n"
    "Unit Tests,n,n,asthma,MONDO:0004979,MONDO:0004979\n"
    ",,,,,\n"
    "Slow,y,n,aspirin,CHEBI:15365,CHEBI:15365\n"
)


@pytest.fixture
def gsheet(monkeypatch):
    monkeypatch.setattr(gsheet_module, "fetch_sheet_csv", lambda *args, **kwargs: SHEET_CSV)
    return GoogleSheetTestCases(google_sheet_id="unit-test-sheet")


def expectations(service="nodenorm", **fields):
    """An Expectations holding one sheet entry for `service`, built from YAML field text."""
    entry = {"expect": "fail", "reason": "ES returns null here", "checked_on": "2026jul22"}
    entry.update(fields)
    lines = [f"      {key}: {value}" for key, value in entry.items()]
    lines[0] = "    - " + lines[0].strip()
    return parse_expectations(f"google_sheet:\n  {service}:\n" + "\n".join(lines) + "\n")


def marks(params, row):
    """The marks on the parameter for a row, by name."""
    (param,) = [p for p in params if p.id == f"gsheet:row={row}"]
    return {mark.name: mark for mark in param.marks}


def test_without_expectations_only_the_sheet_decides(gsheet):
    params = gsheet.test_rows("gsheet", test_nodenorm=True)
    assert marks(params, 2) == {}
    assert "marked as not expected to pass NodeNorm in the Google Sheet" in marks(params, 3)["xfail"].kwargs["reason"]
    assert marks(params, 5) == {}


def test_an_entry_can_expect_a_passing_row_to_fail(gsheet):
    params = gsheet.test_rows(
        "gsheet", test_nodenorm=True, expectations=expectations(row=2, query_id='"MONDO:0005148"')
    )

    xfail = marks(params, 2)["xfail"]
    # Strict, like the sheet's own: once the row passes again the entry has to go.
    assert xfail.kwargs["strict"] is True
    # The reason has to say where the expectation came from, since the sheet says otherwise.
    assert "tests/expectations.yaml" in xfail.kwargs["reason"]
    assert "ES returns null here" in xfail.kwargs["reason"]
    assert "2026jul22" in xfail.kwargs["reason"]
    assert EXPECTATION_PROBLEM_MARK not in marks(params, 2)
    # So that the run records which entry it applied (release_triage reads it).
    assert marks(params, 2)[ROW_EXPECTATION_MARK].args == ("fail",)
    # Other rows are untouched.
    assert set(marks(params, 3)) == {"xfail"}
    assert marks(params, 5) == {}


def test_an_entry_can_expect_a_failing_row_to_pass(gsheet):
    params = gsheet.test_rows(
        "gsheet",
        test_nodenorm=True,
        expectations=expectations(row=3, query_id='"MONDO:0004979"', expect="pass", reason="Fixed in this release"),
    )
    assert set(marks(params, 3)) == {ROW_EXPECTATION_MARK}
    assert marks(params, 3)[ROW_EXPECTATION_MARK].args == ("pass",)


def test_an_entry_applies_to_its_own_service_only(gsheet):
    nameres_only = expectations(service="nameres", row=2, query_label="diabetes")

    assert marks(gsheet.test_rows("gsheet", test_nodenorm=True, expectations=nameres_only), 2) == {}
    assert set(marks(gsheet.test_rows("gsheet", test_nameres=True, expectations=nameres_only), 2)) == {
        "xfail",
        ROW_EXPECTATION_MARK,
    }


def test_an_entry_naming_different_cells_fails_the_row(gsheet):
    # The sheet has had a row inserted above: row 2's entry now sits on some other row.
    params = gsheet.test_rows("gsheet", test_nodenorm=True, expectations=expectations(row=2, query_id='"CHEBI:15365"'))

    problem = marks(params, 2)[EXPECTATION_PROBLEM_MARK].args[0]
    assert "row 2" in problem
    assert "Query ID is 'MONDO:0005148', not 'CHEBI:15365'" in problem
    assert "tests/expectations.yaml" in problem
    # No xfail alongside it: a strict xfail absorbs a failure in setup, which is where the
    # problem is reported, so the broken entry would read as the expected XFAIL.
    assert "xfail" not in marks(params, 2)


def test_a_mismatched_entry_drops_the_sheets_own_xfail_too(gsheet):
    params = gsheet.test_rows(
        "gsheet", test_nodenorm=True, expectations=expectations(row=3, query_id='"CHEBI:15365"', expect="pass")
    )
    assert set(marks(params, 3)) == {EXPECTATION_PROBLEM_MARK}


@pytest.mark.parametrize(
    ("row", "query_id", "expect", "sheet_says"),
    [(2, '"MONDO:0005148"', "pass", "pass"), (3, '"MONDO:0004979"', "fail", "fail")],
)
def test_an_entry_that_repeats_the_sheet_fails_the_row(gsheet, row, query_id, expect, sheet_says):
    # Someone has since edited the sheet to say the same thing. Leaving the entry would keep
    # overriding the sheet the next time its cell changes.
    params = gsheet.test_rows(
        "gsheet", test_nodenorm=True, expectations=expectations(row=row, query_id=query_id, expect=expect)
    )

    problem = marks(params, row)[EXPECTATION_PROBLEM_MARK].args[0]
    assert f"the sheet already expects row {row} to {sheet_says} NodeNorm" in problem
    assert "delete" in problem
    assert "xfail" not in marks(params, row)


def test_the_applied_entry_is_recorded_as_a_property_from_collection_on():
    # At collection, so that a row that errors in setup has it too.
    from tests.conftest import pytest_itemcollected

    def item(marks):
        return SimpleNamespace(
            callspec=SimpleNamespace(params={"target_info": SimpleNamespace(name="ci")}),
            user_properties=[],
            get_closest_marker={mark.name: mark for mark in marks}.get,
        )

    applied = item([getattr(pytest.mark, ROW_EXPECTATION_MARK)("fail").mark])
    pytest_itemcollected(applied)
    assert applied.user_properties == [("target", "ci"), ("row_expectation", "fail")]

    plain = item([])
    pytest_itemcollected(plain)
    assert plain.user_properties == [("target", "ci")]


def test_entries_naming_no_row_are_reported(gsheet):
    text = """
google_sheet:
  nodenorm:
    - {row: 2, query_id: "MONDO:0005148", expect: fail, reason: r, checked_on: 2026jul22}
    - {row: 4, query_id: "MONDO:1", expect: fail, reason: r, checked_on: 2026jul22}
    - {row: 99, query_id: "MONDO:2", expect: fail, reason: r, checked_on: 2026jul22}
  nameres:
    - {row: 6, query_label: "x", expect: pass, reason: r, checked_on: 2026jul22}
"""
    unmatched = gsheet.unmatched_expectations(parse_expectations(text))

    # Row 4 is blank, so no test is generated for it; rows 6 and 99 are past the end.
    assert [(e.service, e.row) for e in unmatched] == [("nodenorm", 4), ("nodenorm", 99), ("nameres", 6)]


@pytest.mark.expectation_problem("this entry cannot be applied")
@pytest.mark.xfail(strict=True, reason="tests/conftest.py fails a test carrying an expectation_problem mark")
def test_the_root_conftest_fails_a_row_with_a_problem():
    """
    Expected to fail, in setup, because of the marker above: that failure is the wiring under
    test. If tests/conftest.py stopped acting on the marker, this body would run and pass, and
    the strict xfail would report the XPASS as a failure.
    """


def fake_config(include=(), exclude=()):
    options = {"--category": list(include), "--category-exclude": list(exclude)}
    return SimpleNamespace(getoption=options.__getitem__)


@pytest.mark.parametrize(
    "include, exclude, selected",
    [
        ((), (), {"Unit Tests", "Slow"}),
        ((), ("Slow",), {"Unit Tests"}),
        (("Unit Tests",), (), {"Unit Tests"}),
        (("Unit Tests", "Slow"), ("Slow",), {"Unit Tests"}),
    ],
)
def test_category_selected(include, exclude, selected):
    config = fake_config(include, exclude)
    assert {category for category in ("Unit Tests", "Slow") if category_selected(config, category)} == selected


def fake_sheet_test(category, problem="row 318's entry was written for another row", **options):
    """A node as pytest builds it for a sheet row's test: the row parameter, with or without the mark."""
    marks = {EXPECTATION_PROBLEM_MARK: SimpleNamespace(args=(problem,))} if problem else {}
    return SimpleNamespace(
        get_closest_marker=marks.get,
        callspec=SimpleNamespace(params={"test_row": SimpleNamespace(Category=category)}),
        config=fake_config(**options),
    )


def test_an_expectation_problem_is_reported_for_a_row_the_run_tests():
    assert expectation_problem(fake_sheet_test("Slow")) == "row 318's entry was written for another row"
    assert expectation_problem(fake_sheet_test("Slow", include=["Slow"])) is not None
    assert expectation_problem(fake_sheet_test("Slow", problem=None)) is None


@pytest.mark.parametrize("options", [{"include": ["Unit Tests"]}, {"exclude": ["Slow"]}])
def test_an_expectation_problem_is_not_reported_for_a_row_the_category_filter_skips(options):
    # The row's test skips it for the filter; failing it in setup instead would report rows in
    # categories the run did not ask for.
    assert expectation_problem(fake_sheet_test("Slow", **options)) is None
