"""Finding issues that carry tests, identifying them, and resolving an ID to one."""

from unittest.mock import MagicMock, patch

import pytest
from github import UnknownObjectException

from babel_validation.sources.github.github_issues_test_cases import (
    github_token,
    issue_id,
    read_repositories,
    search_query,
)
from tests.github_issues.unit._helpers import _mock_issue

pytestmark = pytest.mark.unit


class TestIssueHasTests:
    """Documents issue_has_tests() behaviour for various body contents."""

    def test_none_body_returns_false(self, github_issues_test_cases):
        assert github_issues_test_cases.issue_has_tests(_mock_issue(None)) is False

    def test_whitespace_body_returns_false(self, github_issues_test_cases):
        assert github_issues_test_cases.issue_has_tests(_mock_issue("   ")) is False

    def test_wiki_syntax_detected(self, github_issues_test_cases):
        assert github_issues_test_cases.issue_has_tests(_mock_issue("{{BabelTest|Resolves|CHEBI:12345}}")) is True

    def test_yaml_syntax_detected(self, github_issues_test_cases):
        assert (
            github_issues_test_cases.issue_has_tests(
                _mock_issue("```yaml\nbabel_tests:\n  Resolves:\n  - CHEBI:12345\n```")
            )
            is True
        )

    def test_plain_text_not_detected(self, github_issues_test_cases):
        assert github_issues_test_cases.issue_has_tests(_mock_issue("Just some text without babel tests.")) is False


class TestGetIssuesWithTests:
    """Documents the search-API path of get_issues_with_tests()."""

    _REPOS = ["test-org/test-repo"]

    def test_no_results_yields_nothing(self, github_issues_test_cases):
        with patch.object(github_issues_test_cases.github, "search_issues", return_value=[]):
            results = list(github_issues_test_cases.get_issues_with_tests(self._REPOS))
        assert results == []

    def test_matching_issue_is_yielded(self, github_issues_test_cases):
        mock = _mock_issue("{{BabelTest|Resolves|CHEBI:12345}}", number=1)
        # Two keyword searches per repo; first returns our issue, second returns nothing.
        with patch.object(github_issues_test_cases.github, "search_issues", side_effect=[[mock], []]):
            results = list(github_issues_test_cases.get_issues_with_tests(self._REPOS))
        assert results == [mock]

    def test_duplicate_across_keywords_deduplicated(self, github_issues_test_cases):
        # Issue contains both syntaxes → appears in both keyword searches → yielded once.
        body = "{{BabelTest|Resolves|CHEBI:12345}}\n```yaml\nbabel_tests:\n  Resolves:\n  - CHEBI:12345\n```"
        mock = _mock_issue(body, number=42)
        with patch.object(github_issues_test_cases.github, "search_issues", side_effect=[[mock], [mock]]):
            results = list(github_issues_test_cases.get_issues_with_tests(self._REPOS))
        assert results == [mock]

    @pytest.mark.parametrize(
        "repos",
        [
            ["attacker/repo"],
            ["test-org/test-repo", "attacker/repo"],
            # A space would add search qualifiers of the caller's choosing.
            ["test-org/test-repo is:closed repo:attacker/repo"],
            "test-org/test-repo",
        ],
    )
    def test_unconfigured_repository_is_refused_before_searching(self, github_issues_test_cases, repos):
        with patch.object(github_issues_test_cases.github, "search_issues") as search:
            with pytest.raises((ValueError, TypeError)):
                list(github_issues_test_cases.get_issues_with_tests(repos))
        search.assert_not_called()

    def test_configured_repository_is_searched_under_its_configured_spelling(self, github_issues_test_cases):
        with patch.object(github_issues_test_cases.github, "search_issues", return_value=[]) as search:
            list(github_issues_test_cases.get_issues_with_tests(["Test-Org/Test-Repo"]))
        assert all(call.args[0].endswith(" repo:test-org/test-repo") for call in search.call_args_list)
        assert all(" is:issue " in call.args[0] for call in search.call_args_list)
        assert search.call_count == 2

    def test_search_false_positive_filtered(self, github_issues_test_cases):
        # GitHub returns an issue that mentions the keyword in prose (no real BabelTest block).
        mock = _mock_issue("This issue discusses babel_tests: in passing.", number=99)
        with patch.object(github_issues_test_cases.github, "search_issues", side_effect=[[mock], []]):
            results = list(github_issues_test_cases.get_issues_with_tests(self._REPOS))
        assert results == []


class TestSearchQuery:
    """Some tokens get no results, and no error, from a search that names neither kind."""

    @pytest.mark.parametrize("kind", ["is:issue", "is:pull-request"])
    def test_names_the_kind(self, kind):
        assert search_query("babel_tests:", kind, "org/repo") == f'"babel_tests:" {kind} in:body repo:org/repo'

    @pytest.mark.parametrize("kind", ["", "is:pr", "is:open"])
    def test_refuses_any_other_kind(self, kind):
        with pytest.raises(ValueError):
            search_query("babel_tests:", kind, "org/repo")


def test_read_repositories_keeps_the_configured_spelling(tmp_path):
    ini = tmp_path / "targets.ini"
    ini.write_text("[DEFAULT]\nRepositories =\n    NCATSTranslator/Babel\n\n    TranslatorSRI/babel-validation\n")
    assert read_repositories(ini) == ["NCATSTranslator/Babel", "TranslatorSRI/babel-validation"]


