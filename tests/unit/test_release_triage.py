"""Offline tests for babel_validation.tools.release_triage, fed literal JSONL records.

The tool decides, for every test that failed or unexpectedly passed on a target, whether that
calls for a new tests/expectations.yaml entry, the deletion of one, or a person. Getting that
wrong sends someone to add an entry the loader will then reject, or to close an issue that
should stay open. It also prints text taken from sheet cells and issue bodies, so the hostile
inputs are here too.
"""

import json

import pytest

from babel_validation.core.expectations import Expectations, parse_expectations
from babel_validation.tools import release_triage
from babel_validation.tools.release_triage import collect, diff_runs, render, render_changes, triage

pytestmark = pytest.mark.unit

TARGETS = ["prod", "ci", "ci-nameres-es", "dev"]
ALLOWLIST = ["ncatstranslator/babel", "translatorsri/babel-validation"]

NODENORM = "tests/nodenorm/test_nodenorm_from_gsheet.py::test_normalization[test_nodenorm_from_gsheet.test_row:row={row}-{target}]"
NAMERES = (
    "tests/nameres/test_nameres_from_gsheet.py::test_label[{target}-test_nameres_from_gsheet.test_label:row={row}]"
)
ISSUE = "tests/github_issues/test_github_issues.py::test_github_issue[{target}-{issue}]"
XPASS = "[XPASS(strict)] expected to fail"


def record(nodeid, outcome="passed", msg=None, when="call", wasxfail=False, target="ci", **props):
    return {
        "id": nodeid.replace("{target}", target),
        "when": when,
        "outcome": outcome,
        "wasxfail": wasxfail,
        "props": {"target": target, **props},
        "msg": msg,
    }


def row(service, number, outcome="failed", msg="NodeNorm returned null", **kwargs):
    template = NODENORM if service == "nodenorm" else NAMERES
    props = {"query_id": f"UMLS:C{number:07d}", "category": "Unit Tests"}
    props.update(kwargs.pop("props", {}))
    return record(template.replace("{row}", str(number)), outcome, msg, **kwargs, **props)


def issue(issue_id, outcome, msg=None, **kwargs):
    return record(ISSUE.replace("{issue}", issue_id), outcome, msg, **kwargs)


def run(records, expectations=None, target="ci"):
    items = collect(records, target, TARGETS, ALLOWLIST)
    return triage(items, target, expectations or Expectations.none())


def labels(items):
    return [item.label for item in items]


def test_expected_outcomes_need_no_attention():
    result = run(
        [
            row("nodenorm", 2, "passed", None),
            row("nodenorm", 3, "skipped", "expected", wasxfail=True),
            record("tests/nodenorm/test_nodenorm_api.py::test_status[{target}]", "skipped", "not on this backend"),
        ]
    )
    assert not result.needs_attention
    assert result.counts == {"passed": 1, "xfailed": 1, "skipped": 1}
    assert "Nothing needs attention: ci is clear." in render(result, None)


def test_sheet_rows_are_sorted_by_which_way_they_changed():
    result = run(
        [
            row("nodenorm", 318),
            row("nodenorm", 141, "failed", XPASS),
            row("nameres", 48, msg="MONDO:0008433 found at index 12"),
            row("nameres", 85, "passed", None, wasxfail=True),
        ]
    )
    assert labels(result.rows_to_expect_fail) == ["NodeNorm row 318", "NameRes row 48"]
    assert labels(result.rows_to_expect_pass) == ["NodeNorm row 141", "NameRes row 85"]
    assert result.entries_to_delete == []


def test_other_targets_records_are_left_out():
    # 'ci' must not swallow 'ci-nameres-es', whose name starts with it.
    result = run([row("nodenorm", 318, target="ci-nameres-es"), row("nodenorm", 319, target="dev")])
    assert result.counts == {}


