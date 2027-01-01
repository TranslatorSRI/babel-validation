"""How test_github_issue reports an issue: XFAIL, strict XPASS, a pass, or a real failure.

These run test_github_issue itself in an inner pytest session (pytester), with the issue,
its parsed assertions and the services replaced by fakes, because the outcome depends on
the xfail marker the test adds to its own node, which only a pytest run applies.

An issue is expected to fail while it is open and to pass once it is closed, unless
tests/expectations.yaml has an entry for it; the second half of this file covers those.
"""

import pytest

pytestmark = pytest.mark.unit

pytest_plugins = ["pytester"]

CONFTEST = """
import pytest
import requests
from types import SimpleNamespace

from babel_validation.core.expectations import Expectations, parse_expectations
from babel_validation.core.testrow import TestResult, TestStatus

BEHAVIOUR = {behaviour!r}
STATE = {state!r}
EXPECT = {expect!r}


class FakeAssertion:
    assertion = "resolves"
    param_sets = [["MONDO:0005015"]]
    is_known = True

    def run(self, nodenorm, nameres, pass_if_found_in_top=5):
        yield from self.test_with_nodenorm(nodenorm)
        yield from self.test_with_nameres(nodenorm, nameres, pass_if_found_in_top)

    def test_with_nodenorm(self, nodenorm):
        if BEHAVIOUR == "raises":
            raise requests.ConnectionError("NodeNorm is down")
        if BEHAVIOUR == "empty":
            return []
        status = TestStatus.Passed if BEHAVIOUR == "passes" else TestStatus.Failed
        if BEHAVIOUR == "fails_then_raises":
            return [TestResult(status=status, message="failed before the outage")]
        return [TestResult(status=status, message=BEHAVIOUR)]

    def test_with_nameres(self, nodenorm, nameres, pass_if_found_in_top):
        if BEHAVIOUR == "fails_then_raises":
            raise requests.ConnectionError("NameRes is down")
        return []


class FakeTestCases:
    def get_test_issues_from_issue(self, issue):
        return [] if BEHAVIOUR == "no_tests" else [FakeAssertion()]


@pytest.fixture
def target_info():
    return {{"NodeNormURL": "https://nodenorm.invalid/", "NameResURL": "https://nameres.invalid/"}}


@pytest.fixture
def github_issue_id():
    return "test-org/test-repo#1"


@pytest.fixture
def github_issue():
    return SimpleNamespace(state=STATE, title="A title", html_url="https://github.com/test-org/test-repo/issues/1")


@pytest.fixture
def github_issues_test_cases():
    return FakeTestCases()


@pytest.fixture
def expectations():
    if EXPECT is None:
        return Expectations.none()
    return parse_expectations(
        "github_issues:\\n"
        "  - issue: test-org/test-repo#1\\n"
        f"    expect: {{EXPECT}}\\n"
        "    reason: the fix is merged but not built yet\\n"
        "    checked_on: 2026jul22\\n"
    )
"""


@pytest.mark.parametrize(
    "state, behaviour, outcome, output",
    [
        # The expected state of an open issue.
        ("open", "fails", {"xfailed": 1}, None),
        # Looks closeable: strict XPASS, reported as a failure.
        ("open", "passes", {"failed": 1}, "*XPASS(strict)*"),
        # An outage is not the issue's bug, so it must not read as XFAIL.
        ("open", "raises", {"failed": 1}, "*ConnectionError: NodeNorm is down*"),
        # Nothing was checked, so it must not read as the expected XFAIL...
        ("open", "empty", {"failed": 1}, "*produced no passing or failing results*"),
        # ...or, for a closed issue, as a pass.
        ("closed", "empty", {"failed": 1}, "*produced no passing or failing results*"),
        ("closed", "passes", {"passed": 1}, None),
        # An outage after a result: the result is still reported, and so is the outage.
        ("closed", "fails_then_raises", {"failed": 2}, "*failed before the outage*"),
        ("closed", "fails_then_raises", {"failed": 2}, "*ConnectionError: NameRes is down*"),
        ("open", "fails_then_raises", {"failed": 1}, "*ConnectionError: NameRes is down*"),
        # The search matched a keyword in a body that carries no assertion.
        ("open", "no_tests", {"skipped": 1}, None),
    ],
)
def test_issue_outcome(pytester, state, behaviour, outcome, output):
    run_issue(pytester, state, behaviour, None, outcome, output)


@pytest.mark.parametrize(
    "state, behaviour", [("open", "fails"), ("closed", "passes"), ("closed", "fails"), ("open", "empty")]
)
def test_what_was_tested_is_recorded_once(pytester, state, behaviour):
    """The dashboard's title and assertions are on the test's own record, and the assertions, which
    can be long, are not repeated on the record of every subtest."""
    pytester.makeconftest(CONFTEST.format(behaviour=behaviour, state=state, expect=None))
    pytester.makepyfile(test_inner="from tests.github_issues.test_github_issues import test_github_issue\n")
    reports = pytester.inline_run("-p", "no:cacheprovider").getreports("pytest_runtest_logreport")
    calls = [dict(report.user_properties) for report in reports if report.when == "call"]
    assert calls and all(props["issue_title"] == "A title" for props in calls)
    assert [props["issue_assertions"] for props in calls if "issue_assertions" in props] == [
        {"total": 1, "statements": [{"text": "MONDO:0005015 resolves", "curies": ["MONDO:0005015"]}]}
    ]


