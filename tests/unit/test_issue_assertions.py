"""What the dashboard says about a GitHub issue: each assertion in words, the record the issue test
makes of them, and what the report generator publishes from that record. No network."""

import json

import pytest

from babel_validation import parse_babel_tests
from babel_validation.assertions import ASSERTION_HANDLERS
from babel_validation.tools import generate_report
from babel_validation.tools.generate_report import build_results, issue_details
from babel_validation.tools.issue_assertions import recorded_assertions

pytestmark = pytest.mark.unit

KEY = "github_issues/test_github_issues.py::test_github_issue[NCATSTranslator/Babel#1]"


def words(name, *params):
    return ASSERTION_HANDLERS[name.lower()].describe_params_list(list(params))


@pytest.mark.parametrize(
    "assertion, expected",
    [
        (("Resolves", "A:1"), "A:1 resolves"),
        (("Resolves", "A:1", "B:2", "C:3"), "A:1, B:2 and C:3 each resolve"),
        (("DoesNotResolve", "A:1"), "A:1 does not resolve"),
        (("DoesNotResolve", "A:1", "B:2"), "A:1 and B:2 do not resolve"),
        (("ResolvesWith", "A:1", " B:2 "), "A:1 resolves with B:2"),
        (("DoesNotResolveWith", "A:1", "B:2"), "A:1 does not resolve with B:2"),
        # It passes if any two differ, so it must not read as if all of them do.
        (("DoesNotResolveWith", "A:1", "B:2", "C:3"), "A:1, B:2 and C:3 do not all resolve together"),
        (("HasLabel", "A:1", "water"), 'A:1 has the label "water"'),
        (("ResolvesWithType", "biolink:Gene", "A:1"), "A:1 has the type biolink:Gene"),
        (("ResolvesWithType", "biolink:Gene", "A:1", "B:2"), "A:1 and B:2 each have the type biolink:Gene"),
        (("SearchByName", "water", "A:1"), 'searching for "water" finds A:1'),
        (("ShouldNotHaveSynonym", "A:1", "x", "y"), 'A:1 does not have the synonym "x" or "y"'),
        (("Needed", "placeholder"), "a test still has to be written for this issue"),
    ],
)
def test_each_assertion_in_words(assertion, expected):
    assert words(*assertion)[0] == expected


def test_every_assertion_has_words_of_its_own():
    # The default still works for a new one, but only names it and lists its params.
    described = {name for name, handler in ASSERTION_HANDLERS.items() if "describe" in vars(type(handler))}
    assert described == set(ASSERTION_HANDLERS)


def test_only_a_conflation_that_was_chosen_is_named():
    assert words("ResolvesWith", "A:1", "B:2", "conflations=none")[0] == "A:1 resolves with B:2, with no conflation"
    assert words("ResolvesWith", "A:1", "B:2", "conflations=DrugChemical")[0].endswith(
        "with DrugChemical conflation only"
    )
    assert "conflation" not in words("ResolvesWith", "A:1", "B:2", "conflations=GeneProtein+DrugChemical")[0]


def test_the_curies_leave_out_types_labels_and_searches():
    assert words("ResolvesWithType", "biolink:Gene", "A:1", "B:2")[1] == ["A:1", "B:2"]
    assert words("HasLabel", "A:1", "note: water")[1] == ["A:1"]
    assert words("SearchByName", "x:y", "A:1")[1] == ["A:1"]


def test_a_params_list_that_cannot_be_evaluated_is_shown_as_written():
    # Its params may not be where describe() and curie_params() expect them.
    assert words("HasLabel", "A:1") == ("HasLabel: A:1 (cannot be tested as written)", [])
    assert words("ResolvesWith", "A:1", "not a curie")[1] == []


