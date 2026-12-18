"""Unit tests for tests/expectations.yaml in the dashboard report: the "expectations" section
listing every entry, and the "expectation" on each result an entry applies to. No network: the
generator is fed literal records and inline expectations files."""

import collections
import configparser
import json
from pathlib import Path

import pytest

from babel_validation.core.expectations import ExpectationsError, parse_expectations
from babel_validation.tools import generate_report
from babel_validation.tools.generate_report import build_expectations, build_results, result_expectation

pytestmark = pytest.mark.unit

TARGETS = ["prod", "ci", "dev"]
ALLOWLIST = ["ncatstranslator/babel", "translatorsri/babel-validation"]

NODENORM_ROW = "nodenorm/test_nodenorm_from_gsheet.py::test_normalization[%sx:row=131]"
NAMERES_ROW = "nameres/test_nameres_from_gsheet.py::test_label[%sx:row=%d]"
ISSUE_TEST = "github_issues/test_github_issues.py::test_github_issue[%s%s]"

EXPECTATIONS_YAML = """
google_sheet:
  nodenorm:
    - row: 131
      query_id: "MONDO:0005148"
      expect: fail
      reason: NodeNorm ES returns null for this CURIE
      issue: biothings/NodeNormalizationAPI#61
      checked_on: 2026jul22
    - row: 7
      query_label: "water"
      expect: pass
      reason: Fixed in this release
      issue: NCATSTranslator/Babel#12
      checked_on: 2026jul22
  nameres:
    - row: 5
      query_label: "aspirin"
      expect: fail
      reason: Not the top hit yet
      checked_on: 2026jul22
github_issues:
  - issue: NCATSTranslator/Babel#900
    expect: pass
    reason: BabelTests pass; held open until the whole issue is verified
    checked_on: 2026jul22
  - issue: NCATSTranslator/Babel#1109
    expect: fail
    reason: Closed, but the fix is not in the release ci serves
    checked_on: 2026jul22
"""

TARGETS_INI = (
    "[DEFAULT]\nRepositories =\n    NCATSTranslator/Babel\n\n"
    "[dev]\nNodeNormURL = https://nn.example/\nNameResURL = https://nr.example/\n"
)


def _record(nodeid, outcome="passed", wasxfail=False, msg=None, props=None):
    return {"id": nodeid, "when": "call", "outcome": outcome, "wasxfail": wasxfail, "props": props or {}, "msg": msg}


# The properties a run records when it applies an entry (tests/conftest.py and
# tests/github_issues/test_github_issues.py).
ROW_FAIL = {"row_expectation": "fail"}
HELD_OPEN = {"issue_expectation": "pass", "issue_state": "open"}


def _expectations(text=EXPECTATIONS_YAML):
    return parse_expectations(text, ALLOWLIST)


@pytest.fixture
def no_status(monkeypatch):
    """build_report() fetches each target's /status; answer it without a network."""
    monkeypatch.setattr(generate_report, "fetch_status", lambda url, service: {"status": "ok"})


def _report(expectations=None):
    config = configparser.ConfigParser()
    config.read_string(TARGETS_INI)
    counts = {target: collections.Counter() for target in ["dev", "?"]}
    counts["dev"]["passed"] = 1
    return generate_report.build_report({}, counts, True, ["dev"], ALLOWLIST, config, expectations)


