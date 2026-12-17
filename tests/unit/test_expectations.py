"""Offline tests for tests/expectations.yaml's loader (babel_validation.core.expectations).

The file overrides what a Google Sheet row or a GitHub issue is expected to do, so a mistake in
it changes which tests are allowed to fail. The loader therefore rejects anything it does not
recognise rather than ignoring it: an entry that is silently dropped looks exactly like an entry
that was never needed.
"""

from pathlib import Path

import pytest

from babel_validation.core.expectations import (
    Expectations,
    ExpectationsError,
    load_expectations,
    parse_expectations,
)
from babel_validation.core.testrow import TestRow
from babel_validation.sources.github.github_issues_test_cases import read_repositories

pytestmark = pytest.mark.unit

REPOSITORIES = ["NCATSTranslator/Babel", "TranslatorSRI/babel-validation"]

GOOD = """
google_sheet:
  nodenorm:
    - row: 318
      query_id: "UMLS:C0000001"
      expect: fail
      reason: NodeNorm ES returns null for this CURIE
      issue: biothings/NodeNormalizationAPI#99
      checked_on: 2026jul22
  nameres:
    - row: 48
      query_label: Small cell lung cancer
      preferred_id: "MONDO:0008433"
      expect: pass
      reason: Now the top hit
      checked_on: 2026jul22
github_issues:
  - issue: NCATSTranslator/Babel#900
    expect: pass
    reason: BabelTests pass; held open until the whole issue is verified
    checked_on: 2026jul22
"""


def sheet_entry(**overrides):
    """YAML for a file holding one NodeNorm sheet entry, with fields replaced or (None) removed."""
    fields = {
        "row": "318",
        "query_id": '"UMLS:C0000001"',
        "expect": "fail",
        "reason": "a reason",
        "checked_on": "2026jul22",
    }
    fields.update(overrides)
    lines = [f"      {key}: {value}" for key, value in fields.items() if value is not None]
    lines[0] = "    - " + lines[0].strip()
    return "google_sheet:\n  nodenorm:\n" + "\n".join(lines) + "\n"


def issue_entry(**overrides):
    fields = {"issue": "NCATSTranslator/Babel#900", "expect": "pass", "reason": "a reason", "checked_on": "2026jul22"}
    fields.update(overrides)
    lines = [f"    {key}: {value}" for key, value in fields.items() if value is not None]
    lines[0] = "  - " + lines[0].strip()
    return "github_issues:\n" + "\n".join(lines) + "\n"


def test_a_well_formed_file_parses():
    expectations = parse_expectations(GOOD, REPOSITORIES)

    nodenorm = expectations.for_sheet_row("nodenorm", 318)
    assert nodenorm.expect_pass is False
    assert nodenorm.query_id == "UMLS:C0000001"
    assert nodenorm.reason == "NodeNorm ES returns null for this CURIE"
    assert nodenorm.issue == "biothings/NodeNormalizationAPI#99"
    assert nodenorm.checked_on == "2026jul22"

    nameres = expectations.for_sheet_row("nameres", 48)
    assert nameres.expect_pass is True
    assert nameres.query_label == "Small cell lung cancer"
    assert nameres.preferred_id == "MONDO:0008433"

    issue = expectations.for_issue("NCATSTranslator/Babel#900")
    assert issue.expect_pass is True
    assert issue.checked_on == "2026jul22"


def test_an_entry_is_per_service():
    expectations = parse_expectations(GOOD, REPOSITORIES)
    # Row 318 is overridden for NodeNorm only, row 48 for NameRes only.
    assert expectations.for_sheet_row("nameres", 318) is None
    assert expectations.for_sheet_row("nodenorm", 48) is None
    assert expectations.for_sheet_row("nodenorm", 319) is None
    # Every entry together, each still knowing its service.
    assert [(entry.service, entry.row) for entry in expectations.all_sheet_rows()] == [
        ("nodenorm", 318),
        ("nameres", 48),
    ]


def test_issue_ids_match_whatever_their_case():
    # GitHub's own URLs keep whatever case the repository was created with; someone typing an
    # entry may not.
    expectations = parse_expectations(GOOD, REPOSITORIES)
    assert expectations.for_issue("ncatstranslator/babel#900") is not None
    assert expectations.for_issue("NCATSTranslator/Babel#901") is None


@pytest.mark.parametrize("text", ["", "# only a comment\n", "{}\n"])
def test_an_empty_file_is_rejected(text):
    # As a missing file is: either would turn every override off with nothing to say so.
    with pytest.raises(ExpectationsError, match="has no 'google_sheet' or 'github_issues' key"):
        parse_expectations(text, REPOSITORIES)


