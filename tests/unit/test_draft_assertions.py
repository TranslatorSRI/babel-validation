"""Unit tests for the tool that drafts BabelTest assertions from users' reports. No network and no
model: the reports are literals, and `claude` is replaced by a stand-in that records its command."""

import json
import subprocess

import pytest

from babel_validation.tools import draft_assertions
from babel_validation.tools.draft_assertions import claims, compare, curies, pairs_from, parse, summarise

pytestmark = pytest.mark.unit

REPORT = "CHEBI:1 (aspirin) and PUBCHEM.COMPOUND:2 are the same drug, but they do not merge."
REFERENCE = "{{BabelTest|ResolvesWith|CHEBI:1|PUBCHEM.COMPOUND:2}}"


def _item(number=1, opened_by="reporter", written_by="maintainer", before=REPORT, assertions=(REFERENCE,)):
    """A record as assertion_authors.py writes it, with only the fields these tools read."""
    return {
        "repository": "NCATSTranslator/Babel",
        "number": number,
        "url": f"https://github.com/NCATSTranslator/Babel/issues/{number}",
        "kind": "issue",
        "title": "Two identifiers for one drug",
        "opened_by": opened_by,
        "carries_assertion": bool(assertions),
        "assertions": list(assertions),
        "assertion_written_by": written_by,
        "body_before_assertion": before,
        "history_incomplete": False,
    }


def _parsed(text):
    return parse(text, "test")["assertions"]


def test_pairs_are_reports_by_others_that_the_maintainer_encoded_later():
    authors = {
        "items": [
            _item(1),
            _item(2),
            _item(3, opened_by="maintainer"),  # the maintainer's own report
            _item(4, written_by="reporter"),  # the reporter wrote the test
            _item(5, before=None),  # the assertion was there from the first version
        ]
    }
    assert [item["number"] for item in pairs_from(authors, "maintainer")] == [1, 2]


def test_wiki_and_yaml_say_the_same_claims():
    yaml_text = "```yaml\nbabel_tests:\n  ResolvesWith:\n    - [PUBCHEM.COMPOUND:2, CHEBI:1]\n```"
    assert claims(_parsed(REFERENCE)) == claims(_parsed(yaml_text))


def test_resolves_splits_into_one_claim_per_curie():
    assert claims(_parsed("{{BabelTest|Resolves|CHEBI:1|CHEBI:2}}")) == {
        ("resolves", "CHEBI:1"),
        ("resolves", "CHEBI:2"),
    }


def test_resolves_and_resolves_with_are_different_claims():
    assert not claims(_parsed("{{BabelTest|Resolves|CHEBI:1}}")) & claims(_parsed(REFERENCE))


def test_curies_ignore_biolink_types_and_urls():
    text = "{{BabelTest|ResolvesWithType|biolink:Drug|CHEBI:1}} see https://example.org/x and MESH:D012254."
    assert curies(text) == {"CHEBI:1", "MESH:D012254"}


def test_parse_reports_an_error_rather_than_raising():
    result = parse("```yaml\nbabel_tests:\n  - not a mapping\n```", "test")
    assert result["assertions"] == []
    assert result["error"]


def test_parse_lists_unknown_assertion_names():
    assert parse("{{BabelTest|IsAwesome|CHEBI:1}}", "test")["unknown"] == ["IsAwesome"]


def test_a_matching_draft_shares_every_claim():
    result = compare(_item(), {"text": REFERENCE})
    assert result["shared_claims"] == result["reference_claims"] == 1
    assert result["draft_curies_not_in_report"] == []
    assert not result["declined"]


def test_an_identifier_from_outside_the_report_is_counted():
    result = compare(_item(), {"text": "{{BabelTest|ResolvesWith|CHEBI:1|MESH:D000001}}"})
    assert result["shared_claims"] == 0
    assert result["draft_curies_not_in_report"] == ["MESH:D000001"]


def test_a_draft_that_declines_is_marked():
    result = compare(_item(), {"text": "NONE: the report asks a question."})
    assert result["declined"]
    assert result["draft_claims"] == 0


def test_summary_counts_failed_calls():
    records = [
        {"draft": {"text": REFERENCE, "cost_usd": 0.01}, "comparison": compare(_item(), {"text": REFERENCE})},
        {"draft": {"text": None, "error": "boom"}, "comparison": None},
    ]
    summary = summarise(records)
    assert summary["pairs"] == 2
    assert summary["failed_calls"] == 1
    assert summary["all_reference_claims_matched"] == 1


def test_the_model_runs_with_every_tool_off_and_the_report_on_stdin(monkeypatch):
    # Feeding an untrusted issue body to a model is safe only because the model can do nothing
    # but answer: no tools, no MCP servers, no settings that could add either.
    seen = {}

    def fake_run(command, **kwargs):
        seen["command"], seen["input"] = command, kwargs["input"]
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"result": REFERENCE}), stderr="")

    monkeypatch.setattr(draft_assertions.subprocess, "run", fake_run)
    result = draft_assertions.draft(_item(), "a-model", "SYNTAX")

    command = seen["command"]
    assert command[command.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in command
    assert command[command.index("--setting-sources") + 1] == ""
    assert REPORT not in " ".join(command)
    assert REPORT in seen["input"]
    assert result["text"] == REFERENCE


def test_a_failed_call_is_a_result_not_an_exception(monkeypatch):
    monkeypatch.setattr(
        draft_assertions.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0, stdout="not json", stderr=""),
    )
    result = draft_assertions.draft(_item(), "a-model", "SYNTAX")
    assert result["text"] is None
    assert "other than JSON" in result["error"]
