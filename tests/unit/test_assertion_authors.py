"""Unit tests for the tool that records who wrote each BabelTest assertion. No network: every
issue and edit history here is a literal, shaped as GitHub's GraphQL API returns them."""

import json

import pytest

from babel_validation.tools import assertion_authors
from babel_validation.tools.assertion_authors import describe, summarise, versions_of
from babel_validation.tools.claims import claim_text, claims, parse

pytestmark = pytest.mark.unit

REPORT = "CHEBI:1 and CHEBI:2 are the same drug, but they do not merge."
ASSERTION = "{{BabelTest|ResolvesWith|CHEBI:1|CHEBI:2}}"
CREATED = "2026-01-01T00:00:00Z"
LATER = "2026-03-01T00:00:00Z"
REPO = "NCATSTranslator/Babel"


def _node(number=1, author="reporter", body=REPORT, typename="Issue", edits=0):
    """An item as the search returns it, with only the count of its edits."""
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
        "userContentEdits": {"totalCount": edits},
        "timelineItems": {"nodes": []},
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
        _edit(LATER, "maintainer", node["body"]),
        _edit(CREATED, "reporter", REPORT),
    ]
    assert [version["by"] for version in versions_of(node, edits)] == ["reporter", "maintainer"]


def test_a_creation_entry_with_no_editor_is_the_authors():
    edits = [_edit(CREATED, None, REPORT), _edit(LATER, "maintainer", REPORT + ASSERTION)]
    assert versions_of(_node(), edits)[0]["by"] == "reporter"


def test_a_creation_entry_is_the_authors_even_if_its_timestamp_is_not_createdat():
    edits = [
        _edit(LATER, "maintainer", REPORT + ASSERTION),
        _edit("2026-01-01T00:00:01Z", None, REPORT),
    ]
    assert versions_of(_node(), edits)[0]["by"] == "reporter"


def test_edits_with_the_same_timestamp_keep_githubs_newest_first_order_reversed():
    edits = [_edit(CREATED, "maintainer", REPORT + ASSERTION), _edit(CREATED, "reporter", REPORT)]
    assert [version["by"] for version in versions_of(_node(), edits)] == ["reporter", "maintainer"]


def test_an_assertion_added_later_is_the_editors_and_keeps_the_report_before_it():
    node = _node(body=f"{REPORT}\n\n{ASSERTION}")
    edits = [_edit(LATER, "maintainer", node["body"]), _edit(CREATED, "reporter", REPORT)]
    item = describe(node, edits, REPO)
    assert item["opened_by"] == "reporter"
    assert item["assertion_written_by"] == "maintainer"
    assert item["assertion_written_at"] == LATER
    assert item["assertion_in_first_version"] is False
    assert item["body_before_assertion"] == REPORT
    assert [entry["assertions"] for entry in item["assertion_history"]] == [[ASSERTION]]
    assert item["history_incomplete"] is False


def test_the_original_title_is_the_one_before_the_first_renaming():
    node = _node()
    assert describe(node, [], REPO)["original_title"] == node["title"]
    node["timelineItems"]["nodes"] = [{"previousTitle": "Problem with aspirin"}]
    item = describe(node, [], REPO)
    assert (item["original_title"], item["title"]) == ("Problem with aspirin", node["title"])


def test_an_assertion_present_from_the_start_is_the_authors_and_has_no_report_before_it():
    item = describe(_node(body=f"{REPORT}\n\n{ASSERTION}"), [], REPO)
    assert item["assertion_written_by"] == "reporter"
    assert item["assertion_in_first_version"] is True
    assert item["body_before_assertion"] is None


def test_a_yaml_block_counts_as_an_assertion():
    body = f"{REPORT}\n\n```yaml\nbabel_tests:\n  ResolvesWith:\n  - ['CHEBI:1', 'CHEBI:2']\n```\n"
    item = describe(_node(body=body), [], REPO)
    assert item["carries_assertion"] is True
    assert len(item["assertions"]) == 1


def test_a_body_that_only_mentions_the_keyword_carries_nothing():
    item = describe(_node(body="We should document the {{BabelTest syntax better."), [], REPO)
    assert item["carries_assertion"] is False
    assert item["assertion_written_by"] is None
    assert item["history_incomplete"] is False