class TestResultExpectation:
    def test_an_overridden_sheet_row_carries_its_entry(self):
        records = [
            _record(NODENORM_ROW % "dev-", "skipped", wasxfail=True, props=ROW_FAIL),
            # The same row number in the other service has no entry of its own.
            _record(NAMERES_ROW % ("dev-", 131)),
        ]
        results, _, _ = build_results(records, TARGETS, ALLOWLIST, _expectations())
        assert results[NODENORM_ROW % ""]["expectation"] == {
            "expect": "fail",
            "reason": "NodeNorm ES returns null for this CURIE",
            "checked_on": "2026jul22",
            "issue": "biothings/NodeNormalizationAPI#61",
        }
        assert "expectation" not in results[NAMERES_ROW % ("", 131)]

    def test_an_issue_result_carries_its_entry_whatever_the_case_of_its_id(self):
        records = [
            _record(ISSUE_TEST % ("dev-", "ncatstranslator/babel#900"), props=HELD_OPEN),
            _record(ISSUE_TEST % ("dev-", "NCATSTranslator/Babel#71")),
        ]
        results, _, _ = build_results(records, TARGETS, ALLOWLIST, _expectations())
        by_issue = {result["issue"]: result for result in results.values()}
        # The result already names the issue, so the expectation does not repeat it.
        assert by_issue["ncatstranslator/babel#900"]["expectation"] == {
            "expect": "pass",
            "reason": "BabelTests pass; held open until the whole issue is verified",
            "checked_on": "2026jul22",
        }
        assert "expectation" not in by_issue["NCATSTranslator/Babel#71"]

    def test_the_entry_is_on_the_result_once_whichever_targets_ran(self):
        records = [_record(NODENORM_ROW % "dev-", "failed", props=ROW_FAIL), _record(NODENORM_ROW % "prod-")]
        results, _, _ = build_results(records, TARGETS, ALLOWLIST, _expectations())
        (result,) = results.values()
        assert set(result["outcomes"]) == {"dev", "prod"}
        assert result["expectation"]["expect"] == "fail"

    def test_results_have_no_expectation_without_the_file(self):
        results, _, _ = build_results([_record(NODENORM_ROW % "dev-", "failed")], TARGETS, ALLOWLIST)
        (result,) = results.values()
        assert "expectation" not in result

    def test_a_blocklist_result_never_gains_an_expectation(self):
        # Shaped like the NameRes sheet row that has an entry, to show an entry is not matched
        # on a row number alone.
        key = "nameres/test_blocklist.py::test_blocklist_entry[x:row=5]"
        records = [_record("nameres/test_blocklist.py::test_blocklist_entry[dev-x:row=5]", "failed", msg="secret")]
        results, _, _ = build_results(records, TARGETS, ALLOWLIST, _expectations())
        assert results[key] == {"kind": "blocklist", "outcomes": {"dev": {"o": "failed"}}}
        # Nor if something upstream were to describe it as a sheet row.
        forged = {"kind": "gsheet", "row": 5}
        assert result_expectation(key, forged, ROW_FAIL, _expectations(), ALLOWLIST) is None
        assert result_expectation(NAMERES_ROW % ("", 5), forged, ROW_FAIL, _expectations(), ALLOWLIST)

    def test_a_sheet_row_outside_the_two_services_is_not_matched(self):
        # Entries are per service, and the service is the directory the test is in.
        key = "other/test_other_from_gsheet.py::test_x[x:row=131]"
        assert result_expectation(key, {"kind": "gsheet", "row": 131}, ROW_FAIL, _expectations(), ALLOWLIST) is None

    def test_a_row_the_run_did_not_apply_its_entry_to_has_none(self):
        # A row inserted above it moves the entry onto another row, which then records only an
        # expectation problem and fails; the dashboard must not quote the entry beside it.
        info = {"kind": "gsheet", "row": 131}
        key = NODENORM_ROW % ""
        assert result_expectation(key, info, {}, _expectations(), ALLOWLIST) is None
        # Nor if the run applied an entry that the file has since changed.
        assert result_expectation(key, info, {"row_expectation": "pass"}, _expectations(), ALLOWLIST) is None
        results, _, _ = build_results([_record(NODENORM_ROW % "dev-", "error")], TARGETS, ALLOWLIST, _expectations())
        assert "expectation" not in results[key]

    def test_an_issue_entry_needs_the_run_to_have_applied_it_against_the_state(self):
        info = {"kind": "issue", "issue": "NCATSTranslator/Babel#900"}
        key = ISSUE_TEST % ("", info["issue"])
        assert result_expectation(key, info, HELD_OPEN, _expectations(), ALLOWLIST)
        # Not recorded: the run did not apply it.
        assert result_expectation(key, info, {"issue_state": "open"}, _expectations(), ALLOWLIST) is None
        # Recorded, but the issue is closed, so "expect: pass" repeats its state and the test
        # fails asking for the entry to be deleted: it overrides nothing.
        redundant = {"issue_expectation": "pass", "issue_state": "closed"}
        assert result_expectation(key, info, redundant, _expectations(), ALLOWLIST) is None


class TestHostileText:
    def test_a_reason_is_escaped_and_cut(self):
        # The file is checked in, but its text reaches a public page like any other. Written
        # with YAML escapes, so the loader hands over a real ESC, bidi override and zero-width
        # space.
        hostile = "\\x1b[31mred\\u202Edesrever\\u200b<script>alert(1)</script> " + "A" * 2000
        text = EXPECTATIONS_YAML.replace("NodeNorm ES returns null for this CURIE", f'"{hostile}"')
        expectations = _expectations(text)
        assert "\x1b" in expectations.for_sheet_row("nodenorm", 131).reason
        record = _record(NODENORM_ROW % "dev-", "failed", props=ROW_FAIL)
        results, _, _ = build_results([record], TARGETS, ALLOWLIST, expectations)
        (result,) = results.values()
        listed = build_expectations(expectations, ALLOWLIST)["sheet_rows"][0]
        for reason in (result["expectation"]["reason"], listed["reason"]):
            assert all(ch.isprintable() for ch in reason)
            assert "\\x1b[31mred\\u202edesrever\\u200b" in reason
            # Not HTML-escaped here: the website renders it as text, never as markup.
            assert "<script>" in reason
            assert reason.endswith("…[truncated]")
            assert len(reason) < 1100


