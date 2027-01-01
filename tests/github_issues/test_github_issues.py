import json

import pytest

from babel_validation.assertions import ASSERTION_HANDLERS
from babel_validation.core.expectations import EXPECTATIONS_FILE
from babel_validation.core.testrow import TestResult, TestStatus
from babel_validation.runner import run_assertions
from babel_validation.services.nameres import CachedNameRes
from babel_validation.services.nodenorm import CachedNodeNorm
from babel_validation.tools.issue_assertions import recorded_assertions


class OpenIssueMarkerAbsorbsNothing(AssertionError):
    """
    Never raised: the ``raises=`` for the strict xfail on an issue expected to fail (an open
    one, or a closed one that tests/expectations.yaml expects to fail).

    That marker has one job, turning such an issue whose assertions all pass into a strict
    XPASS failure, which says an open issue looks closeable. An issue whose assertions fail
    is reported by the imperative ``pytest.xfail()`` at the end of the test, which pytest
    handles before it looks at the marker's ``raises=``. Without ``raises=``, a strict xfail
    also absorbs any exception, so a NodeNorm outage, an HTTP 500 or a bug in an assertion
    handler reported XFAIL, and every open issue went green. (Parsing the issue was never
    absorbed: it runs before the marker is added.) Naming an exception that nothing raises
    lets every such exception fail the test.
    """