def test_a_deleted_edit_before_the_first_assertion_flags_the_history_as_incomplete():
    node = _node(body=f"{REPORT}\n\n{ASSERTION}")
    edits = [
        _edit(CREATED, "reporter", REPORT),
        _edit("2026-02-01T00:00:00Z", "someone", "redacted", deleted=True),
        _edit(LATER, "maintainer", node["body"]),
    ]
    item = describe(node, edits, REPO)
    assert item["assertion_written_by"] == "maintainer"
    assert item["history_incomplete"] is True
    # The version just before was the deleted one, so there is no report text to pair.
    assert item["body_before_assertion"] is None


def _yaml(*curies):
    return "```yaml\nbabel_tests:\n  Resolves:\n" + "".join(f"  - {curie}\n" for curie in curies) + "```"


def _resolves(curie):
    return f"Resolves|{curie}|conflations=DrugChemical+GeneProtein"


def _history(*bodies):
    """describe()'s record of an item whose body went through these versions; None is one GitHub lost."""
    edits = [
        _edit(f"2026-01-{day:02}T00:00:00Z", f"editor{day}", body, deleted=body is None)
        for day, body in enumerate(bodies, start=1)
    ]
    return describe(_node(body=bodies[-1]), edits[::-1], REPO)


def _changes(item):
    return [(entry["runs"], entry["added"], entry["removed"]) for entry in item["assertion_history"]]


def test_history_has_an_entry_only_for_versions_that_change_the_assertions():
    item = _history(REPORT, REPORT + ASSERTION, "Reworded. " + ASSERTION, "Reworded. " + _yaml("CHEBI:1"))
    history = item["assertion_history"]
    assert [(entry["at"], entry["by"]) for entry in history] == [
        ("2026-01-02T00:00:00Z", "editor2"),
        ("2026-01-04T00:00:00Z", "editor4"),
    ]
    assert history[-1]["assertions"] == item["assertions"]


def test_an_edit_inside_a_yaml_block_changes_only_the_claims_it_touches():
    item = _history(_yaml("CHEBI:1", "CHEBI:2"), _yaml("CHEBI:1", "CHEBI:3"))
    assert _changes(item)[1] == (True, [_resolves("CHEBI:3")], [_resolves("CHEBI:2")])


def test_the_same_claims_in_another_syntax_are_a_change_that_adds_and_removes_nothing():
    item = _history("{{BabelTest|Resolves|CHEBI:1|CHEBI:2}}", _yaml("CHEBI:2", "CHEBI:1"))
    assert _changes(item)[1] == (True, [], [])


@pytest.mark.parametrize(
    "broken",
    [
        "{{BabelTest|CHEBI:1|Resolves}}",  # the order used before the syntax was settled
        "{{BabelTest||Resolves|CHEBI:1}}",
        "```yaml\nbabel_tests:\nbabel_tests:\n  Resolves:\n  - CHEBI:1\n```",
    ],
    ids=["old order", "no name", "duplicate key"],
)
def test_assertions_that_do_not_run_are_kept_but_not_compared(broken):
    item = _history(broken, _yaml("CHEBI:1"), broken, _yaml("CHEBI:2"))
    assert item["assertion_history"][0]["assertions"] == [broken]
    assert _changes(item) == [
        (False, None, None),
        (True, [_resolves("CHEBI:1")], []),
        (False, None, None),
        # Against the last version that ran, not the broken one between them.
        (True, [_resolves("CHEBI:2")], [_resolves("CHEBI:1")]),
    ]


def test_correcting_a_curies_spelling_is_a_respelling_not_a_new_claim():
    item = _history(_yaml("chebi:1", "UMLS%3AC2", "CHEBI:3"), _yaml("CHEBI:1", "UMLS:C2", "CHEBI:4"))
    entry = item["assertion_history"][1]
    assert entry["respelled"] == [
        [_resolves("UMLS%3AC2"), _resolves("UMLS:C2")],
        [_resolves("chebi:1"), _resolves("CHEBI:1")],
    ]
    assert (entry["added"], entry["removed"]) == ([_resolves("CHEBI:4")], [_resolves("CHEBI:3")])


def test_correcting_the_case_of_a_biolink_type_is_a_change():
    # The test could never pass before it, so it must not look like a change of form only.
    before, after = "ResolvesWithType|biolink:smallmolecule|CHEBI:1", "ResolvesWithType|biolink:SmallMolecule|CHEBI:1"
    entry = _history(f"{{{{BabelTest|{before}}}}}", f"{{{{BabelTest|{after}}}}}")["assertion_history"][1]
    defaults = "|conflations=DrugChemical+GeneProtein"
    assert (entry["added"], entry["removed"], entry["respelled"]) == ([after + defaults], [before + defaults], [])