@pytest.mark.parametrize(
    "text", ["github_issues: []\n", "google_sheet:\ngithub_issues:\n", "google_sheet:\n  nodenorm:\n"]
)
def test_an_empty_section_holds_no_entries(text):
    expectations = parse_expectations(text, REPOSITORIES)
    assert expectations.sheet_rows("nodenorm") == []
    assert expectations.sheet_rows("nameres") == []
    assert expectations.issues() == []


def test_no_expectations_is_empty():
    assert Expectations.none().for_sheet_row("nodenorm", 2) is None
    assert Expectations.none().for_issue("NCATSTranslator/Babel#900") is None


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("- a list\n", "must be a mapping"),
        ("spreadsheet:\n", "unknown key 'spreadsheet'"),
        ("google_sheet:\n  nodenorm_es: []\n", "unknown key 'nodenorm_es'"),
        ("google_sheet:\n  nodenorm:\n    row: 3\n", "must be a list"),
        ("google_sheet:\n  nodenorm:\n    - just a string\n", "must be a mapping"),
        # A typo in a key must not turn into an entry that quietly lacks that field.
        (sheet_entry(expects="fail"), "unknown key 'expects'"),
        (sheet_entry(row=None), "needs 'row'"),
        (sheet_entry(row='"318"'), "'row' must be a row number"),
        (sheet_entry(row="1"), "'row' must be a row number"),
        (sheet_entry(row="true"), "'row' must be a row number"),
        (sheet_entry(expect=None), "needs 'expect'"),
        (sheet_entry(expect="xfail"), "'expect' must be 'pass' or 'fail'"),
        # YAML reads a bare `no` or `yes` as a boolean, which is not an expectation.
        (sheet_entry(expect="no"), "'expect' must be 'pass' or 'fail'"),
        (sheet_entry(reason=None), "needs 'reason'"),
        (sheet_entry(reason='""'), "needs 'reason'"),
        (sheet_entry(reason='"   "'), "needs 'reason'"),
        # What release_triage proposes: it must be replaced by a real reason before it is used.
        (sheet_entry(reason="TODO"), "still says TODO"),
        (sheet_entry(reason="todo - look into this"), "still says TODO"),
        # The dashboard publishes every reason, and neither sheet may be linked from it.
        (sheet_entry(reason="see https://docs.google.com/spreadsheets/d/an-id/edit"), "links to docs.google.com"),
        (issue_entry(reason="see https://DOCS.GOOGLE.COM/spreadsheets/d/an-id"), "links to docs.google.com"),
        (sheet_entry(checked_on=None), "needs 'checked_on'"),
        (sheet_entry(checked_on="latest"), "'checked_on' must be a Babel release"),
        (sheet_entry(checked_on="2026feb30"), "'checked_on' must be a Babel release"),
        # With nothing to compare against the row, a renumbered sheet would move the override
        # onto some other row without anything noticing.
        (sheet_entry(query_id=None), "needs at least one of"),
        (sheet_entry(query_id='""'), "'query_id' must be a non-empty string"),
        (sheet_entry(query_id="5"), "'query_id' must be a non-empty string"),
        (sheet_entry(query_label="no"), "'query_label' must be a non-empty string"),
        (sheet_entry(issue="not an issue"), "'issue' must look like"),
        (sheet_entry(issue="https://github.com/NCATSTranslator/Babel/issues/1"), "'issue' must look like"),
        (issue_entry(issue=None), "needs 'issue'"),
        (issue_entry(issue="Babel#900"), "'issue' must look like"),
        (issue_entry(issue="900"), "'issue' must look like"),
        (issue_entry(expect="open"), "'expect' must be 'pass' or 'fail'"),
        (issue_entry(reason="TODO"), "still says TODO"),
        (issue_entry(checked_on="2026"), "'checked_on' must be a Babel release"),
        (issue_entry(row="3"), "unknown key 'row'"),
        ("github_issues:\n  NCATSTranslator/Babel#900: pass\n", "must be a list"),
    ],
)
def test_a_malformed_file_is_rejected(text, message):
    with pytest.raises(ExpectationsError) as excinfo:
        parse_expectations(text, REPOSITORIES)
    assert message in str(excinfo.value)


def test_two_entries_for_one_row_are_rejected():
    text = sheet_entry() + sheet_entry(expect="pass").split("nodenorm:\n")[1]
    with pytest.raises(ExpectationsError, match="more than one entry for row 318"):
        parse_expectations(text, REPOSITORIES)


def test_the_same_row_may_be_overridden_for_both_services():
    text = sheet_entry() + "  nameres:\n" + sheet_entry().split("nodenorm:\n")[1]
    expectations = parse_expectations(text, REPOSITORIES)
    assert expectations.for_sheet_row("nodenorm", 318) is not None
    assert expectations.for_sheet_row("nameres", 318) is not None