def test_a_changed_row_that_has_an_entry_means_delete_the_entry_or_report_a_regression():
    expectations = parse_expectations(
        """
google_sheet:
  nodenorm:
    - {row: 318, query_id: "UMLS:C0000318", expect: fail, reason: ES returns null, checked_on: 2026jul22}
    - {row: 141, query_id: "UMLS:C0000141", expect: pass, reason: fixed, checked_on: 2026jul22}
"""
    )
    # As a run with those entries records them (tests/conftest.py, from the row_expectation mark).
    result = run(
        [
            row("nodenorm", 318, "failed", XPASS, props={"row_expectation": "fail"}),
            row("nodenorm", 141, props={"row_expectation": "pass"}),
        ],
        expectations,
    )

    assert result.rows_to_expect_fail == [] and result.rows_to_expect_pass == []
    assert [(item.label, why) for item, why in result.entries_to_delete] == [
        ("NodeNorm row 318", "the entry expects a failure, but the row now passes"),
    ]
    # Row 141 was fixed, and is broken again: deleting its entry would make that an XFAIL.
    assert [(item.label, why) for item, why in result.regressions] == [
        ("NodeNorm row 141", "the entry expects a pass, but the row fails"),
    ]
    # Nothing is proposed for them: the entry goes, and the sheet's own cell applies again.
    assert "Proposed entries" not in render(result, "2026jul22")


def test_a_row_whose_entry_was_added_after_the_run_needs_nothing_more():
    # The run used an older tests/expectations.yaml (the dashboard's raw-jsonl uses main's),
    # and the entries it called for have been written since.
    expectations = parse_expectations(
        """
google_sheet:
  nodenorm:
    - {row: 318, query_id: "UMLS:C0000318", expect: fail, reason: ES returns null, checked_on: 2026jul22}
    - {row: 141, query_id: "UMLS:C0000141", expect: pass, reason: fixed, checked_on: 2026jul22}
"""
    )
    result = run([row("nodenorm", 318), row("nodenorm", 141, "failed", XPASS)], expectations)
    assert result.regressions == [] and result.entries_to_delete == []
    assert labels(result.rows_with_newer_entries) == ["NodeNorm row 318", "NodeNorm row 141"]
    assert "== Sheet rows that already have the entry they call for: 2" in render(result, "2026jul22")


def test_an_issue_whose_entry_was_added_after_the_run_is_not_proposed_again():
    # As for rows: the run recorded no `issue_expectation`, because the entries it called for
    # were written after it. Proposing them again would name each issue twice, which the loader
    # rejects.
    expectations = parse_expectations(
        """
github_issues:
  - {issue: "NCATSTranslator/Babel#900", expect: pass, reason: held open, checked_on: 2026jul22}
  - {issue: "NCATSTranslator/Babel#1344", expect: fail, reason: not built yet, checked_on: 2026jul22}
"""
    )
    result = run(
        [
            issue("NCATSTranslator/Babel#900", "failed", XPASS, issue_state="open", issue_failing_assertions=0),
            issue("NCATSTranslator/Babel#1344", "failed", "x", issue_state="closed", issue_failing_assertions=1),
        ],
        expectations,
    )
    assert result.issues_passing_while_open == [] and result.issues_failing_while_closed == []
    assert result.regressions == [] and result.entries_to_delete == []
    assert labels(result.issues_with_newer_entries) == ["NCATSTranslator/Babel#900", "NCATSTranslator/Babel#1344"]
    text = render(result, "2026jul22")
    assert "== Issues that already have the entry they call for: 2" in text
    assert "Proposed entries" not in text


def test_a_row_whose_entry_was_deleted_after_the_run_is_not_proposed_again():
    # The run applied an `expect: fail` entry to row 318, which now passes, and an `expect: pass`
    # one to row 141, which fails again; both have been deleted since (row 141's after its
    # regression was reported). Going by the file alone, row 318 would now look like a row the
    # sheet expects to fail and row 141 like one it expects to pass, and each would get a
    # proposal repeating its sheet cell, which fails the row's test.
    result = run(
        [
            row("nodenorm", 318, "failed", XPASS, props={"row_expectation": "fail"}),
            row("nodenorm", 141, props={"row_expectation": "pass"}),
        ]
    )
    assert labels(result.entries_deleted_since) == ["NodeNorm row 318", "NodeNorm row 141"]
    assert result.rows_to_expect_fail == [] and result.rows_to_expect_pass == []
    assert result.entries_to_delete == [] and result.regressions == []
    text = render(result, "2026jul22")
    assert "== Entries deleted since this run: 2" in text
    assert "Proposed entries" not in text


