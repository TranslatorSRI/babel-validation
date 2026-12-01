"""Unit tests for the tool that records who wrote each BabelTest assertion. No network: every
issue and edit history here is a literal, shaped as GitHub's GraphQL API returns them."""

import json
import subprocess

import pytest

from babel_validation.tools import assertion_authors
from babel_validation.tools.assertion_authors import describe, read_repositories, summarise, versions_of

pytestmark = pytest.mark.unit

REPORT = "CHEBI:1 and CHEBI:2 are the same drug, but they do not merge."
ASSERTION = "{{BabelTest|ResolvesWith|CHEBI:1|CHEBI:2}}"
CREATED = "2026-01-01T00:00:00Z"


def _node(number=1, author="reporter", body=REPORT, typename="Issue"):
    return {
        "__typename": typename,
        "id": f"node{number}",
        "number": number,
        "url": f"https://github.com/NCATSTranslator/Babel/issues/{number}",
        "title": "Two identifiers for one drug",
        "state": "OPEN",
        "createdAt": CREATED,
        "author": {"login": author} if author else None,
        "body": body,
    }


def _edit(at, editor, body, deleted=False):
    return {
        "editedAt": at,
        "deletedAt": "2026-06-01T00:00:00Z" if deleted else None,
        "editor": {"login": editor} if editor else None,
        "diff": None if deleted else body,
    }


def test_an_unedited_body_is_one_version_by_its_author():
    node = _node(body=f"{REPORT}\n\n{ASSERTION}")
    assert versions_of(node, []) == [{"at": CREATED, "by": "reporter", "body": node["body"]}]


def test_versions_are_sorted_oldest_first_whatever_order_github_returns():
    node = _node(body=f"{REPORT}\n\n{ASSERTION}")
    edits = [
        _edit("2026-03-01T00:00:00Z", "maintainer", node["body"]),
        _edit(CREATED, "reporter", REPORT),
    ]
    assert [version["by"] for version in versions_of(node, edits)] == ["reporter", "maintainer"]


def test_a_creation_entry_with_no_editor_is_the_authors():
    edits = [_edit(CREATED, None, REPORT), _edit("2026-03-01T00:00:00Z", "maintainer", REPORT + ASSERTION)]
    assert versions_of(_node(), edits)[0]["by"] == "reporter"


def test_a_creation_entry_is_the_authors_even_if_its_timestamp_is_not_createdat():
    edits = [
        _edit("2026-03-01T00:00:00Z", "maintainer", REPORT + ASSERTION),
        _edit("2026-01-01T00:00:01Z", None, REPORT),
    ]
    assert versions_of(_node(), edits)[0]["by"] == "reporter"


def test_edits_with_the_same_timestamp_keep_githubs_newest_first_order_reversed():
    edits = [_edit(CREATED, "maintainer", REPORT + ASSERTION), _edit(CREATED, "reporter", REPORT)]
    assert [version["by"] for version in versions_of(_node(), edits)] == ["reporter", "maintainer"]


def test_an_assertion_added_later_is_the_editors_and_keeps_the_report_before_it():
    node = _node(body=f"{REPORT}\n\n{ASSERTION}")
    edits = [_edit("2026-03-01T00:00:00Z", "maintainer", node["body"]), _edit(CREATED, "reporter", REPORT)]
    item = describe(node, edits, "NCATSTranslator/Babel")
    assert item["opened_by"] == "reporter"
    assert item["assertion_written_by"] == "maintainer"
    assert item["assertion_written_at"] == "2026-03-01T00:00:00Z"
    assert item["assertion_in_first_version"] is False
    assert item["body_before_assertion"] == REPORT
    assert item["first_assertions"] == [ASSERTION]
    assert item["history_incomplete"] is False


