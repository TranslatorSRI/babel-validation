import json
from pathlib import Path

import pytest
from filelock import FileLock
from github import GithubException, Issue

from babel_validation.sources.github.github_issues_test_cases import (
    GitHubIssuesTestCases,
    github_token,
    issue_id,
    read_repositories,
)
from tests._pytest_helpers import (
    GITHUB_ISSUES_CACHE_FILE as _CACHE_FILE,
)
from tests._pytest_helpers import (
    GITHUB_ISSUES_LOCK_FILE as _LOCK_FILE,
)
from tests._pytest_helpers import (
    deselected_by_markexpr,
)

_github_token = None
_github_auth_error: str | None = None

_AUTH_ERROR_ID = "github-auth-error"
_AUTH_HELP = (
    "GitHub token is expired or invalid. Generate a new one at "
    "https://github.com/settings/tokens and set it as the GITHUB_TOKEN "
    "environment variable (or in a .env file), then delete the cache file "
    f"at {_CACHE_FILE} if it exists."
)

_repos = read_repositories(Path(__file__).parent.parent / "targets.ini")

# Collected in place of the issue tests when the search finds none, so that an empty search
# fails the run rather than passing it with nothing tested. The message names the repositories
# searched rather than claiming they hold assertions: targets.ini may point at a fork or a new
# repository that has none yet.
_NOTHING_FOUND_ID = "github-search-found-nothing"
_NOTHING_FOUND_HELP = (
    f"Searching {', '.join(_repos)} (the Repositories in tests/targets.ini) found no issue "
    "carrying a BabelTest assertion. GitHub answers some searches it does not accept with no "
    "results and no error (see SEARCH_KINDS in "
    "src/babel_validation/sources/github/github_issues_test_cases.py), so an empty search fails "
    "rather than passing a run that tested nothing. If these repositories really hold no "
    "assertions yet, leave tests/github_issues out of the run."
)
_github_issues_test_cases = None

# Module-level cache to avoid re-fetching issues already retrieved during collection.
_fetched_issues_cache: dict[str, Issue.Issue] = {}


def _get_github_issues_test_cases() -> GitHubIssuesTestCases:
    """Lazily construct GitHubIssuesTestCases, skipping tests if no token is available."""
    global _github_issues_test_cases, _github_token
    if _github_issues_test_cases is not None:
        return _github_issues_test_cases
    if _github_token is None:
        _github_token = github_token() or ""
    if not _github_token:
        pytest.skip(
            "GITHUB_TOKEN environment variable not set; skipping GitHub issues tests.",
            allow_module_level=True,
        )
    _github_issues_test_cases = GitHubIssuesTestCases(_github_token, _repos)
    return _github_issues_test_cases


def _record_auth_error(e: GithubException) -> None:
    global _github_auth_error
    _github_auth_error = f"{_AUTH_HELP}\n\nOriginal error: {e}"


_cached_ids: list[str] | None = None


def _get_all_test_issue_ids() -> list[str]:
    """Return IDs of all issues that contain tests, using a file-based cache."""
    global _cached_ids
    if _cached_ids is not None:
        return _cached_ids
    with FileLock(_LOCK_FILE):
        if _CACHE_FILE.exists():
            try:
                _cached_ids = json.loads(_CACHE_FILE.read_text())
                return _cached_ids
            except (json.JSONDecodeError, OSError):
                _CACHE_FILE.unlink(missing_ok=True)
        try:
            issues = list(_get_github_issues_test_cases().get_issues_with_tests())
        except GithubException as e:
            if e.status == 401:
                _record_auth_error(e)
                _cached_ids = [_AUTH_ERROR_ID]
                return _cached_ids
            raise
        ids = [issue_id(i) for i in issues]
        for issue, id_ in zip(issues, ids):
            _fetched_issues_cache[id_] = issue
        _CACHE_FILE.write_text(json.dumps(ids))
        _cached_ids = ids
        return ids


def pytest_generate_tests(metafunc):
    if "github_issue_id" not in metafunc.fixturenames:
        return
    if deselected_by_markexpr(metafunc):
        # Parametrizing fetches issues from GitHub at collection time. Skip the
        # network round trip when a -m filter (e.g. `pytest -m unit`) would
        # deselect this test anyway.
        metafunc.parametrize("github_issue_id", [], ids=[])
        return
    issue_id_filter = metafunc.config.getoption("issue", default=[])
    if issue_id_filter:
        # No _NOTHING_FOUND_ID fallback is needed here: get_issues_by_ids() raises ValueError for
        # any ID it cannot resolve (TestGetIssuesByIdsNotFound), which fails collection, so a
        # non-empty --issue list never comes back empty.
        try:
            issues = _get_github_issues_test_cases().get_issues_by_ids(issue_id_filter)
        except GithubException as e:
            if e.status == 401:
                _record_auth_error(e)
                metafunc.parametrize("github_issue_id", [_AUTH_ERROR_ID], ids=[_AUTH_ERROR_ID])
                return
            raise
        ids = [issue_id(i) for i in issues]
        for issue, id_ in zip(issues, ids):
            _fetched_issues_cache[id_] = issue
    else:
        # The cache keeps the empty list, so every xdist worker collects this same sentinel.
        ids = _get_all_test_issue_ids() or [_NOTHING_FOUND_ID]
    metafunc.parametrize("github_issue_id", ids, ids=ids)


@pytest.fixture
def github_issue(github_issue_id):
    """Hydrate a GitHub Issue object from its string ID."""
    if github_issue_id == _AUTH_ERROR_ID:
        pytest.fail(_github_auth_error or _AUTH_HELP)
    if github_issue_id == _NOTHING_FOUND_ID:
        pytest.fail(_NOTHING_FOUND_HELP)
    if github_issue_id in _fetched_issues_cache:
        return _fetched_issues_cache[github_issue_id]
    try:
        issue = _get_github_issues_test_cases().get_issues_by_ids([github_issue_id])[0]
    except GithubException as e:
        if e.status == 401:
            pytest.fail(f"{_AUTH_HELP}\n\nOriginal error: {e}")
        raise
    # Cache it: on a cache-file hit (every xdist worker after the first) nothing
    # else populates this, so without it each issue is refetched per test and
    # again for every --target.
    _fetched_issues_cache[github_issue_id] = issue
    return issue


@pytest.fixture(scope="session")
def github_issues_test_cases():
    return _get_github_issues_test_cases()


@pytest.fixture
def all_test_issue_ids():
    """The "org/repo#N" ID of every issue carrying a BabelTest assertion, as collected for this run."""
    ids = _get_all_test_issue_ids()
    if ids == [_AUTH_ERROR_ID]:
        pytest.fail(_github_auth_error or _AUTH_HELP)
    return ids