@pytest.mark.parametrize(
    ("outcome", "msg", "applied", "expect"),
    [
        # No entry applied, so the sheet expects a pass; an `expect: pass` entry repeats it.
        ("failed", "NodeNorm returned null", None, "pass"),
        # An `expect: pass` entry applied, so the sheet expects a failure; one replaced it since.
        ("failed", "NodeNorm returned null", "pass", "fail"),
        ("failed", XPASS, None, "fail"),
        ("failed", XPASS, "fail", "pass"),
    ],
)
def test_an_entry_that_says_what_the_sheet_says_is_to_be_deleted(outcome, msg, applied, expect):
    expectations = parse_expectations(
        f"""
google_sheet:
  nodenorm:
    - {{row: 318, query_id: "UMLS:C0000318", expect: {expect}, reason: whatever, checked_on: 2026jul22}}
"""
    )
    props = {"row_expectation": applied} if applied else {}
    result = run([row("nodenorm", 318, outcome, msg, props=props)], expectations)
    assert [(item.label, why) for item, why in result.entries_to_delete] == [
        ("NodeNorm row 318", "the entry says what the sheet already says, so the row's test fails until it goes"),
    ]
    assert result.regressions == [] and result.rows_with_newer_entries == []
    assert "Proposed entries" not in render(result, "2026jul22")


@pytest.mark.parametrize(
    ("state", "msg", "failing", "applied", "expect"),
    [
        # An open issue whose assertions all pass, with no entry applied; an `expect: fail` entry
        # written since repeats its state.
        ("open", XPASS, 0, None, "fail"),
        # A closed issue with a failing assertion, with no entry applied; `expect: pass` repeats it.
        ("closed", "resolves to X", 1, None, "pass"),
        # The run applied an entry that held, and the entry has been replaced by one repeating the state.
        ("closed", XPASS, 0, "fail", "pass"),
        ("open", "resolves to X", 1, "pass", "fail"),
    ],
)
def test_an_entry_that_says_what_the_issue_state_says_is_to_be_deleted(state, msg, failing, applied, expect):
    expectations = parse_expectations(
        f"""
github_issues:
  - {{issue: "NCATSTranslator/Babel#900", expect: {expect}, reason: whatever, checked_on: 2026jul22}}
"""
    )
    props = {"issue_expectation": applied} if applied else {}
    result = run(
        [
            issue(
                "NCATSTranslator/Babel#900", "failed", msg, issue_state=state, issue_failing_assertions=failing, **props
            )
        ],
        expectations,
    )
    assert [(item.label, why) for item, why in result.entries_to_delete] == [
        (
            "NCATSTranslator/Babel#900",
            "the entry says what the issue's state already says, so the issue's test fails until it goes",
        ),
    ]
    assert result.issues_passing_while_open == [] and result.issues_failing_while_closed == []
    assert result.regressions == [] and result.issues_with_newer_entries == []
    # Proposing an entry beside it would name the issue twice, which the loader rejects.
    assert "Proposed entries" not in render(result, "2026jul22")


def test_an_unrecognised_issue_state_is_not_printed():
    result = run(
        [issue("NCATSTranslator/Babel#900", "failed", XPASS, target="dev", issue_state="\x1b[31mopen")],
        target="dev",
    )
    assert [why for _, why in result.differences] == [
        "every assertion passes here, but it is in an unknown state, so is expected to fail"
    ]
    assert "\x1b" not in render(result, "2026jul22")


def test_a_row_that_did_what_its_applied_entry_expects_is_a_broken_record():
    # Under an `expect: pass` entry a row has no xfail, so it cannot XPASS; a record that says it
    # did is not one to propose or delete an entry from.
    result = run([row("nodenorm", 318, "failed", XPASS, props={"row_expectation": "pass"})])
    assert labels(result.row_errors) == ["NodeNorm row 318"]
    assert result.rows_to_expect_pass == [] and result.entries_deleted_since == []