def test_an_assertion_present_from_the_start_is_the_authors_and_has_no_report_before_it():
    item = describe(_node(body=f"{REPORT}\n\n{ASSERTION}"), [], "NCATSTranslator/Babel")
    assert item["assertion_written_by"] == "reporter"
    assert item["assertion_in_first_version"] is True
    assert item["body_before_assertion"] is None


def test_a_yaml_block_counts_as_an_assertion():
    body = f"{REPORT}\n\n```yaml\nbabel_tests:\n  ResolvesWith:\n  - ['CHEBI:1', 'CHEBI:2']\n```\n"
    item = describe(_node(body=body), [], "NCATSTranslator/Babel")
    assert item["carries_assertion"] is True
    assert len(item["assertions"]) == 1


def test_a_body_that_only_mentions_the_keyword_carries_nothing():
    item = describe(_node(body="We should document the {{BabelTest syntax better."), [], "NCATSTranslator/Babel")
    assert item["carries_assertion"] is False
    assert item["assertion_written_by"] is None
    assert item["history_incomplete"] is False


def test_a_deleted_edit_before_the_first_assertion_flags_the_history_as_incomplete():
    node = _node(body=f"{REPORT}\n\n{ASSERTION}")
    edits = [
        _edit(CREATED, "reporter", REPORT),
        _edit("2026-02-01T00:00:00Z", "someone", "redacted", deleted=True),
        _edit("2026-03-01T00:00:00Z", "maintainer", node["body"]),
    ]
    item = describe(node, edits, "NCATSTranslator/Babel")
    assert item["assertion_written_by"] == "maintainer"
    assert item["history_incomplete"] is True
    # The version just before was the deleted one, so there is no report text to pair.
    assert item["body_before_assertion"] is None


def test_a_pull_request_is_labelled_as_one():
    item = describe(_node(typename="PullRequest", body=ASSERTION), [], "NCATSTranslator/Babel")
    assert item["kind"] == "pull_request"


def test_summarise_counts_writers_openers_and_report_assertion_pairs():
    with_test = f"{REPORT}\n\n{ASSERTION}"

    def later(number, author, editor):
        node = _node(number=number, author=author, body=with_test)
        edits = [_edit(CREATED, author, REPORT), _edit("2026-03-01T00:00:00Z", editor, with_test)]
        return describe(node, edits, "NCATSTranslator/Babel")

    items = [
        later(1, "reporter", "maintainer"),  # a pair: someone's report, the maintainer's assertion
        later(2, "other", "maintainer"),  # a second pair
        later(3, "maintainer", "maintainer"),  # the maintainer's own issue
        describe(_node(number=4, author="reporter", body=with_test), [], "NCATSTranslator/Babel"),  # wrote their own
        describe(_node(number=5, body="mentions {{BabelTest only"), [], "NCATSTranslator/Babel"),
    ]
    summary = summarise(items)
    assert summary["maintainer"] == "maintainer"
    assert summary["mention_the_keywords"] == 5
    assert summary["carry_an_assertion"] == 4
    assert summary["assertion_written_by"] == {"maintainer": 3, "reporter": 1}
    assert summary["people_who_opened_one"] == 3
    assert summary["opened_by_someone_other_than_maintainer"] == 3
    assert summary["of_those_assertion_written_by_maintainer_afterwards"] == 2
    assert summary["people_other_than_maintainer_who_wrote_one"] == 1
    assert summary["report_and_assertion_pairs"] == [items[0]["url"], items[1]["url"]]


def test_summarise_takes_a_named_maintainer_over_the_most_frequent_writer():
    item = describe(_node(body=ASSERTION), [], "NCATSTranslator/Babel")
    assert summarise([item], maintainer="someone-else")["opened_by_someone_other_than_maintainer"] == 1