def run_issue(pytester, state, behaviour, expect, outcome, output):
    pytester.makeconftest(CONFTEST.format(behaviour=behaviour, state=state, expect=expect))
    pytester.makepyfile(test_inner="from tests.github_issues.test_github_issues import test_github_issue\n")
    result = pytester.runpytest_inprocess("-p", "no:cacheprovider")
    result.assert_outcomes(**outcome)
    # failed=1 alone would also pass if test_github_issue broke for some unrelated reason,
    # such as reading an attribute the fake issue lacks; check it failed for this one.
    if output:
        result.stdout.fnmatch_lines([output])


@pytest.mark.parametrize(
    "state, behaviour, expect, outcome, output",
    [
        # An open issue whose assertions pass, kept open while the rest of it is checked: it
        # passes, instead of failing every run as a strict XPASS until someone closes it.
        ("open", "passes", "pass", {"passed": 1}, None),
        # If it then stops passing, that is a regression and has to be seen. Two failures, as
        # for a closed issue: the failing assertion's subtest, and the test that contains it.
        ("open", "fails", "pass", {"failed": 2}, "*open, expected to pass by tests/expectations.yaml*"),
        ("open", "raises", "pass", {"failed": 1}, "*ConnectionError: NodeNorm is down*"),
        ("open", "empty", "pass", {"failed": 1}, "*produced no passing or failing results*"),
        # A closed issue whose fix is not in the release being served yet.
        ("closed", "fails", "fail", {"xfailed": 1}, None),
        # Once the fix arrives the entry is out of date: strict XPASS, naming the file to edit.
        ("closed", "passes", "fail", {"failed": 1}, "*XPASS(strict)*tests/expectations.yaml*"),
        # The entry must not hide an outage or an issue that checked nothing, any more than an
        # open issue's marker does.
        ("closed", "raises", "fail", {"failed": 1}, "*ConnectionError: NodeNorm is down*"),
        ("closed", "fails_then_raises", "fail", {"failed": 1}, "*ConnectionError: NameRes is down*"),
        ("closed", "empty", "fail", {"failed": 1}, "*produced no passing or failing results*"),
        # An entry that says what the issue's state already says does nothing but wait to
        # override the state the next time the issue is closed or reopened.
        ("open", "fails", "fail", {"failed": 1}, "*already expected to fail because it is open*delete*"),
        ("closed", "passes", "pass", {"failed": 1}, "*already expected to pass because it is closed*delete*"),
        # An entry for an issue with no assertions left applies to nothing, and would apply
        # again unreviewed if assertions came back, so it fails rather than skipping with it.
        ("closed", "no_tests", "fail", {"failed": 1}, "*entry for issue*carries no BabelTest assertions*delete*"),
        ("open", "no_tests", "pass", {"failed": 1}, "*entry for issue*carries no BabelTest assertions*delete*"),
    ],
)
def test_issue_outcome_with_an_expectations_entry(pytester, state, behaviour, expect, outcome, output):
    run_issue(pytester, state, behaviour, expect, outcome, output)


def test_the_issue_state_is_recorded_for_the_report(pytester):
    # The raw JSONL then says whether a failure is an open or a closed issue, which decides
    # what to do about it and is otherwise only in the message.
    pytester.makeconftest(CONFTEST.format(behaviour="passes", state="closed", expect=None))
    pytester.makepyfile(test_inner="from tests.github_issues.test_github_issues import test_github_issue\n")
    result = pytester.runpytest_inprocess("-p", "no:cacheprovider", "--junitxml=out.xml", "-o", "junit_family=xunit1")
    result.assert_outcomes(passed=1)
    assert '<property name="issue_state" value="closed"' in (pytester.path / "out.xml").read_text()


def test_the_expectations_check_searches_nothing_when_limited_by_issue(pytester):
    # The search behind all_test_issue_ids covers every repository, and fails the test on a
    # token GitHub refuses; a run limited by --issue skips this check, so must not search.
    pytester.makeconftest(
        """
import pytest

from babel_validation.core.expectations import Expectations


@pytest.fixture
def expectations():
    return Expectations.none()


@pytest.fixture
def selected_github_issues():
    return ["test-org/test-repo#1"]


@pytest.fixture
def all_test_issue_ids():
    pytest.fail("searched GitHub")
"""
    )
    pytester.makepyfile(
        test_inner="from tests.github_issues.test_github_issues import test_issue_expectations_name_collected_issues\n"
    )
    result = pytester.runpytest_inprocess("-p", "no:cacheprovider")
    result.assert_outcomes(skipped=1)