def test_a_run_that_recorded_no_applied_entry_is_flagged():
    # A run made before rows recorded `row_expectation` looks, row by row, like one whose entries
    # were all written since; only the run as a whole shows which it is likely to be.
    expectations = parse_expectations(
        """
google_sheet:
  nodenorm:
    - {row: 318, query_id: "UMLS:C0000318", expect: fail, reason: ES returns null, checked_on: 2026jul22}
"""
    )
    old_run = [row("nodenorm", 318, "skipped", "expected", wasxfail=True), row("nodenorm", 2, "passed", None)]
    result = run(old_run, expectations)
    assert result.rows_with_entries_but_none_recorded == 1
    assert "Warning: tests/expectations.yaml has entries for 1 of this" in render(result, None)

    # A run that recorded one is not flagged, nor is a run whose rows have no entries.
    new_run = [row("nodenorm", 318, "skipped", "expected", wasxfail=True, props={"row_expectation": "fail"})]
    assert run(new_run, expectations).rows_with_entries_but_none_recorded == 0
    assert run(old_run).rows_with_entries_but_none_recorded == 0
    assert "Warning" not in render(run(new_run, expectations), None)


def test_an_issue_whose_entry_was_deleted_after_the_run_is_not_listed_again():
    result = run(
        [
            issue(
                "NCATSTranslator/Babel#900",
                "failed",
                "resolves to X",
                issue_state="open",
                issue_expectation="pass",
                issue_failing_assertions=1,
            ),
            issue(
                "NCATSTranslator/Babel#1109",
                "failed",
                XPASS,
                issue_state="closed",
                issue_expectation="fail",
                issue_failing_assertions=0,
            ),
        ]
    )
    assert labels(result.entries_deleted_since) == ["NCATSTranslator/Babel#900", "NCATSTranslator/Babel#1109"]
    assert result.entries_to_delete == [] and result.regressions == []
    assert result.issues_passing_while_open == [] and result.issues_failing_while_closed == []


def test_on_another_target_everything_is_a_difference_from_ci():
    # Rows 147 and 290 are expected to fail because NodeNorm ES (ci) gets them wrong; NodeNorm
    # Redis (dev) gets them right, so they XPASS there. Deleting their entries, as a triage of
    # ci would say to, would turn ci red, and proposing entries for dev would too.
    expectations = parse_expectations(
        """
google_sheet:
  nodenorm:
    - {row: 147, query_id: "UMLS:C0000147", expect: fail, reason: ES serves the Protein clique, checked_on: 2026jul22}
    - {row: 290, query_id: "UMLS:C0000290", expect: fail, reason: ES serves the Protein clique, checked_on: 2026jul22}
github_issues:
  - {issue: "NCATSTranslator/Babel#1344", expect: fail, reason: not built yet, checked_on: 2026jul22}
"""
    )
    fail = {"row_expectation": "fail"}
    result = run(
        [
            row("nodenorm", 147, "failed", XPASS, target="dev", props=fail),
            row("nodenorm", 290, "failed", XPASS, target="dev", props=fail),
            row("nodenorm", 318, target="dev"),
            row("nameres", 85, "passed", None, wasxfail=True, target="dev"),
            issue(
                "NCATSTranslator/Babel#1344",
                "failed",
                XPASS,
                target="dev",
                issue_state="closed",
                issue_expectation="fail",
                issue_failing_assertions=0,
            ),
            issue("NCATSTranslator/Babel#900", "failed", XPASS, target="dev", issue_state="open"),
            issue(
                "NCATSTranslator/Babel#1109",
                "failed",
                "x",
                target="dev",
                issue_state="closed",
                issue_failing_assertions=1,
            ),
            row(
                "nodenorm",
                400,
                "failed",
                "tests/expectations.yaml has an entry for row 400",
                when="setup",
                target="dev",
            ),
        ],
        expectations,
        target="dev",
    )
    assert [(item.label, why) for item, why in result.differences] == [
        ("NodeNorm row 147", "passes here, but tests/expectations.yaml expects it to fail"),
        ("NodeNorm row 290", "passes here, but tests/expectations.yaml expects it to fail"),
        ("NodeNorm row 318", "fails here, but the sheet expects it to pass"),
        ("NameRes row 85", "passes here, but the sheet expects it to fail"),
        ("NCATSTranslator/Babel#1344", "every assertion passes here, but tests/expectations.yaml expects to fail"),
        ("NCATSTranslator/Babel#900", "every assertion passes here, but it is open, so is expected to fail"),
        ("NCATSTranslator/Babel#1109", "an assertion fails here, but it is closed, so is expected to pass"),
    ]
    # Errors are not differences: they are broken on every target.
    assert labels(result.row_errors) == ["NodeNorm row 400"]
    for name in (
        "entries_to_delete",
        "entries_deleted_since",
        "regressions",
        "rows_to_expect_fail",
        "rows_to_expect_pass",
        "rows_with_newer_entries",
        "issues_passing_while_open",
        "issues_failing_while_closed",
        "issues_with_newer_entries",
    ):
        assert getattr(result, name) == [], name
    text = render(result, "2026jul22")
    assert "== Where dev differs from ci: 7" in text
    assert "add or delete entries for them" in text
    assert "to delete" not in text
    assert "Proposed entries" not in text