def test_unknown_writers_are_never_the_default_maintainer():
    def later(number, editor):
        node = _node(number=number, author="reporter", body=f"{REPORT}\n\n{ASSERTION}")
        return describe(
            node, [_edit(CREATED, "reporter", REPORT), _edit("2026-03-01T00:00:00Z", editor, node["body"])], "x/y"
        )

    items = [later(1, None), later(2, None), later(3, "maintainer")]
    summary = summarise(items)
    assert summary["maintainer"] == "maintainer"
    assert summary["assertion_written_by"] == {"(unknown)": 2, "maintainer": 1}
    assert summary["report_and_assertion_pairs"] == [items[2]["url"]]


def test_a_deleted_account_is_counted_as_unknown_not_dropped():
    item = describe(_node(author=None, body=ASSERTION), [], "NCATSTranslator/Babel")
    assert summarise([item])["opened_by"] == {"(unknown)": 1}


def test_read_repositories_reads_the_default_section(tmp_path):
    ini = tmp_path / "targets.ini"
    ini.write_text("[DEFAULT]\nRepositories =\n    NCATSTranslator/Babel\n    TranslatorSRI/babel-validation\n")
    assert read_repositories(ini) == ["NCATSTranslator/Babel", "TranslatorSRI/babel-validation"]


def _no_dotenv(monkeypatch):
    monkeypatch.setattr(assertion_authors.dotenv, "load_dotenv", lambda: False)


def _gh_prints(monkeypatch, stdout):
    def run(*args, **kwargs):
        return subprocess.CompletedProcess(args, 0, stdout=stdout)

    monkeypatch.setattr(assertion_authors.subprocess, "run", run)


def test_an_empty_github_token_in_the_shell_means_no_token_and_does_not_ask_gh(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "")
    _no_dotenv(monkeypatch)
    _gh_prints(monkeypatch, "token-from-gh\n")
    with pytest.raises(SystemExit, match="set but empty"):
        assertion_authors.get_token()