def test_adding_a_synonym_adds_one_claim():
    item = _history(
        "{{BabelTest|ShouldNotHaveSynonym|CHEBI:1|a|b}}", "{{BabelTest|ShouldNotHaveSynonym|CHEBI:1|b|a|c}}"
    )
    assert _changes(item)[-1] == (True, ["ShouldNotHaveSynonym|CHEBI:1|c"], [])


def test_replaying_the_changes_gives_the_final_claims_even_if_one_was_removed_and_put_back():
    item = _history(
        _yaml("CHEBI:1", "CHEBI:2"),
        _yaml("chebi:2"),
        _yaml("CHEBI:2", "CHEBI:1", "CHEBI:3"),
    )
    replayed = set()
    for entry in item["assertion_history"]:
        replayed -= set(entry["removed"]) | {before for before, _ in entry["respelled"]}
        replayed |= set(entry["added"]) | {after for _, after in entry["respelled"]}
    final = claims(parse("\n".join(item["assertions"]), "test")["assertions"])
    assert replayed == {claim_text(claim) for claim in final}
    assert len(replayed) == 3


def test_removing_every_assertion_is_a_change():
    item = _history(ASSERTION, REPORT)
    assert item["carries_assertion"] is False
    assert item["assertion_history"][-1]["assertions"] == []
    assert _changes(item)[-1] == (True, [], ["ResolvesWith|CHEBI:1|CHEBI:2|conflations=DrugChemical+GeneProtein"])


def test_a_version_github_lost_is_counted_and_skipped():
    item = _history(_yaml("CHEBI:1"), None, _yaml("CHEBI:1"))
    assert item["versions_missing"] == 1
    assert len(item["assertion_history"]) == 1
    # history_incomplete is about who wrote the first assertion, which this one cannot affect.
    assert item["history_incomplete"] is False


@pytest.mark.parametrize(
    "assertion, expected",
    [
        (
            "{{BabelTest|ResolvesWith|MESH:D2|CHEBI:1|conflations=none}}",
            "ResolvesWith|CHEBI:1|MESH:D2|conflations=none",
        ),
        ("{{BabelTest|SearchByName|Aspirin|CHEBI:1}}", "SearchByName|aspirin|CHEBI:1"),
        # Only a search query is put in lower case: here the first param is the CURIE.
        ("{{BabelTest|HasLabel|CHEBI:1|Aspirin|conflations=none}}", "HasLabel|CHEBI:1|Aspirin|conflations=none"),
        ("{{BabelTest|ShouldNotHaveSynonym|CHEBI:1|Aspirin}}", "ShouldNotHaveSynonym|CHEBI:1|Aspirin"),
        # NodeNorm's types are compared exactly, so a type in the wrong case is another test.
        (
            "{{BabelTest|ResolvesWithType|biolink:smallmolecule|CHEBI:1|conflations=none}}",
            "ResolvesWithType|biolink:smallmolecule|CHEBI:1|conflations=none",
        ),
        ("{{BabelTest|Needed}}", "Needed"),
    ],
)
def test_claim_text_sorts_curies_and_names_conflations_where_they_apply(assertion, expected):
    assert [claim_text(claim) for claim in claims(parse(assertion, "test")["assertions"])] == [expected]


def test_a_pull_request_is_labelled_as_one():
    item = describe(_node(typename="PullRequest", body=ASSERTION), [], REPO)
    assert item["kind"] == "pull_request"


def _added_later(number, author, editor):
    """An item opened with a bare report, to which `editor` later added an assertion."""
    node = _node(number=number, author=author, body=f"{REPORT}\n\n{ASSERTION}")
    return describe(node, [_edit(LATER, editor, node["body"]), _edit(CREATED, author, REPORT)], REPO)