def test_a_row_that_failed_in_setup_is_reported_with_its_message():
    # Where tests/conftest.py reports an entry that does not match its row.
    result = run([row("nodenorm", 318, "failed", "tests/expectations.yaml has an entry for row 318", when="setup")])
    assert labels(result.row_errors) == ["NodeNorm row 318"]
    assert "has an entry for row 318" in render(result, "2026jul22")


def test_issues_are_sorted_by_state_and_what_failed():
    result = run(
        [
            issue("NCATSTranslator/Babel#900", "failed", XPASS, issue_state="open", issue_failing_assertions=0),
            issue(
                "NCATSTranslator/Babel#1109",
                "failed",
                "NCATSTranslator/Babel#1109 (closed): resolves to X",
                issue_state="closed",
                issue_failing_assertions=2,
            ),
            # Rejected while parsing the body: the state is recorded, but no assertion ever ran.
            issue(
                "TranslatorSRI/babel-validation#172", "failed", "ValueError: Invalid assertion name", issue_state="open"
            ),
            # An outage on a closed issue is not a reason to reopen it.
            issue(
                "NCATSTranslator/Babel#7",
                "failed",
                "ConnectionError",
                issue_state="closed",
                issue_failing_assertions=0,
            ),
        ]
    )
    assert labels(result.issues_passing_while_open) == ["NCATSTranslator/Babel#900"]
    assert labels(result.issues_failing_while_closed) == ["NCATSTranslator/Babel#1109"]
    assert labels(result.issue_errors) == ["TranslatorSRI/babel-validation#172", "NCATSTranslator/Babel#7"]


def test_a_changed_issue_that_has_an_entry_means_delete_the_entry_or_report_a_regression():
    expectations = parse_expectations(
        """
github_issues:
  - {issue: "NCATSTranslator/Babel#900", expect: pass, reason: held open, checked_on: 2026jul22}
  - {issue: "NCATSTranslator/Babel#1109", expect: fail, reason: not built yet, checked_on: 2026jul22}
"""
    )
    result = run(
        [
            # Held open with `expect: pass`, and now an assertion fails.
            issue(
                "NCATSTranslator/Babel#900",
                "failed",
                "resolves to X",
                issue_state="open",
                issue_expectation="pass",
                issue_failing_assertions=1,
            ),
            # Closed with `expect: fail` until the fix was built, and now it passes.
            issue(
                "NCATSTranslator/Babel#1109",
                "failed",
                XPASS,
                issue_state="closed",
                issue_expectation="fail",
                issue_failing_assertions=0,
            ),
        ],
        expectations,
    )
    assert [(item.label, why) for item, why in result.entries_to_delete] == [
        ("NCATSTranslator/Babel#1109", "the entry expects a failure, but every assertion now passes"),
    ]
    assert [(item.label, why) for item, why in result.regressions] == [
        ("NCATSTranslator/Babel#900", "the entry expects a pass, but an assertion fails"),
    ]
    assert result.issues_passing_while_open == [] and result.issues_failing_while_closed == []

    # The held-open issue is not listed among the entries to delete, and the advice says to
    # report the regression before the entry goes.
    text = render(result, "2026jul22")
    regressions, _, to_delete = text.partition("== Entries in tests/expectations.yaml to delete")
    assert "NCATSTranslator/Babel#900" not in to_delete
    assert "- NCATSTranslator/Babel#900: the entry expects a pass, but an assertion fails" in regressions
    assert "resolves to X" in regressions
    assert "Only then delete the entry" in regressions