class TestRecorded:
    def test_it_has_one_statement_for_each_params_list_in_order(self):
        body = "{{BabelTest|Resolves|A:1}}\n{{BabelTest|ResolvesWith|A:1|B:2}}\n{{BabelTest|Needed}}"
        recorded = recorded_assertions(parse_babel_tests(body))
        assert recorded["total"] == 3
        assert [s["text"] for s in recorded["statements"]][:2] == ["A:1 resolves", "A:1 resolves with B:2"]

    def test_a_long_issue_is_cut_and_says_how_many_there_were(self):
        params = "\n".join(f"    - 'A:{i}'" for i in range(generate_report.MAX_STATEMENTS + 50))
        recorded = recorded_assertions(parse_babel_tests(f"```yaml\nbabel_tests:\n  Resolves:\n{params}\n```"))
        assert recorded["total"] == generate_report.MAX_STATEMENTS + 50
        assert len(recorded["statements"]) == generate_report.MAX_STATEMENTS

    def test_the_largest_issue_the_parser_accepts_stays_small(self):
        params = ", ".join(f"'A:{'x' * 990}{i:03}'" for i in range(900))
        recorded = recorded_assertions(
            parse_babel_tests(f"```yaml\nbabel_tests:\n  Resolves:\n    - [{params[:60000].rsplit(',', 1)[0]}]\n```")
        )
        assert len(json.dumps(recorded)) < 2000


class TestPublished:
    def details(self, **props):
        return issue_details(props)

    def test_title_state_and_assertions(self):
        recorded = recorded_assertions(parse_babel_tests("{{BabelTest|ResolvesWith|A:1|B:2}}"))
        assert self.details(issue_title="Water", issue_state="open", issue_assertions=recorded) == {
            "title": "Water",
            "state": "open",
            "asserts": {"total": 1, "statements": [{"text": "A:1 resolves with B:2", "curies": ["A:1", "B:2"]}]},
        }

    def test_a_run_from_before_these_were_recorded_has_none_of_them(self):
        assert self.details(issue_state="closed") == {"state": "closed"}

    def test_hostile_text_is_escaped_and_cut(self):
        details = self.details(
            issue_title="\x1b[31m\u202e<img src=x>" + "t" * 1000,
            issue_assertions={"total": 1, "statements": [{"text": "\x1b[0m" + "x" * 1000, "curies": []}]},
        )
        assert details["title"].startswith("\\x1b[31m\\u202e<img src=x>")
        assert details["title"].endswith("…[truncated]") and len(details["title"]) < 400
        text = details["asserts"]["statements"][0]["text"]
        assert "\x1b" not in text and len(text) < 600

    @pytest.mark.parametrize("curie", ["javascript", "A: 1", "A:1\u202e", "A:" + "1" * 500, 7, None, ["A:1"]])
    def test_what_is_not_a_curie_is_not_published_as_one(self, curie):
        recorded = {"total": 1, "statements": [{"text": "x", "curies": [curie, "A:1"]}]}
        assert self.details(issue_assertions=recorded)["asserts"]["statements"][0]["curies"] == ["A:1"]

    @pytest.mark.parametrize(
        "recorded", [None, [], "x", {}, {"statements": "x"}, {"statements": [None, {"text": 1}]}, {"total": "many"}]
    )
    def test_a_malformed_record_costs_the_list_and_not_the_report(self, recorded):
        assert self.details(issue_title="T", issue_state="elsewhere", issue_assertions=recorded) == {"title": "T"}

    def results(self, nodeid, **props):
        record = {"id": nodeid, "when": "call", "outcome": "passed", "props": props}
        return build_results([record], ["dev"], ["ncatstranslator/babel"])[0]

    def test_google_links_are_removed_wherever_they_are(self):
        link = "https://docs.google.com/spreadsheets/d/abc123"
        statement = {"text": f'A:1 has the label "{link}"', "curies": ["https://docs.google.com/spreadsheets/d/abc123"]}
        results = self.results(
            "tests/" + KEY[:-1] + "-dev]",
            issue_title=f"See {link}",
            issue_assertions={"total": 1, "statements": [statement]},
        )
        assert results[KEY]["issue"] == "NCATSTranslator/Babel#1"
        assert results[KEY]["title"] == "See GOOGLE-LINK-REMOVED"
        assert "google.com" not in json.dumps(results) and "abc123" not in json.dumps(results)

    def test_only_an_allowlisted_issue_gets_them(self):
        nodeid = "github_issues/test_github_issues.py::test_github_issue[evil/repo#1-dev]"
        (result,) = self.results(nodeid, issue_title="T").values()
        assert result["kind"] == "other" and "title" not in result