def test_two_entries_for_one_issue_are_rejected():
    text = issue_entry() + issue_entry(issue="ncatstranslator/babel#900").split("github_issues:\n")[1]
    with pytest.raises(ExpectationsError, match="more than one entry for issue"):
        parse_expectations(text, REPOSITORIES)


def test_a_repeated_key_is_rejected():
    # YAML keeps the last of two equal keys, so a reviewer reading the first `expect:` would be
    # reading something the run ignores.
    text = sheet_entry() + "      expect: pass\n"
    with pytest.raises(ExpectationsError, match="duplicate key 'expect'"):
        parse_expectations(text, REPOSITORIES)


def test_an_issue_outside_the_scanned_repositories_is_rejected():
    # The harness only collects issues from the targets.ini Repositories, so an entry for any
    # other repository could never apply to anything.
    with pytest.raises(ExpectationsError, match="not one of the Repositories"):
        parse_expectations(issue_entry(issue="biothings/NodeNormalizationAPI#40"), REPOSITORIES)


def test_a_sheet_entrys_issue_may_be_in_any_repository():
    # It is a link to why the row fails, and NodeNorm ES bugs are filed outside Repositories.
    expectations = parse_expectations(sheet_entry(issue="biothings/NodeNormalizationAPI#40"), REPOSITORIES)
    assert expectations.for_sheet_row("nodenorm", 318).issue == "biothings/NodeNormalizationAPI#40"


def test_errors_name_the_file_and_the_entry():
    with pytest.raises(ExpectationsError) as excinfo:
        parse_expectations(sheet_entry(expect="maybe"), REPOSITORIES, source="tests/expectations.yaml")
    assert "tests/expectations.yaml" in str(excinfo.value)
    assert "google_sheet.nodenorm[0] (row 318)" in str(excinfo.value)


def test_invalid_yaml_is_an_expectations_error():
    with pytest.raises(ExpectationsError, match="not valid YAML"):
        parse_expectations("google_sheet: [unclosed\n", REPOSITORIES)


# --- matching an entry against the sheet row it names --------------------------------------


def row(**cells):
    return TestRow.from_data_row(cells)


@pytest.mark.parametrize(
    ("entry", "cells", "mismatch"),
    [
        ({"query_id": '"UMLS:C0000001"'}, {"Query ID": "UMLS:C0000001"}, None),
        # Cells are compared stripped: a trailing space in the sheet is not a different row.
        ({"query_id": '"UMLS:C0000001"'}, {"Query ID": " UMLS:C0000001 "}, None),
        (
            {"query_id": '"UMLS:C0000001"'},
            {"Query ID": "UMLS:C0000002"},
            "Query ID is 'UMLS:C0000002', not 'UMLS:C0000001'",
        ),
        ({"query_id": '"UMLS:C0000001"'}, {}, "Query ID is '', not 'UMLS:C0000001'"),
        (
            {"query_id": None, "query_label": "Humira"},
            {"Query Label": "humira"},
            "Query Label is 'humira', not 'Humira'",
        ),
        (
            {"query_id": None, "preferred_id": '"MONDO:1"'},
            {"Preferred ID": "MONDO:2"},
            "Preferred ID is 'MONDO:2', not 'MONDO:1'",
        ),
        # Every field given has to match, not just one of them.
        (
            {"query_id": '"UMLS:C0000001"', "preferred_id": '"MONDO:1"'},
            {"Query ID": "UMLS:C0000001", "Preferred ID": "MONDO:2"},
            "Preferred ID is 'MONDO:2', not 'MONDO:1'",
        ),
    ],
)
def test_an_entry_is_checked_against_its_row(entry, cells, mismatch):
    expectation = parse_expectations(sheet_entry(**entry), REPOSITORIES).for_sheet_row("nodenorm", 318)
    assert expectation.mismatch(row(**cells)) == mismatch


def test_a_mismatch_truncates_the_sheet_cell():
    expectation = parse_expectations(sheet_entry(), REPOSITORIES).for_sheet_row("nodenorm", 318)
    message = expectation.mismatch(row(**{"Query ID": "X" * 50_000}))
    assert message.startswith("Query ID is 'XXX")
    assert len(message) < 1000


# --- the checked-in file --------------------------------------------------------------------

TESTS_DIR = Path(__file__).parent.parent


def test_the_checked_in_file_is_well_formed():
    # CI runs only the unit tests, so this is what stops a malformed entry from merging; the
    # live tests then check each entry against the sheet row or issue it names.
    load_expectations(TESTS_DIR / "expectations.yaml", read_repositories(TESTS_DIR / "targets.ini"))


def test_a_missing_file_is_an_error(tmp_path):
    # The file is checked in, so its absence means the path is wrong. Returning no expectations
    # instead would turn every override off without a word.
    with pytest.raises(ExpectationsError, match="could not be read"):
        load_expectations(tmp_path / "expectations.yaml", REPOSITORIES)