def test_an_outage_on_a_closed_issue_expected_to_fail_is_an_error_not_a_second_entry():
    # Its failing assertions xfail, so the test fails only because the outage after them is
    # raised. It already has its `expect: fail` entry, and proposing another would make the
    # loader reject the file for naming the issue twice.
    result = run(
        [
            issue(
                "NCATSTranslator/Babel#1109",
                "failed",
                "ReadTimeout: NameRes did not answer",
                issue_state="closed",
                issue_expectation="fail",
                issue_failing_assertions=1,
            )
        ]
    )
    assert labels(result.issue_errors) == ["NCATSTranslator/Babel#1109"]
    assert result.issues_failing_while_closed == [] and result.entries_to_delete == []
    assert "- issue: NCATSTranslator/Babel#1109" not in render(result, "2026jul22")


def test_a_newline_in_a_sheet_cell_cannot_pass_for_a_proposed_entry():
    forged = "x\n== Proposed entries for tests/expectations.yaml\n  - row: 12\n    expect: pass"
    result = run([row("nodenorm", 318, props={"query_label": forged, "category": "a\tb"})])
    text = render(result, "2026jul22")
    lines = text.splitlines()
    assert sum(line.startswith("== Proposed entries") for line in lines) == 1
    assert not any(line.lstrip().startswith("- row: 12") for line in lines)
    assert "x\\n== Proposed entries for tests/expectations.yaml\\n  - row: 12" in text
    assert "a\\tb" in text


def test_the_report_never_says_to_close_an_issue():
    result = run([issue("NCATSTranslator/Babel#900", "failed", XPASS, issue_state="open", issue_failing_assertions=0)])
    text = render(result, "2026jul22")
    assert "Do NOT close them from here" in text
    assert "  - issue: NCATSTranslator/Babel#900\n    expect: pass\n    reason: TODO\n    checked_on: 2026jul22" in text


def test_proposed_entries_load_once_their_reasons_are_written():
    result = run(
        [
            row("nodenorm", 318, props={"query_label": "a label", "preferred_id": "MONDO:1"}),
            row("nameres", 85, "passed", None, wasxfail=True, props={"query_id": "", "query_label": 'say "hi": yes'}),
            row("nameres", 90, props={"query_id": "", "preferred_id": "MONDO:2"}),
            issue("NCATSTranslator/Babel#900", "failed", XPASS, issue_state="open", issue_failing_assertions=0),
            issue("NCATSTranslator/Babel#1109", "failed", "x", issue_state="closed", issue_failing_assertions=1),
        ]
    )
    text = render(result, "2026jul22")
    proposed = text.split("== Proposed entries for tests/expectations.yaml")[1].split("\n\n", 1)[1]

    # As proposed, the loader refuses them: nobody can commit an unexplained override.
    with pytest.raises(ValueError, match="still says TODO"):
        parse_expectations(proposed, ALLOWLIST)

    expectations = parse_expectations(proposed.replace("reason: TODO", "reason: because"), ALLOWLIST)
    nodenorm = expectations.for_sheet_row("nodenorm", 318)
    assert (nodenorm.expect_pass, nodenorm.query_id, nodenorm.query_label) == (False, "UMLS:C0000318", "a label")
    # The Preferred ID is left out when there is something else to match on...
    assert nodenorm.preferred_id is None
    # ...a label with YAML syntax in it survives quoting...
    assert expectations.for_sheet_row("nameres", 85).query_label == 'say "hi": yes'
    assert expectations.for_sheet_row("nameres", 85).expect_pass is True
    # ...and a row with neither a Query ID nor a Query Label is matched on its Preferred ID.
    assert expectations.for_sheet_row("nameres", 90).preferred_id == "MONDO:2"
    assert expectations.for_issue("NCATSTranslator/Babel#900").expect_pass is True
    assert expectations.for_issue("NCATSTranslator/Babel#1109").expect_pass is False


def test_without_a_release_the_proposals_cannot_be_loaded_as_they_are():
    text = render(run([row("nodenorm", 318)]), None)
    assert "checked_on: TODO" in text
    assert text.startswith("Triage of 1 tests on ci\n")


def test_a_cell_that_cannot_be_written_faithfully_is_not_proposed():
    # An ANSI escape in the Query ID: sanitising it would change it, and the changed value
    # would not match the row.
    result = run([row("nodenorm", 318, props={"query_id": "UMLS:\x1b[31mC1"})])
    text = render(result, "2026jul22")
    assert "\x1b" not in text
    assert "Row 318: its cells cannot be written here safely" in text
    assert "- row: 318" not in text


