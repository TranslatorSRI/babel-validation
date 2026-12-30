"""babel_validation.runner, the layer that runs issue assertions without pytest.

Fake NodeNorm and NameRes clients, so nothing touches the network. Everything is imported
from the top-level ``babel_validation`` package, so these also check that public surface.
"""

import pytest
import requests

from babel_validation import (
    Assertion,
    IssueReport,
    ResultRecord,
    TestResult,
    TestStatus,
    run_assertions,
    run_issue_tests,
)

pytestmark = pytest.mark.unit


def _node(identifier, label="label", types=("biolink:SmallMolecule",)):
    return {"id": {"identifier": identifier, "label": label}, "type": list(types)}


class FakeNodeNorm:
    """Stands in for CachedNodeNorm, backed by a {curie: node} dict. Like the real one it
    caches, and ``requests`` records the CURIEs each uncached request would have sent."""

    def __init__(self, resolved=None):
        self.resolved = resolved or {}
        self.requests = []
        self._seen = set()

    def normalize_curies(self, curies, **kwargs):
        uncached = [c for c in curies if c not in self._seen]
        if uncached:
            self.requests.append(uncached)
            self._seen.update(uncached)
        return {c: self.resolved.get(c) for c in curies}

    def normalize_curie(self, curie, **kwargs):
        return self.normalize_curies([curie])[curie]

    def __str__(self):
        return "FakeNodeNorm"


class FakeNameRes:
    def __init__(self, results=None):
        self.results = results if results is not None else []

    def lookup(self, query, **kwargs):
        return self.results

    def __str__(self):
        return "FakeNameRes"


def _run(state, assertions, *, nodenorm, nameres=None):
    return run_assertions(
        "org/repo#1", "https://example/1", state, assertions, nodenorm=nodenorm, nameres=nameres or FakeNameRes()
    )


def resolves():
    return FakeNodeNorm({"CHEBI:15365": _node("CHEBI:15365")})


def test_closed_issue_that_passes_is_left_alone():
    report = _run("closed", [Assertion("Resolves", [["CHEBI:15365"]])], nodenorm=resolves())
    assert report.all_passed and not report.reopened and not report.closeable


def test_closed_issue_that_fails_should_be_reopened():
    report = _run("closed", [Assertion("Resolves", [["CHEBI:15365"]])], nodenorm=FakeNodeNorm())
    assert report.has_failures and report.reopened and not report.closeable


def test_open_issue_that_passes_is_closeable():
    report = _run("open", [Assertion("Resolves", [["CHEBI:15365"]])], nodenorm=resolves())
    assert report.closeable and not report.reopened


def test_open_issue_that_fails_is_neither():
    report = _run("open", [Assertion("Resolves", [["CHEBI:15365"]])], nodenorm=FakeNodeNorm())
    assert report.has_failures and not report.closeable and not report.reopened


def test_unknown_assertion_is_recorded_not_run_and_blocks_closeable():
    report = _run(
        "open",
        [Assertion("NotARealAssertion", [["CHEBI:1"]]), Assertion("Resolves", [["CHEBI:15365"]])],
        nodenorm=resolves(),
    )
    assert report.unknown_assertions == ["NotARealAssertion"]
    assert report.all_passed and not report.closeable


@pytest.mark.parametrize("state", ["open", "closed"])
def test_an_unknown_assertion_needs_attention_even_when_the_rest_pass(state):
    """A typo next to a passing assertion: neither closeable nor reopened, so only this flags it."""
    report = _run(
        state,
        [Assertion("Resolvs", [["CHEBI:15365"]]), Assertion("Resolves", [["CHEBI:15365"]])],
        nodenorm=resolves(),
    )
    assert not report.closeable and not report.reopened and not report.tested_nothing
    assert report.needs_attention


def test_needs_attention_covers_errors_and_empty_runs_but_not_a_clean_verdict():
    assert _run("open", [], nodenorm=FakeNodeNorm()).needs_attention
    assert _run("open", [Assertion("Resolves", [["CHEBI:15365"]])], nodenorm=DownNodeNorm()).needs_attention
    for state in ("open", "closed"):
        for nodenorm in (resolves(), FakeNodeNorm()):
            assert not _run(state, [Assertion("Resolves", [["CHEBI:15365"]])], nodenorm=nodenorm).needs_attention


def test_nothing_ran_is_not_closeable():
    report = _run("open", [], nodenorm=FakeNodeNorm())
    assert isinstance(report, IssueReport)
    assert (report.issue_id, report.url, report.is_open) == ("org/repo#1", "https://example/1", True)
    assert report.tested_nothing and not report.closeable


@pytest.mark.parametrize("state", ["open", "closed"])
def test_an_issue_that_tested_nothing_says_so_whatever_its_state(state):
    """Neither closeable nor reopened can flag it, so a caller needs tested_nothing to see it."""
    report = _run(state, [Assertion("NotARealAssertion", [["CHEBI:1"]])], nodenorm=FakeNodeNorm())
    assert report.tested_nothing
    assert not report.closeable and not report.reopened
    assert not _run(state, [Assertion("Resolves", [["CHEBI:15365"]])], nodenorm=resolves()).tested_nothing


@pytest.mark.parametrize("state", ["open", "closed"])
def test_an_issue_whose_results_were_all_skipped_tested_nothing(state):
    """A skip is neither a pass nor a failure, so an all-skipped issue is not closeable."""
    report = IssueReport("org/repo#1", "https://example/1", state)
    report.results.append(ResultRecord("Resolves", TestResult(status=TestStatus.Skipped, message="skipped")))
    assert not report.all_passed and report.tested_nothing
    assert not report.closeable and not report.reopened

    report.results.append(ResultRecord("Resolves", TestResult(status=TestStatus.Passed, message="passed")))
    assert report.all_passed and not report.tested_nothing