def test_an_unset_github_token_falls_back_to_gh(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    _no_dotenv(monkeypatch)
    _gh_prints(monkeypatch, "token-from-gh\n")
    assert assertion_authors.get_token() == "token-from-gh"


def test_gh_printing_nothing_is_no_token(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    _no_dotenv(monkeypatch)
    _gh_prints(monkeypatch, "\n")
    with pytest.raises(SystemExit, match="No GitHub token"):
        assertion_authors.get_token()


def test_main_writes_untrusted_text_escaped(tmp_path, monkeypatch, capsys):
    """A title or body is hostile input: nothing from it may reach the file or the terminal raw."""
    hostile = "\x1b[31mred\x1b[0m \u202egnp.exe \x7f\x85"
    node = _node(body=f"{hostile}\n\n{ASSERTION}")
    node["title"] = hostile
    node["userContentEdits"] = {"totalCount": 0}
    ini = tmp_path / "targets.ini"
    ini.write_text("[DEFAULT]\nRepositories =\n    NCATSTranslator/Babel\n")
    monkeypatch.setattr(assertion_authors, "get_token", lambda: "not-a-real-token")
    monkeypatch.setattr(assertion_authors, "find_candidates", lambda token, repos: [(repos[0], node)])

    out = tmp_path / "nested" / "authors.json"
    assertion_authors.main(["--targets-ini", str(ini), "--out", str(out)])

    written = out.read_text(encoding="utf8")
    assert not any(character in written for character in "\x1b\u202e\x7f\x85")
    assert json.loads(written)["items"][0]["title"] == hostile  # escaped, not lost
    printed = capsys.readouterr().out
    assert "\x1b" not in printed and "not-a-real-token" not in printed


class _Response:
    """Just enough of requests.Response for GitHub.graphql()."""

    def __init__(self, status=200, payload=None, headers=None, text=""):
        self.status_code = status
        self.reason = "reason"
        self.headers = {key.lower(): value for key, value in (headers or {}).items()}
        self.text = text or json.dumps(payload)
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("not JSON")
        return self._payload


def _github_answering(monkeypatch, *responses):
    """
    A GitHub client whose POSTs get these responses in turn; returns it and the sleeps it made.
    The variables each POST sent are kept in the client's `sent` list.
    """
    queue = list(responses)
    sleeps = []
    sent = []

    def post(*args, **kwargs):
        sent.append(kwargs["json"]["variables"])
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(assertion_authors.requests, "post", post)
    monkeypatch.setattr(assertion_authors.time, "sleep", sleeps.append)
    github = assertion_authors.GitHub("not-a-real-token")
    github.sent = sent
    return github, sleeps


OK = _Response(payload={"data": {"node": {"id": "x"}}})


def test_graphql_retries_a_502_with_backoff(monkeypatch):
    github, sleeps = _github_answering(monkeypatch, _Response(502, text="Something went wrong"), OK)
    assert github.graphql("query", {}) == {"node": {"id": "x"}}
    assert sleeps == [5]


def test_graphql_retries_a_connection_error(monkeypatch):
    github, sleeps = _github_answering(monkeypatch, assertion_authors.requests.ConnectionError("down"), OK)
    assert github.graphql("query", {}) == {"node": {"id": "x"}}
    assert len(sleeps) == 1


def test_graphql_waits_as_long_as_a_secondary_rate_limit_asks(monkeypatch):
    limited = _Response(403, text="You have exceeded a secondary rate limit", headers={"Retry-After": "7"})
    github, sleeps = _github_answering(monkeypatch, limited, OK)
    assert github.graphql("query", {}) == {"node": {"id": "x"}}
    assert sleeps == [7]


def test_graphql_waits_for_a_primary_rate_limit_to_reset(monkeypatch):
    monkeypatch.setattr(assertion_authors.time, "time", lambda: 1000)
    limited = _Response(
        payload={"errors": [{"type": "RATE_LIMITED", "message": "API rate limit exceeded"}]},
        headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1030"},
    )
    github, sleeps = _github_answering(monkeypatch, limited, OK)
    assert github.graphql("query", {}) == {"node": {"id": "x"}}
    assert sleeps == [31]


def test_graphql_does_not_retry_a_403_that_is_not_a_rate_limit(monkeypatch):
    github, sleeps = _github_answering(monkeypatch, _Response(403, text="Resource not accessible"), OK)
    with pytest.raises(SystemExit, match="HTTP 403"):
        github.graphql("query", {})
    assert sleeps == []


def test_graphql_gives_up_after_max_attempts(monkeypatch):
    github, sleeps = _github_answering(monkeypatch, *[_Response(502)] * assertion_authors.MAX_ATTEMPTS)
    with pytest.raises(SystemExit, match="failed 6 times"):
        github.graphql("query", {})
    assert len(sleeps) == assertion_authors.MAX_ATTEMPTS - 1


def test_graphql_gives_up_rather_than_wait_too_long(monkeypatch):
    github, sleeps = _github_answering(monkeypatch, _Response(429, headers={"Retry-After": "3600"}), OK)
    with pytest.raises(SystemExit, match="wait 3600s"):
        github.graphql("query", {})
    assert sleeps == []


def test_graphql_keeps_partial_data_and_records_the_error(monkeypatch):
    partial = _Response(payload={"data": {"node": None}, "errors": [{"type": "NOT_FOUND", "message": "\x1bgone"}]})
    github, _ = _github_answering(monkeypatch, partial)
    assert github.graphql("query", {}) == {"node": None}
    assert len(github.warnings) == 1 and "NOT_FOUND" in github.warnings[0]


def test_graphql_exits_on_errors_with_no_data(monkeypatch):
    github, _ = _github_answering(monkeypatch, _Response(payload={"data": None, "errors": [{"message": "bad query"}]}))
    with pytest.raises(SystemExit, match="bad query"):
        github.graphql("query", {})


def _edits_page(edits, next_cursor=None):
    return {
        "data": {
            "node": {
                "userContentEdits": {
                    "nodes": edits,
                    "pageInfo": {"hasNextPage": next_cursor is not None, "endCursor": next_cursor},
                }
            }
        }
    }


def test_all_edits_does_not_fetch_an_unedited_items_history(monkeypatch):
    github, _ = _github_answering(monkeypatch)  # any POST would pop from an empty queue
    node = _node()
    node["userContentEdits"] = {"totalCount": 0}
    assert assertion_authors.all_edits(github, node) == ([], True)


def test_all_edits_pages_through_the_history(monkeypatch):
    newer, older = _edit("2026-03-01T00:00:00Z", "maintainer", ASSERTION), _edit(CREATED, "reporter", REPORT)
    github, _ = _github_answering(
        monkeypatch, _Response(payload=_edits_page([newer], "cursor1")), _Response(payload=_edits_page([older]))
    )
    node = _node()
    node["userContentEdits"] = {"totalCount": 2}
    assert assertion_authors.all_edits(github, node) == ([newer, older], True)


def test_all_edits_marks_an_item_that_vanished_since_the_search_as_incomplete(monkeypatch):
    vanished = _Response(payload={"data": {"node": None}, "errors": [{"type": "NOT_FOUND", "message": "gone"}]})
    github, _ = _github_answering(monkeypatch, vanished)
    node = _node(body=f"{REPORT}\n\n{ASSERTION}")
    node["userContentEdits"] = {"totalCount": 3}
    edits, complete = assertion_authors.all_edits(github, node)
    assert (edits, complete) == ([], False)
    assert describe(node, edits, "NCATSTranslator/Babel", history_complete=complete)["history_incomplete"] is True
    assert len(github.warnings) == 1


def _search_page(nodes, issue_count):
    return _Response(
        payload={
            "data": {
                "search": {
                    "issueCount": issue_count,
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": nodes,
                }
            }
        }
    )


def test_find_candidates_warns_when_search_returns_fewer_than_it_matched(monkeypatch):
    one, two = _node(number=1), _node(number=2)
    github, _ = _github_answering(
        monkeypatch, _search_page([one], 1500), _search_page([], 0), _search_page([one, two], 2), _search_page([], 0)
    )
    found = assertion_authors.find_candidates(github, ["NCATSTranslator/Babel"])
    assert [node["number"] for _, node in found] == [1, 2]
    assert len(github.warnings) == 1
    assert "matched 1500 items but returned 1" in github.warnings[0]
    assert "at most 1000" in github.warnings[0]


def test_find_candidates_does_not_warn_when_search_returned_everything(monkeypatch):
    github, _ = _github_answering(monkeypatch, _search_page([_node()], 1), *[_search_page([], 0)] * 3)
    assert len(assertion_authors.find_candidates(github, ["NCATSTranslator/Babel"])) == 1
    assert github.warnings == []


def test_every_search_names_issues_or_pull_requests(monkeypatch):
    """Without is:issue or is:pull-request, GitHub gives some tokens no results and no error."""
    github, _ = _github_answering(monkeypatch, *[_search_page([], 0)] * 4)
    assertion_authors.find_candidates(github, ["NCATSTranslator/Babel"])
    queries = [variables["q"] for variables in github.sent]
    assert sorted(query.split()[1] for query in queries) == [
        "is:issue",
        "is:issue",
        "is:pull-request",
        "is:pull-request",
    ]


def test_main_refuses_to_write_an_empty_report_when_search_finds_nothing(tmp_path, monkeypatch):
    ini = tmp_path / "targets.ini"
    ini.write_text("[DEFAULT]\nRepositories =\n    NCATSTranslator/Babel\n")
    monkeypatch.setattr(assertion_authors, "get_token", lambda: "not-a-real-token")
    monkeypatch.setattr(assertion_authors, "find_candidates", lambda github, repos: [])
    out = tmp_path / "authors.json"
    with pytest.raises(SystemExit, match="found no issue"):
        assertion_authors.main(["--targets-ini", str(ini), "--out", str(out)])
    assert not out.exists()
