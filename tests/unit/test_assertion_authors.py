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
    edits = [_edit("2026-03-01T00:00:00Z", "maintainer", REPORT + ASSERTION), _edit("2026-01-01T00:00:01Z", None, REPORT)]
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
        return describe(node, [_edit(CREATED, "reporter", REPORT), _edit("2026-03-01T00:00:00Z", editor, node["body"])], "x/y")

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
    node["userContentEdits"] = {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}}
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