def test_untrusted_text_is_escaped_and_truncated():
    hostile = "\x1b[2Jcleared‮" + "x" * 5000
    result = run(
        [
            row("nodenorm", 318, msg=hostile + "\nsecond line"),
            record("tests/nodenorm/test_x.py::test_y[{target}-" + "\x07" * 3 + "]", "failed", hostile),
        ]
    )
    text = render(result, "2026jul22")
    assert "\x1b" not in text and "‮" not in text and "\x07" not in text
    assert "\\x1b[2Jcleared" in text
    assert len(text) < 3000


def test_a_long_message_keeps_its_beginning_and_its_end():
    # A sheet row's message says what went wrong at the very end, after the whole row.
    message = "AssertionError: Queried UMLS:C1 on https://nodenorm.invalid/ with test_row " + "x" * 900
    message += " but normalized to UMLS:C1, not expected identifier CHEBI:2.\nassert 'UMLS:C1' == 'CHEBI:2'"
    (item,) = run([row("nodenorm", 318, msg=message)]).rows_to_expect_fail
    assert item.message.startswith("AssertionError: Queried UMLS:C1")
    assert item.message.endswith("not expected identifier CHEBI:2.")
    assert " … " in item.message and len(item.message) < 400


def test_blocklist_tests_are_counted_and_never_described():
    blocklist = "tests/nameres/test_blocklist.py::test_check_blocklist_entry[blocklist_entry7-{target}]"
    result = run([record(blocklist, "failed", "BlocklistEntry(Query='a slur', Submitter='someone')")])
    text = render(result, "2026jul22")

    assert result.needs_attention
    assert "Blocklist tests: 1 failed" in text
    assert "slur" not in text and "someone" not in text and "blocklist_entry7" not in text


def test_a_test_with_no_target_is_included():
    # The checks that every expectations.yaml entry names something run once, not per target.
    untargeted = record(
        "tests/test_environment/test_env.py::test_sheet_expectations_name_rows_with_tests", "failed", "x"
    )
    del untargeted["props"]["target"]
    result = run([untargeted])
    assert labels(result.other) == ["test_environment/test_env.py::test_sheet_expectations_name_rows_with_tests"]


def test_a_test_takes_its_worst_record():
    # A closed issue's failing subtest and its passing parent share a node ID.
    passing = issue("NCATSTranslator/Babel#1109", "passed", issue_state="closed", issue_failing_assertions=1)
    failing = issue("NCATSTranslator/Babel#1109", "failed", "resolves to X", issue_state="closed")
    result = run([passing, failing])
    assert result.counts == {"failed": 1}
    assert labels(result.issues_failing_while_closed) == ["NCATSTranslator/Babel#1109"]


def test_diff_lists_every_test_whose_outcome_changed():
    before = collect(
        [row("nodenorm", 318), row("nodenorm", 141, "failed", XPASS), row("nodenorm", 2, "passed", None)],
        "ci",
        TARGETS,
        ALLOWLIST,
    )
    after = collect(
        [
            row("nodenorm", 318, "skipped", "expected", wasxfail=True),
            row("nodenorm", 141, "passed", None),
            row("nodenorm", 2, "passed", None),
            row("nodenorm", 5, "passed", None),
        ],
        "ci",
        TARGETS,
        ALLOWLIST,
    )
    changes = diff_runs(before, after)

    assert {change: labels(items) for change, items in changes.items()} == {
        ("failed", "xfailed"): ["NodeNorm row 318"],
        ("xpassed", "passed"): ["NodeNorm row 141"],
        ("absent", "passed"): ["NodeNorm row 5"],
    }
    text = render_changes(changes)
    assert "3 tests changed outcome" in text
    assert "failed → xfailed: 1" in text
    assert "no test changed outcome" in render_changes(diff_runs(after, after))