def test_github_issue(
    request,
    target_info,
    github_issue_id,
    github_issue,
    github_issues_test_cases,
    subtests,
    expectations,
    record_property,
):
    nodenorm = CachedNodeNorm.from_url(target_info["NodeNormURL"])
    nameres = CachedNameRes.from_url(target_info["NameResURL"])
    # NameRes assertions pass if the expected CURIE is in the top N results; N
    # comes from targets.ini (NameResXFailIfInTop) rather than being hardcoded.
    pass_if_found_in_top = int(target_info.get("NameResXFailIfInTop", 5))

    is_open = github_issue.state == "open"
    # For the raw JSONL (--report-jsonl): whether a failure is an open or a closed issue
    # decides what to do about it, and is otherwise only in the message. Recorded before the
    # body is parsed, so that an issue whose assertions are rejected has it too.
    record_property("issue_state", "open" if is_open else "closed")
    # For the dashboard, so that a reader can tell what an issue is about without opening it.
    record_property("issue_title", github_issue.title)

    # An open issue is expected to fail and a closed one to pass, unless tests/expectations.yaml
    # says otherwise: an open issue whose assertions pass but which is being kept open until the
    # rest of it is checked, or a closed one whose fix is not in the release being served yet.
    # The library's IssueReport.closeable and .reopened still go by the issue's state alone.
    # The entry is checked before the body is parsed, so that an issue with no tests left cannot
    # hide one that is redundant or stale.
    expected_to_pass = not is_open
    described = github_issue.state
    entry = expectations.for_issue(github_issue_id)
    if entry is not None:
        expect = "pass" if entry.expect_pass else "fail"
        record_property("issue_expectation", expect)
        if entry.expect_pass == expected_to_pass:
            pytest.fail(
                f"{EXPECTATIONS_FILE} expects issue {github_issue_id} to {expect}, but it is already expected "
                f"to {expect} because it is {github_issue.state}: delete the entry.",
                pytrace=False,
            )
        expected_to_pass = entry.expect_pass
        described = f"{github_issue.state}, expected to {expect} by {EXPECTATIONS_FILE}"

    tests = github_issues_test_cases.get_test_issues_from_issue(github_issue)
    if not tests:
        # The search matched a keyword, but the body carries no assertion. An entry for it
        # applies to nothing now, and would apply again unreviewed if assertions came back.
        if entry is not None:
            pytest.fail(
                f"{EXPECTATIONS_FILE} has an entry for issue {github_issue_id}, which carries no BabelTest "
                f"assertions: delete the entry.",
                pytrace=False,
            )
        pytest.skip(f"No tests found in issue {github_issue_id}")
        return

    # Unknown assertion types must fail hard, not XFAIL, and before anything is run.
    unknown = [repr(t.assertion) for t in tests if not t.is_known]
    if unknown:
        pytest.fail(
            f"Issue {github_issue_id} uses unknown assertion type(s): "
            f"{', '.join(unknown)} with param sets {json.dumps([t.param_sets for t in tests])}. "
            f"Valid types (case-insensitive): {sorted(ASSERTION_HANDLERS.keys())}"
        )

    # An issue expected to fail gets an xfail marker, strict so that an XPASS is reported
    # loudly. raises= keeps it from absorbing an outage: see OpenIssueMarkerAbsorbsNothing.
    if not expected_to_pass:
        if entry is None:
            reason = f"Issue {github_issue.html_url} is expected to fail because the issue is open."
        else:
            reason = (
                f"Issue {github_issue.html_url} is closed but expected to fail by {EXPECTATIONS_FILE} (checked on "
                f"Babel {entry.checked_on}): {entry.reason}. If it now passes, delete the entry."
            )
        request.node.add_marker(pytest.mark.xfail(reason=reason, raises=OpenIssueMarkerAbsorbsNothing, strict=True))

    # The library decides what passed and what the issue's state implies (closeable,
    # reopened); this test only maps that report onto pytest outcomes.
    report = run_assertions(
        github_issue_id,
        github_issue.html_url,
        github_issue.state,
        tests,
        nodenorm=nodenorm,
        nameres=nameres,
        pass_if_found_in_top=pass_if_found_in_top,
    )

    # Also for the raw JSONL: a failure with failing assertions is a finding about the issue,
    # and one without (an outage, an issue that checked nothing) is not.
    record_property("issue_failing_assertions", len(report.failed_results))

    # run_assertions keeps an exception (an outage, a bug in a handler) rather than raising it,
    # so the results before it survive. The results of an issue expected to fail go no further
    # than the xfail summary, so raise it now; the marker's raises= lets it through as a failure.
    if report.error is not None and not expected_to_pass:
        raise report.error

    # What was tested, for the dashboard. pytest copies a test's properties into the record of every
    # subtest that ends after they are set, so where there are subtests this waits for the last one.
    if report.tested_nothing or not expected_to_pass:
        record_property("issue_assertions", recorded_assertions(tests))

    # An issue whose assertions produced no results tested nothing, whatever was expected of it,
    # so it fails rather than passing or reading as the expected XFAIL. pytest.fail raises
    # Failed, which is not OpenIssueMarkerAbsorbsNothing, so the marker lets it through.
    if report.tested_nothing:
        pytest.fail(
            f"Issue {github_issue_id} ({github_issue.state}) produced no passing or failing results — check assertion configuration"
        )

    # For an issue expected to fail: xfail so the result stays in the xfail family. Don't assert
    # inside subtests for it: subtest failures don't respect the xfail marker on the parent
    # test, so they would be reported as real failures.
    # - Some assertions failed → xfail with a count summary (expected outcome).
    # - All assertions passed  → the xfail marker added above makes this XPASS,
    #   which (strict=True) reports as a failure: an open issue looks closeable, and a closed
    #   one no longer needs its entry.
    if not expected_to_pass:
        if report.has_failures:
            failed_messages = [f"{github_issue_id} ({described}): {r.message}" for r in report.failed_results]
            pct = len(failed_messages) / len(report.results)
            details = "\n".join(failed_messages[:5])
            if len(failed_messages) > 5:
                details += f"\n... and {len(failed_messages) - 5} more"
            pytest.xfail(
                f"{github_issue.state.capitalize()} issue {github_issue_id} has {len(failed_messages):,} failing "
                f"assertions out of {len(report.results):,} ({pct:.0%}):\n{details}"
            )
        return

    for record in report.results:
        with subtests.test(msg=github_issue_id):
            match record.result:
                case TestResult(status=TestStatus.Passed, message=message):
                    assert True, f"{github_issue_id} ({described}): {message}"

                case TestResult(status=TestStatus.Failed, message=message):
                    assert False, f"{github_issue_id} ({described}): {message}"

                case TestResult(status=TestStatus.Skipped, message=message):
                    pytest.skip(f"{github_issue_id} ({described}): {message}")

                case _:
                    assert False, f"Unknown result from {github_issue_id}: {record.result}"

    record_property("issue_assertions", recorded_assertions(tests))

    # Only now, so that the results recorded before it are reported as subtests too.
    if report.error is not None:
        raise report.error


def test_issue_expectations_name_collected_issues(request, expectations, selected_github_issues):
    """
    Every GitHub issue entry in tests/expectations.yaml has to name an issue this run tested.

    An entry is only looked at when its issue's test runs, so one for an issue that no longer
    carries assertions (or whose number was mistyped) would otherwise sit there unnoticed, and
    start applying if that issue ever gained assertions.
    """
    if selected_github_issues:
        pytest.skip("--issue limits the run to some issues, so the others' entries cannot be checked")
    # Requested only now: the fixture searches every repository, which a run limited by
    # --issue does not otherwise do, and fails on a token the search refuses.
    all_test_issue_ids = request.getfixturevalue("all_test_issue_ids")
    collected = {issue_id.lower() for issue_id in all_test_issue_ids}
    unmatched = [entry.issue for entry in expectations.issues() if entry.issue.lower() not in collected]
    assert not unmatched, (
        f"{EXPECTATIONS_FILE} has entries for issues that carry no BabelTest assertions (or do not exist): "
        f"{unmatched}. Delete them, or correct the issue numbers."
    )
