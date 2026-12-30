"""Run the BabelTest assertions in GitHub issues and report the results, without pytest.

This is the layer that the pytest suite (tests/github_issues/test_github_issues.py) and any
other tool share, such as a UI that runs every issue's tests against a chosen NodeNorm/NameRes
pair. It owns the expectation rules:

- An **open** issue is expected to fail. If its tests now all pass, it is **closeable**.
- A **closed** issue is expected to pass. If its tests now fail, it should be **reopened**.
- An issue whose assertions produce no results **tested nothing**, whatever its state. That is
  neither a pass nor a failure, so neither rule above fires: check it separately. The pytest
  suite fails such an issue.
- An issue that could not be parsed or run (a malformed body, a service outage) has an
  **error**, and the results gathered before it. One such issue does not stop the others.
- **needs_attention** covers everything the first two rules cannot see: an error, an unknown
  assertion name, or nothing tested. It can be true alongside either of them.

Typical use::

    from babel_validation import CachedNameRes, CachedNodeNorm, GitHubIssuesTestCases, run_issue_tests

    cases = GitHubIssuesTestCases(token, ["NCATSTranslator/Babel"])
    reports = run_issue_tests(
        cases,
        nodenorm=CachedNodeNorm.from_url("https://nodenorm.transltr.io/"),
        nameres=CachedNameRes.from_url("https://name-lookup.transltr.io/"),
    )
    for r in reports:
        if r.closeable:
            print(f"{r.issue_id} now passes; consider closing it ({r.url})")
        elif r.reopened:
            print(f"{r.issue_id} fails again; consider reopening it ({r.url})")
        if r.needs_attention:
            print(
                f"{r.issue_id} needs a look ({r.url}): error={r.error!r}, "
                f"unknown assertions={r.unknown_assertions!r}, tested nothing={r.tested_nothing}"
            )

Messages in a report come from issue bodies and service responses, both untrusted: format
them with ``!r`` before they reach a terminal or a web page (see AGENTS.md, "Untrusted Input").
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from babel_validation.core.testrow import TestResult, TestStatus
from babel_validation.services.nameres import NameResService
from babel_validation.services.nodenorm import NodeNormService
from babel_validation.sources.github.github_issues_test_cases import (
    Assertion,
    GitHubIssuesTestCases,
    issue_id,
)


@dataclass(frozen=True)
class ResultRecord:
    """One TestResult, with the name of the assertion that produced it."""

    assertion: str
    result: TestResult

    @property
    def status(self) -> TestStatus:
        return self.result.status

    @property
    def message(self) -> str:
        return self.result.message


@dataclass
class IssueReport:
    """The outcome of running every assertion found in one issue."""

    issue_id: str
    url: str
    state: str  # "open" or "closed"
    results: list[ResultRecord] = field(default_factory=list)
    # Assertion names that match no handler: a mistake in the issue, never a pass.
    unknown_assertions: list[str] = field(default_factory=list)
    # Why the issue could not be parsed or run to the end, if it could not: a ValueError for a
    # malformed body, or whatever a service or handler raised. Results gathered before it are
    # kept. Its message may quote the issue body, so format it with !r.
    error: Exception | None = None

    @property
    def is_open(self) -> bool:
        return self.state == "open"

    @property
    def failed_results(self) -> list[ResultRecord]:
        return [r for r in self.results if r.status == TestStatus.Failed]

    @property
    def has_failures(self) -> bool:
        return any(r.status == TestStatus.Failed for r in self.results)

    @property
    def all_passed(self) -> bool:
        """True if something passed and nothing failed. Skipped results count as neither, so
        an issue whose results were all skipped has not passed."""
        return any(r.status == TestStatus.Passed for r in self.results) and not self.has_failures

    @property
    def tested_nothing(self) -> bool:
        """True if no assertion passed or failed, so the report says nothing about the issue.

        Neither ``closeable`` nor ``reopened`` can be true then, so a caller that checks only
        those would pass over it in silence. Usually a handler that yields nothing for these
        params, an issue whose only assertions are unknown names, or one whose every result
        was skipped. False when there is an ``error``, which is the better explanation.
        """
        return self.error is None and not any(r.status in (TestStatus.Passed, TestStatus.Failed) for r in self.results)

    @property
    def needs_attention(self) -> bool:
        """True if the issue or its run has a problem that no verdict covers: an ``error``, an
        unknown assertion name, or nothing tested.

        ``closeable`` and ``reopened`` see none of these: a closed issue with a misspelled
        assertion name next to one that passes is neither, although the pytest suite fails it.
        Check this as well as them, not instead of them.
        """
        return self.error is not None or bool(self.unknown_assertions) or self.tested_nothing

    @property
    def closeable(self) -> bool:
        """An open issue whose tests all pass, with no unknown assertion names or error."""
        return self.is_open and self.all_passed and not self.unknown_assertions and self.error is None

    @property
    def reopened(self) -> bool:
        """A closed issue with a failing test."""
        return not self.is_open and self.has_failures


def run_assertions(
    issue_id: str,
    url: str,
    state: str,
    assertions: Iterable[Assertion],
    *,
    nodenorm: NodeNormService,
    nameres: NameResService,
    pass_if_found_in_top: int = 5,
) -> IssueReport:
    """Run every assertion from one issue and collect the results into an IssueReport.

    An unknown assertion name is recorded in ``unknown_assertions`` rather than raised, so the
    caller decides how loudly to report it: the pytest suite fails the issue's test.

    An exception from a service (an outage, an HTTP error) or a handler stops the run and is
    kept in ``error``, alongside the results gathered before it, rather than raised: the
    results already in hand say something, and a caller running many issues should not lose
    the rest to one. It never becomes a result, so it cannot read as the issue's own failure,
    and ``closeable`` is false while there is one. The pytest suite re-raises it, after
    recording the results.
    """
    assertions = list(assertions)
    report = IssueReport(issue_id=issue_id, url=url, state=state)
    # Before running anything, so that an error cannot hide a later unknown name.
    report.unknown_assertions = [a.assertion for a in assertions if not a.is_known]
    try:
        for assertion in assertions:
            if not assertion.is_known:
                continue
            for result in assertion.run(nodenorm, nameres, pass_if_found_in_top):
                report.results.append(ResultRecord(assertion=assertion.assertion, result=result))
    except Exception as e:
        report.error = e
    return report


def run_issue_tests(
    test_cases: GitHubIssuesTestCases,
    repos=None,
    *,
    nodenorm: NodeNormService,
    nameres: NameResService,
    pass_if_found_in_top: int = 5,
    issue_ids: list[str] | None = None,
) -> list[IssueReport]:
    """Fetch the issues that carry BabelTests, run them, and return one IssueReport per issue.

    :param test_cases: a configured GitHubIssuesTestCases, which holds the GitHub token and the
        repositories to search.
    :param repos: a subset of those repositories to search; all of them by default. Any other
        repository raises ValueError before anything is searched.
    :param issue_ids: specific issues ("org/repo#N"), which skips the search and with it the
        search index's lag. They must be in a repository test_cases was configured with. An
        empty list runs nothing: it is a selection of no issues, not the absence of one.

    An issue whose body cannot be parsed, or whose run raises, gets a report with ``error`` set,
    and the other issues are still run: anyone who can file an issue in a configured repository
    could otherwise stop every report with one malformed body. Failing to find or fetch the
    issues at all (a bad issue ID, a GitHub outage) still raises, because a partial list of
    reports would look complete.
    """
    if issue_ids is not None:
        issues = test_cases.get_issues_by_ids(issue_ids)
    else:
        issues = test_cases.get_issues_with_tests(repos)

    reports = []
    for issue in issues:
        try:
            assertions = test_cases.get_test_issues_from_issue(issue)
        except Exception as e:
            reports.append(IssueReport(issue_id(issue), issue.html_url, issue.state, error=e))
            continue
        reports.append(
            run_assertions(
                issue_id(issue),
                issue.html_url,
                issue.state,
                assertions,
                nodenorm=nodenorm,
                nameres=nameres,
                pass_if_found_in_top=pass_if_found_in_top,
            )
        )
    return reports