def test_diff_withholds_blocklist_tests():
    blocklist = "tests/nameres/test_blocklist.py::test_check_blocklist_entry[blocklist_entry7-{target}]"
    before = collect([record(blocklist, "passed")], "ci", TARGETS, ALLOWLIST)
    after = collect([record(blocklist, "failed", "BlocklistEntry(...)")], "ci", TARGETS, ALLOWLIST)
    text = render_changes(diff_runs(before, after))
    assert "1 blocklist tests (details are withheld)" in text
    assert "blocklist_entry7" not in text


# --- the command line -----------------------------------------------------------------------


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "targets.ini").write_text(
        "[DEFAULT]\nRepositories =\n    NCATSTranslator/Babel\n\n"
        "[ci]\nNodeNormURL = https://nodenorm.invalid/\nNodeNormBackend = elasticsearch\n\n"
        "[dev]\nNodeNormURL = https://dev.invalid/\n"
    )
    (tmp_path / "expectations.yaml").write_text("google_sheet:\n  nodenorm: []\n")

    def write(name, records):
        path = tmp_path / name
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
        return str(path)

    def main(*args):
        return release_triage.main(
            [
                "--targets-ini",
                str(tmp_path / "targets.ini"),
                "--expectations",
                str(tmp_path / "expectations.yaml"),
                *args,
            ]
        )

    return write, main


def test_main_exits_1_when_something_needs_attention(workspace, capsys):
    write, main = workspace
    assert main("--jsonl", write("ci.jsonl", [row("nodenorm", 318)]), "--checked-on", "2026jul22") == 1
    out = capsys.readouterr().out
    assert "Sheet rows that fail but are expected to pass: 1" in out
    assert "checked_on: 2026jul22" in out


def test_main_exits_0_on_a_clear_run_without_asking_the_service_anything(workspace, capsys, monkeypatch):
    write, main = workspace

    def no_network(*args, **kwargs):
        raise AssertionError("a clear run has nothing to stamp, so it must not fetch /status")

    monkeypatch.setattr(release_triage, "fetch_status", no_network)
    assert main("--jsonl", write("ci.jsonl", [row("nodenorm", 2, "passed", None)])) == 0
    assert "ci is clear" in capsys.readouterr().out


def test_main_reads_the_release_from_status_when_not_told(workspace, capsys, monkeypatch):
    write, main = workspace
    asked = []

    def fake_status(url, service):
        asked.append((url, service))
        return {"babel_version": "2026sep24"}

    monkeypatch.setattr(release_triage, "fetch_status", fake_status)
    assert main("--jsonl", write("ci.jsonl", [row("nodenorm", 318)])) == 1
    assert asked == [("https://nodenorm.invalid/status", "nodenorm")]
    assert "checked_on: 2026sep24" in capsys.readouterr().out


def test_main_leaves_todo_when_status_reports_no_release(workspace, capsys, monkeypatch):
    write, main = workspace
    monkeypatch.setattr(release_triage, "fetch_status", lambda url, service: {"error": "ConnectionError"})
    assert main("--jsonl", write("ci.jsonl", [row("nodenorm", 318)])) == 1
    assert "checked_on: TODO" in capsys.readouterr().out


def test_main_exits_2_when_the_file_has_nothing_for_the_target(workspace, capsys):
    # A run against the wrong target must not read as "ci is clear".
    write, main = workspace
    assert main("--jsonl", write("dev.jsonl", [row("nodenorm", 318, target="dev")])) == 2
    assert "holds no results for target 'ci'" in capsys.readouterr().err


def test_main_lists_changes_since_a_baseline(workspace, capsys):
    write, main = workspace
    before = write("before.jsonl", [row("nodenorm", 318)])
    after = write("after.jsonl", [row("nodenorm", 318, "skipped", "expected", wasxfail=True)])
    assert main("--jsonl", after, "--baseline", before) == 0
    assert "failed → xfailed: 1" in capsys.readouterr().out


def test_main_rejects_an_unknown_target(workspace):
    write, main = workspace
    with pytest.raises(SystemExit):
        main("--jsonl", write("ci.jsonl", []), "--target", "localhost")


def test_main_lists_only_differences_on_another_target(workspace, capsys):
    write, main = workspace
    records = [row("nodenorm", 318, target="dev")]
    assert main("--jsonl", write("dev.jsonl", records), "--target", "dev", "--checked-on", "2026jul22") == 1
    out = capsys.readouterr().out
    assert "== Where dev differs from ci: 1" in out
    assert "Proposed entries" not in out
