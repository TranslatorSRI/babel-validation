"""
Live checks of tools/assertion_authors.py against one issue whose history will not change.

The unit tests cannot catch GitHub changing what it returns: a search that comes back empty
with no error for some tokens went unnoticed until a real run wrote an empty report. So this
runs the tool's own search and history fetch, with the token the harness uses, and checks the
answer for one old, closed issue.

NCATSTranslator/Babel#407 was opened by MarkDWilliams in June 2024, and its one assertion was
added by gaurav on 2025-09-14. Later edits, a reopening or the assertion starting to fail cannot
change who opened it or who first added an assertion and when, so only those are checked, not
its state or its current body.
"""

import pytest

from babel_validation.sources.github.github_issues_test_cases import body_has_tests, github_token
from babel_validation.tools import assertion_authors

REPOSITORY = "NCATSTranslator/Babel"
ISSUE_URL = "https://github.com/NCATSTranslator/Babel/issues/407"


@pytest.fixture(scope="module")
def github():
    token = github_token()
    if not token:
        pytest.skip("GITHUB_TOKEN not set; skipping the live assertion_authors test.")
    return assertion_authors.GitHub(token)


@pytest.fixture(scope="module")
def candidates(github):
    return {node["url"]: node for _, node in assertion_authors.find_candidates(github, [REPOSITORY])}


def test_search_finds_the_issue(github, candidates):
    assert ISSUE_URL in candidates, f"searching {REPOSITORY} found {len(candidates)} items, not {ISSUE_URL}"
    assert github.warnings == []


def test_history_credits_the_reporter_and_the_assertion_writer(github, candidates):
    if ISSUE_URL not in candidates:
        pytest.fail(f"{ISSUE_URL} was not found by the search; see test_search_finds_the_issue")
    node = candidates[ISSUE_URL]
    edits, complete = assertion_authors.all_edits(github, node)
    item = assertion_authors.describe(node, edits, REPOSITORY, history_complete=complete)

    assert item["opened_by"] == "MarkDWilliams"
    assert item["assertion_written_by"] == "gaurav"
    assert item["assertion_written_at"] == "2025-09-14T22:53:48Z"
    assert item["assertion_in_first_version"] is False
    assert item["assertion_history"][0]["assertions"] == ["{{BabelTest|CHEBI:2386|ResolvesWith|CHEBI:46195}}"]
    before_carries_one = body_has_tests(item["body_before_assertion"])
    assert item["body_before_assertion"] and before_carries_one is False
