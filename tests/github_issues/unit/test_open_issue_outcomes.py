"""How test_github_issue reports an issue: XFAIL, strict XPASS, a pass, or a real failure.

These run test_github_issue itself in an inner pytest session (pytester), with the issue,
its parsed assertions and the services replaced by fakes, because the outcome depends on
the xfail marker the test adds to its own node, which only a pytest run applies.
"""

import pytest

pytestmark = pytest.mark.unit

pytest_plugins = ["pytester"]

CONFTEST = """
import pytest
import requests
from types import SimpleNamespace

from babel_validation.core.testrow import TestResult, TestStatus

BEHAVIOUR = {behaviour!r}
STATE = {state!r}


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
        return [FakeAssertion()]


@pytest.fixture
def target_info():
    return {{"NodeNormURL": "https://nodenorm.invalid/", "NameResURL": "https://nameres.invalid/"}}


@pytest.fixture
def github_issue_id():
    return "test-org/test-repo#1"


@pytest.fixture
def github_issue():
    return SimpleNamespace(state=STATE, html_url="https://github.com/test-org/test-repo/issues/1")


@pytest.fixture
def github_issues_test_cases():
    return FakeTestCases()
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
    ],
)
def test_issue_outcome(pytester, state, behaviour, outcome, output):
    pytester.makeconftest(CONFTEST.format(behaviour=behaviour, state=state))
    pytester.makepyfile(test_inner="from tests.github_issues.test_github_issues import test_github_issue\n")
    result = pytester.runpytest_inprocess("-p", "no:cacheprovider")
    result.assert_outcomes(**outcome)
    # failed=1 alone would also pass if test_github_issue broke for some unrelated reason,
    # such as reading an attribute the fake issue lacks; check it failed for this one.
    if output:
        result.stdout.fnmatch_lines([output])