class TestSection:
    def test_it_lists_every_entry_even_with_no_results(self, no_status):
        # The section comes from the file, not from the run.
        section = _report(_expectations())["expectations"]
        assert section["issues"] == [
            {
                "expect": "pass",
                "reason": "BabelTests pass; held open until the whole issue is verified",
                "checked_on": "2026jul22",
                "issue": "NCATSTranslator/Babel#900",
                "issue_linked": True,
            },
            {
                "expect": "fail",
                "reason": "Closed, but the fix is not in the release ci serves",
                "checked_on": "2026jul22",
                "issue": "NCATSTranslator/Babel#1109",
                "issue_linked": True,
            },
        ]
        assert [(row["service"], row["row"], row["expect"]) for row in section["sheet_rows"]] == [
            ("nodenorm", 131, "fail"),
            ("nodenorm", 7, "pass"),
            ("nameres", 5, "fail"),
        ]

    def test_an_issue_outside_the_allowlist_is_named_but_not_linked(self):
        section = build_expectations(_expectations(), ALLOWLIST)
        rows = {(row["service"], row["row"]): row for row in section["sheet_rows"]}
        assert rows[("nodenorm", 131)]["issue"] == "biothings/NodeNormalizationAPI#61"
        assert "issue_linked" not in rows[("nodenorm", 131)]
        assert rows[("nodenorm", 7)]["issue"] == "NCATSTranslator/Babel#12"
        assert rows[("nodenorm", 7)]["issue_linked"] is True
        # A row entry need not name an issue at all.
        assert "issue" not in rows[("nameres", 5)]
        assert "issue_linked" not in rows[("nameres", 5)]

    def test_a_row_is_its_service_and_number_only(self, no_status):
        # The cells an entry is checked against stay in the file, and nothing links a sheet.
        dumped = json.dumps(_report(_expectations())["expectations"])
        for withheld in ("MONDO:0005148", "water", "aspirin", "query_id", "query_label", "docs.google.com"):
            assert withheld not in dumped

    def test_a_report_built_without_the_file_has_no_section(self, no_status):
        assert "expectations" not in _report()


class TestMain:
    @pytest.fixture
    def run(self, tmp_path, no_status):
        """
        Returns a callable that runs main() over one passing sheet row and an expectations
        file with the given text (None: no file), and the directory it writes into.
        """
        raw = tmp_path / "raw"
        raw.mkdir()
        record = _record(NODENORM_ROW % "dev-", props=ROW_FAIL)
        (raw / "dev.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
        (tmp_path / "targets.ini").write_text(TARGETS_INI, encoding="utf-8")
        expectations = tmp_path / "expectations.yaml"
        out = tmp_path / "out"

        def run(text):
            if text is not None:
                expectations.write_text(text, encoding="utf-8")
            argv = ["--raw-dir", str(raw), "--targets-ini", str(tmp_path / "targets.ini"), "--out-dir", str(out)]
            return generate_report.main([*argv, "--expectations", str(expectations)])

        return run, out

    def test_the_report_carries_the_entries(self, run):
        run, out = run
        assert run(EXPECTATIONS_YAML.replace("biothings/NodeNormalizationAPI#61", "NCATSTranslator/Babel#61")) == 0
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
        assert len(report["expectations"]["issues"]) == 2
        assert len(report["expectations"]["sheet_rows"]) == 3
        (result,) = report["results"].values()
        assert result["expectation"]["expect"] == "fail"
        assert result["expectation"]["issue_linked"] is True

    def test_a_missing_file_fails_and_writes_nothing(self, run):
        # Not a report without the section: that would say nothing is held open and no row is
        # overridden.
        run, out = run
        with pytest.raises(ExpectationsError, match="could not be read"):
            run(None)
        assert not out.exists()

    def test_an_invalid_file_fails_and_writes_nothing(self, run):
        run, out = run
        with pytest.raises(ExpectationsError, match="'expect' must be 'pass' or 'fail'"):
            run(EXPECTATIONS_YAML.replace("expect: pass", "expect: maybe"))
        assert not out.exists()

    def test_an_entry_for_a_repository_that_is_not_scanned_fails(self, run):
        # main() passes the Repositories allowlist to the loader, as release_triage does.
        run, out = run
        with pytest.raises(ExpectationsError, match="not one of the Repositories"):
            run(EXPECTATIONS_YAML.replace("NCATSTranslator/Babel#900", "evil/repo#900"))
        assert not out.exists()

    def test_the_default_is_the_checked_in_file(self, tmp_path, monkeypatch, no_status):
        # dashboard.yaml runs the generator from the repository root without --expectations,
        # so the default has to find tests/expectations.yaml from there.
        monkeypatch.chdir(Path(__file__).parent.parent.parent)
        raw = tmp_path / "raw"
        raw.mkdir()
        record = _record("nodenorm/test_nodenorm_from_gsheet.py::test_normalization[ci-x:row=1]")
        (raw / "ci.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
        out = tmp_path / "out"
        argv = ["--raw-dir", str(raw), "--targets-ini", "tests/targets.ini", "--out-dir", str(out)]
        assert generate_report.main(argv) == 0
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
        assert report["expectations"]["issues"]
        assert report["expectations"]["sheet_rows"]
        assert "docs.google.com" not in json.dumps(report["expectations"])