def test_summarise_counts_writers_openers_and_report_assertion_pairs():
    items = [
        _added_later(1, "reporter", "maintainer"),  # a pair: someone's report, the maintainer's assertion
        _added_later(2, "other", "maintainer"),  # a second pair
        _added_later(3, "maintainer", "maintainer"),  # the maintainer's own issue
        describe(_node(number=4, author="reporter", body=f"{REPORT}\n\n{ASSERTION}"), [], REPO),  # wrote their own
        describe(_node(number=5, body="mentions {{BabelTest only"), [], REPO),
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


def _edited_before(*editors, opener="reporter"):
    """An item whose report each of `editors` edited in turn, before the maintainer added an assertion."""
    node = _node(author=opener, body=f"{REPORT}\n\n{ASSERTION}")
    edits = [_edit(CREATED, opener, REPORT)]
    edits += [_edit(f"2026-02-0{day}T00:00:00Z", by, f"{REPORT} {day}") for day, by in enumerate(editors, 1)]
    return describe(node, [*edits, _edit(LATER, "maintainer", node["body"])], REPO)


@pytest.mark.parametrize(
    "editors, others",
    [
        ((), []),
        (("reporter", "reporter"), []),
        (("maintainer",), ["maintainer"]),
        # The reporter's later edit does not take out what the maintainer put in.
        (("someone", "maintainer", "someone", "reporter"), ["maintainer", "someone"]),
        ((None,), ["(unknown)"]),
    ],
)
def test_whoever_else_edited_a_report_before_its_assertion_is_recorded(editors, others):
    assert _edited_before(*editors)["report_edited_by_others"] == others


def test_a_deleted_reporters_edits_cannot_be_told_from_anyone_elses():
    assert _edited_before(None, opener=None)["report_edited_by_others"] == ["(unknown)"]


def test_an_item_with_no_report_before_an_assertion_has_no_other_editors():
    for item in (describe(_node(body=ASSERTION), [], REPO), describe(_node(), [], REPO)):
        assert item["report_edited_by_others"] == []


def test_summarise_lists_the_pairs_whose_report_someone_else_edited():
    edited, own = _edited_before("maintainer"), _edited_before("reporter")
    own["url"] += "0"
    assert summarise([edited, own])["pairs_edited_by_others"] == [edited["url"]]
    # Not a pair, so no model is given it.
    assert summarise([_edited_before("someone", opener="maintainer")])["pairs_edited_by_others"] == []


def test_main_warns_of_a_report_that_someone_else_edited(tmp_path, monkeypatch, capsys):
    node = _node(body=f"{REPORT}\n\n{ASSERTION}", edits=3)
    edits = [
        _edit(LATER, "maintainer", node["body"]),
        _edit("2026-02-01T00:00:00Z", "maintainer", f"{REPORT} CHEBI:3 too."),
        _edit(CREATED, "reporter", REPORT),
    ]
    ini = tmp_path / "targets.ini"
    ini.write_text(f"[DEFAULT]\nRepositories =\n    {REPO}\n")
    monkeypatch.setattr(assertion_authors, "get_token", lambda: "not-a-real-token")
    monkeypatch.setattr(assertion_authors, "find_candidates", lambda github, repos: [(repos[0], node)])
    monkeypatch.setattr(assertion_authors, "all_edits", lambda github, node: (edits, True))
    assertion_authors.main(["--targets-ini", str(ini), "--out", str(tmp_path / "authors.json")])
    [warning] = [line for line in capsys.readouterr().err.splitlines() if "edited" in line]
    assert node["url"] in warning


def test_summarise_takes_a_named_maintainer_over_the_most_frequent_writer():
    item = describe(_node(body=ASSERTION), [], REPO)
    assert summarise([item], maintainer="someone-else")["opened_by_someone_other_than_maintainer"] == 1


def test_unknown_writers_are_never_the_default_maintainer():
    items = [
        _added_later(1, "reporter", None),
        _added_later(2, "reporter", None),
        _added_later(3, "reporter", "maintainer"),
    ]
    summary = summarise(items)
    assert summary["maintainer"] == "maintainer"
    assert summary["assertion_written_by"] == {"(unknown)": 2, "maintainer": 1}
    assert summary["report_and_assertion_pairs"] == [items[2]["url"]]


def test_a_deleted_account_is_counted_as_unknown_not_dropped():
    item = describe(_node(author=None, body=ASSERTION), [], REPO)
    assert summarise([item])["opened_by"] == {"(unknown)": 1}


def test_get_token_exits_without_a_token(monkeypatch):
    # Set but empty: .env cannot override it, so this holds whatever the developer's .env says.
    monkeypatch.setenv("GITHUB_TOKEN", "")
    with pytest.raises(SystemExit, match="No GitHub token"):
        assertion_authors.get_token()


def test_main_writes_untrusted_text_escaped(tmp_path, monkeypatch, capsys):
    """A title or body is hostile input: nothing from it may reach the file or the terminal raw."""
    hostile = "\x1b[31mred\x1b[0m \u202egnp.exe \x7f\x85"
    node = _node(body=f"{hostile}\n\n{ASSERTION}")
    node["title"] = hostile
    ini = tmp_path / "targets.ini"
    ini.write_text(f"[DEFAULT]\nRepositories =\n    {REPO}\n")
    monkeypatch.setattr(assertion_authors, "get_token", lambda: "not-a-real-token")
    monkeypatch.setattr(assertion_authors, "find_candidates", lambda github, repos: [(repos[0], node)])

    out = tmp_path / "nested" / "authors.json"
    assertion_authors.main(["--targets-ini", str(ini), "--out", str(out)])

    written = out.read_text(encoding="utf8")
    assert not any(character in written for character in "\x1b\u202e\x7f\x85")
    assert json.loads(written)["items"][0]["title"] == hostile  # escaped, not lost
    printed = capsys.readouterr().out
    assert "\x1b" not in printed and "not-a-real-token" not in printed


def test_main_writes_no_link_to_a_google_sheet_and_warns_of_other_domains(tmp_path, monkeypatch, capsys):
    """The output gets committed, and no commit may hold the test sheet's ID (AGENTS.md)."""
    link = "https://docs.google.com/spreadsheets/d/FAKE_SHEET_ID/edit?gid=0#gid=0"
    report = f"See [the sheet]({link}), row 7, and https://example.org/FAKE_TOKEN. {REPORT}"
    assertion = "{{BabelTest|HasLabel|CHEBI:1|" + link + "}}"
    node = _node(body=f"{report}\n\n{assertion}", edits=2)
    node["title"] = f"Wrong in {link}"
    edits = [_edit(LATER, "maintainer", node["body"]), _edit(CREATED, "reporter", report)]
    ini = tmp_path / "targets.ini"
    ini.write_text(f"[DEFAULT]\nRepositories =\n    {REPO}\n")
    monkeypatch.setattr(assertion_authors, "get_token", lambda: "not-a-real-token")
    monkeypatch.setattr(assertion_authors, "find_candidates", lambda github, repos: [(repos[0], node)])
    monkeypatch.setattr(assertion_authors, "all_edits", lambda github, node: (edits, True))

    out = tmp_path / "authors.json"
    assertion_authors.main(["--targets-ini", str(ini), "--out", str(out)])

    text = out.read_text(encoding="utf8")
    assert "FAKE_SHEET_ID" not in text
    written = json.loads(text)
    item = written["items"][0]
    # Only the link goes: the report around it is what a model is measured on.
    assert item["body_before_assertion"] == report.replace(link, "GOOGLE-LINK-REMOVED")
    assert item["title"] == "Wrong in GOOGLE-LINK-REMOVED"

    assert [line for line in written["link_warnings"] if line.endswith("links to example.org")]
    printed = capsys.readouterr().err
    assert "links to example.org" in printed and "Google links" in printed
    assert "FAKE" not in printed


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

    monkeypatch.setattr(assertion_authors.time, "sleep", sleeps.append)
    github = assertion_authors.GitHub("not-a-real-token")
    monkeypatch.setattr(github.session, "post", post)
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
    page = {"nodes": edits, "pageInfo": {"hasNextPage": next_cursor is not None, "endCursor": next_cursor}}
    return _Response(payload={"data": {"node": {"userContentEdits": page}}})


def test_all_edits_does_not_fetch_an_unedited_items_history(monkeypatch):
    github, _ = _github_answering(monkeypatch)  # any POST would pop from an empty queue
    assert assertion_authors.all_edits(github, _node()) == ([], True)


def test_all_edits_pages_through_the_history(monkeypatch):
    newer, older = _edit(LATER, "maintainer", ASSERTION), _edit(CREATED, "reporter", REPORT)
    github, _ = _github_answering(monkeypatch, _edits_page([newer], "cursor1"), _edits_page([older]))
    assert assertion_authors.all_edits(github, _node(edits=2)) == ([newer, older], True)


def test_all_edits_marks_an_item_that_vanished_since_the_search_as_incomplete(monkeypatch):
    vanished = _Response(payload={"data": {"node": None}, "errors": [{"type": "NOT_FOUND", "message": "gone"}]})
    github, _ = _github_answering(monkeypatch, vanished)
    node = _node(body=f"{REPORT}\n\n{ASSERTION}", edits=3)
    edits, complete = assertion_authors.all_edits(github, node)
    assert (edits, complete) == ([], False)
    assert describe(node, edits, REPO, history_complete=complete)["history_incomplete"] is True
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
    found = assertion_authors.find_candidates(github, [REPO])
    assert [node["number"] for _, node in found] == [1, 2]
    assert len(github.warnings) == 1
    assert "matched 1500 items but returned 1" in github.warnings[0]
    assert "at most 1000" in github.warnings[0]


def test_find_candidates_does_not_warn_when_search_returned_everything(monkeypatch):
    github, _ = _github_answering(monkeypatch, _search_page([_node()], 1), *[_search_page([], 0)] * 3)
    assert len(assertion_authors.find_candidates(github, [REPO])) == 1
    assert github.warnings == []


def test_every_search_names_issues_or_pull_requests(monkeypatch):
    """Without is:issue or is:pull-request, GitHub gives some tokens no results and no error."""
    github, _ = _github_answering(monkeypatch, *[_search_page([], 0)] * 4)
    assertion_authors.find_candidates(github, [REPO])
    queries = [variables["q"] for variables in github.sent]
    assert sorted(query.split()[1] for query in queries) == [
        "is:issue",
        "is:issue",
        "is:pull-request",
        "is:pull-request",
    ]


def test_main_refuses_a_malformed_sheet_id_before_asking_github(tmp_path, monkeypatch):
    def no_search(github, repositories):
        raise AssertionError("GitHub was asked")

    ini = tmp_path / "targets.ini"
    ini.write_text(f"[DEFAULT]\nRepositories =\n    {REPO}\n")
    monkeypatch.setenv("BABEL_VALIDATION_SHEET_ID", "")
    monkeypatch.setenv("BABEL_VALIDATION_BLOCKLIST_SHEET_ID", "https://example.org/not-an-id")
    monkeypatch.setattr(assertion_authors, "get_token", lambda: "not-a-real-token")
    monkeypatch.setattr(assertion_authors, "find_candidates", no_search)
    with pytest.raises(RuntimeError, match="BABEL_VALIDATION_BLOCKLIST_SHEET_ID does not look like"):
        assertion_authors.main(["--targets-ini", str(ini), "--out", str(tmp_path / "authors.json")])


@pytest.mark.parametrize("out", ["a-directory", "a-file/authors.json"])
def test_main_refuses_an_unusable_out_path_before_asking_github(tmp_path, monkeypatch, out):
    def no_search(github, repositories):
        raise AssertionError("GitHub was asked")

    ini = tmp_path / "targets.ini"
    ini.write_text(f"[DEFAULT]\nRepositories =\n    {REPO}\n")
    (tmp_path / "a-directory").mkdir()
    (tmp_path / "a-file").write_text("")
    monkeypatch.setattr(assertion_authors, "get_token", lambda: "not-a-real-token")
    monkeypatch.setattr(assertion_authors, "find_candidates", no_search)
    with pytest.raises(SystemExit, match="Cannot write"):
        assertion_authors.main(["--targets-ini", str(ini), "--out", str(tmp_path / out)])


def test_checking_the_out_path_leaves_what_is_there_alone(tmp_path):
    existing, missing = tmp_path / "existing.json", tmp_path / "new" / "missing.json"
    existing.write_text("an earlier run")
    assertion_authors.check_can_write(existing)
    assertion_authors.check_can_write(missing)
    assert existing.read_text() == "an earlier run"
    assert not missing.exists()


def test_main_refuses_to_write_an_empty_report_when_search_finds_nothing(tmp_path, monkeypatch):
    ini = tmp_path / "targets.ini"
    ini.write_text(f"[DEFAULT]\nRepositories =\n    {REPO}\n")
    monkeypatch.setattr(assertion_authors, "get_token", lambda: "not-a-real-token")
    monkeypatch.setattr(assertion_authors, "find_candidates", lambda github, repos: [])
    out = tmp_path / "authors.json"
    with pytest.raises(SystemExit, match="found no issue"):
        assertion_authors.main(["--targets-ini", str(ini), "--out", str(out)])
    assert not out.exists()