def test_every_result_names_its_assertion_and_each_assertion_is_one_request():
    nodenorm = FakeNodeNorm({"CHEBI:1": _node("CHEBI:1"), "CHEBI:2": _node("CHEBI:2")})
    report = _run("closed", [Assertion("Resolves", [["CHEBI:1"], ["CHEBI:2"]])], nodenorm=nodenorm)
    assert [(type(r), r.assertion, r.status) for r in report.results] == [
        (ResultRecord, "Resolves", TestStatus.Passed)
    ] * 2
    assert len(nodenorm.requests) == 1, "the param_sets of one assertion should share a request"


def test_needed_fails_once_however_many_param_sets():
    report = _run("open", [Assertion("Needed", [["a"], ["b"], ["c"]])], nodenorm=FakeNodeNorm())
    # Once against each service, as the pytest suite has always counted it.
    assert [r.message for r in report.failed_results] == ["Test needed for issue"] * 2


def test_search_by_name_runs_against_nameres():
    nodenorm = FakeNodeNorm({"CHEBI:15377": _node("CHEBI:15377", "water")})
    report = _run(
        "closed",
        [Assertion("SearchByName", [["water", "CHEBI:15377"]])],
        nodenorm=nodenorm,
        nameres=FakeNameRes([{"curie": "CHEBI:15377"}]),
    )
    assert report.all_passed


class DownNodeNorm(FakeNodeNorm):
    """Answers for the CURIEs it was given, and is down for any other."""

    def normalize_curies(self, curies, **kwargs):
        if any(c not in self.resolved for c in curies):
            raise requests.ConnectionError("NodeNorm is down")
        return super().normalize_curies(curies, **kwargs)


@pytest.mark.parametrize("state", ["open", "closed"])
def test_a_service_error_is_kept_as_the_error_never_as_a_result(state):
    report = _run(state, [Assertion("Resolves", [["CHEBI:15365"]])], nodenorm=DownNodeNorm())
    assert isinstance(report.error, requests.ConnectionError)
    assert report.results == []
    # Not a pass, not a failure, and not "tested nothing", which would hide the outage's cause.
    assert not report.closeable and not report.reopened and not report.tested_nothing


def test_results_before_an_error_are_kept():
    report = _run(
        "open",
        [
            Assertion("Resolves", [["CHEBI:15365"]]),
            Assertion("Resolves", [["CHEBI:404"]]),
            Assertion("NotARealAssertion", [["CHEBI:1"]]),
        ],
        nodenorm=DownNodeNorm({"CHEBI:15365": _node("CHEBI:15365")}),
    )
    assert [r.status for r in report.results] == [TestStatus.Passed]
    assert isinstance(report.error, requests.ConnectionError)
    # Found before anything ran, so the error did not hide it.
    assert report.unknown_assertions == ["NotARealAssertion"]
    assert report.all_passed and not report.closeable


def test_one_bad_issue_does_not_stop_the_others(github_issues_test_cases, monkeypatch):
    """Anyone who can file an issue could otherwise empty every report with one bad body."""
    from tests.github_issues.unit._helpers import _mock_issue

    malformed = _mock_issue("{{BabelTest| |CHEBI:15365}}", number=1)
    malformed.state = "open"
    down = _mock_issue("{{BabelTest|Resolves|CHEBI:404}}", number=2)
    down.state = "closed"
    good = _mock_issue("{{BabelTest|Resolves|CHEBI:15365}}", number=3)
    good.state = "open"
    monkeypatch.setattr(
        github_issues_test_cases, "get_issues_with_tests", lambda repos=None: iter([malformed, down, good])
    )

    reports = run_issue_tests(
        github_issues_test_cases,
        nodenorm=DownNodeNorm({"CHEBI:15365": _node("CHEBI:15365")}),
        nameres=FakeNameRes(),
    )
    assert [(r.issue_id, type(r.error), r.closeable) for r in reports] == [
        ("test-org/test-repo#1", ValueError, False),
        ("test-org/test-repo#2", requests.ConnectionError, False),
        ("test-org/test-repo#3", type(None), True),
    ]
    assert "Missing assertion name" in str(reports[0].error)


def test_run_issue_tests_reports_each_issue(github_issues_test_cases, monkeypatch):
    from tests.github_issues.unit._helpers import _mock_issue

    open_issue = _mock_issue("{{BabelTest|Resolves|CHEBI:15365}}", number=1)
    open_issue.state = "open"
    closed_issue = _mock_issue("{{BabelTest|Resolves|CHEBI:404}}", number=2)
    closed_issue.state = "closed"
    monkeypatch.setattr(
        github_issues_test_cases, "get_issues_with_tests", lambda repos=None: iter([open_issue, closed_issue])
    )

    reports = run_issue_tests(github_issues_test_cases, nodenorm=resolves(), nameres=FakeNameRes())
    assert [(r.issue_id, r.closeable, r.reopened) for r in reports] == [
        ("test-org/test-repo#1", True, False),
        ("test-org/test-repo#2", False, True),
    ]


def test_an_empty_issue_ids_list_runs_no_issues(github_issues_test_cases, monkeypatch):
    """A UI passing the user's selection must not turn "none selected" into "run everything"."""

    def search(repos=None):
        raise AssertionError("an empty issue_ids list fell through to the search")

    monkeypatch.setattr(github_issues_test_cases, "get_issues_with_tests", search)
    assert run_issue_tests(github_issues_test_cases, issue_ids=[], nodenorm=resolves(), nameres=FakeNameRes()) == []