class TestGithubToken:
    """The harness and assertion_authors share this lookup, so they cannot use different tokens.
    Each test sets GITHUB_TOKEN, which .env cannot override, so the developer's .env does not
    leak in."""

    def test_reads_github_token(self, monkeypatch):
        monkeypatch.setenv("GITHUB_TOKEN", "a-token")
        assert github_token() == "a-token"

    def test_empty_means_no_token(self, monkeypatch):
        monkeypatch.setenv("GITHUB_TOKEN", "")
        assert github_token() is None


class TestEmptySearch:
    """A search that finds nothing must fail the run: GitHub answers some searches it does not
    accept with no results and no error, and a run that collected no issue tests looks green."""

    def _parametrize(self, monkeypatch, ids):
        from tests.github_issues import conftest as issues_conftest

        monkeypatch.setattr(issues_conftest, "_get_all_test_issue_ids", lambda: ids)
        monkeypatch.setattr(issues_conftest, "deselected_by_markexpr", lambda metafunc: False)
        metafunc = MagicMock(fixturenames=["github_issue_id"])
        metafunc.config.getoption.return_value = []
        issues_conftest.pytest_generate_tests(metafunc)
        return issues_conftest, metafunc.parametrize.call_args

    def test_an_empty_search_collects_one_sentinel(self, monkeypatch):
        issues_conftest, call = self._parametrize(monkeypatch, [])
        sentinel = issues_conftest._NOTHING_FOUND_ID
        assert call.args == ("github_issue_id", [sentinel]) and call.kwargs == {"ids": [sentinel]}

    def test_the_sentinel_fails_rather_than_skips(self, monkeypatch):
        issues_conftest, _ = self._parametrize(monkeypatch, [])
        with pytest.raises(pytest.fail.Exception, match="found no issue"):
            issues_conftest.github_issue.__wrapped__(issues_conftest._NOTHING_FOUND_ID)

    def test_the_failure_names_the_repositories_searched(self):
        # Rather than claiming they hold assertions, which a fork or a new repository may not.
        from tests.github_issues import conftest as issues_conftest

        assert issues_conftest._repos
        for repo in issues_conftest._repos:
            assert repo in issues_conftest._NOTHING_FOUND_HELP

    def test_issues_found_are_collected_as_they_are(self, monkeypatch):
        _, call = self._parametrize(monkeypatch, ["NCATSTranslator/Babel#1"])
        assert call.args == ("github_issue_id", ["NCATSTranslator/Babel#1"])


class TestIssueId:
    """issue_id() reads html_url, because issue.repository costs two extra REST
    calls for an issue that came out of the search API."""

    def test_id_built_from_html_url(self):
        issue = MagicMock()
        issue.number = 42
        issue.html_url = "https://github.com/test-org/test-repo/issues/42"
        assert issue_id(issue) == "test-org/test-repo#42"

    def test_repository_attribute_is_never_touched(self):
        # Accessing .repository on a search result triggers the extra fetches we
        # are avoiding, so the helper must not read it even when it is available.
        issue = MagicMock()
        issue.number = 7
        issue.html_url = "https://github.com/other-org/other-repo/issues/7"
        type(issue).repository = property(lambda self: pytest.fail("issue_id() must not read .repository"))
        assert issue_id(issue) == "other-org/other-repo#7"


class TestGetIssuesByIdsNotFound:
    """A missing issue reaches the friendly ValueError in every supported ID
    format, rather than escaping as a raw PyGitHub 404 out of collection."""

    def _missing(self, github_issues_test_cases):
        repo = MagicMock()
        repo.get_issue.side_effect = UnknownObjectException(404, {"message": "Not Found"}, {})
        return patch.object(github_issues_test_cases.github, "get_repo", return_value=repo)

    @pytest.mark.parametrize(
        "issue_ref",
        [
            "test-org/test-repo#99999",  # org/repo#N
            "test-repo#99999",  # repo#N
            "99999",  # N
        ],
    )
    def test_missing_issue_raises_value_error(self, github_issues_test_cases, issue_ref):
        with self._missing(github_issues_test_cases):
            with pytest.raises(ValueError, match="Could not resolve issue ID"):
                github_issues_test_cases.get_issues_by_ids([issue_ref])

    def test_found_issue_is_returned(self, github_issues_test_cases):
        repo, issue = MagicMock(), MagicMock()
        repo.get_issue.return_value = issue
        with patch.object(github_issues_test_cases.github, "get_repo", return_value=repo):
            assert github_issues_test_cases.get_issues_by_ids(["test-org/test-repo#1"]) == [issue]

    def test_unparseable_id_raises_value_error(self, github_issues_test_cases):
        with pytest.raises(ValueError, match="Could not resolve issue ID"):
            github_issues_test_cases.get_issues_by_ids(["not-an-issue-reference"])


class TestConfiguredRepositoriesOnly:
    """Assertions are executed from whatever issue body comes back, so an ID must never be able
    to point the run at a repository nobody configured.

    Here rather than with the other untrusted-input guards because it and
    TestGetIssuesByIdsNotFound cover the same method, and keeping both beside get_issues_by_ids
    is worth more than the thematic grouping.
    """

    @pytest.mark.parametrize(
        "issue_ref",
        [
            "attacker/evil#1",  # simply not configured
            "test-org/test-repo/../../evil#1",  # the repo group admits slashes: URL path injection
            "test-org/test-repo?x=y#1",
        ],
    )
    def test_unconfigured_repo_is_never_fetched(self, github_issues_test_cases, issue_ref):
        with patch.object(github_issues_test_cases.github, "get_repo") as get_repo:
            with pytest.raises(ValueError, match="Could not resolve issue ID"):
                github_issues_test_cases.get_issues_by_ids([issue_ref])
            # The load-bearing half: without this the test would pass even if the check
            # landed after the fetch.
            get_repo.assert_not_called()
