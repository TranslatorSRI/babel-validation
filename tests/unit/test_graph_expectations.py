"""tests/retriever_graphs.yaml: what the loader rejects, and comparing an entry with what is served."""

import pytest

from babel_validation.core.graph_expectations import (
    GraphExpectationsError,
    load_graph_expectations,
    parse_graph_expectations,
    render_entry,
)
from babel_validation.services.retriever import KnowledgeGraph

pytestmark = pytest.mark.unit

ISSUE = "NCATSTranslator/translator-ingests#612"
ENTRY = f"""\
ci:
  known_mix: {ISSUE}
  tier_0: 2026jul22
  tier_1:
    release: 2025sep1
    except:
      2026jul22: [ctkp, dakp]
"""


def graphs(tier_1, tier_0="2026jul22"):
    return [KnowledgeGraph(0, "translator_kg", tier_0)] + [KnowledgeGraph(1, name, r) for name, r in tier_1.items()]


SERVED = {"alliance": "2025sep1", "ctd": "2025sep1", "goa": "2025sep1", "ctkp": "2026jul22", "dakp": "2026jul22"}


def test_an_entry_that_is_right_has_no_differences():
    entry = parse_graph_expectations(ENTRY)["ci"]
    assert entry.known_mix == ISSUE
    assert entry.differences(graphs(SERVED)) == []
    # A graph nobody listed is expected on the tier's usual release.
    assert entry.differences(graphs({**SERVED, "new_source": "2025sep1"})) == []


def test_every_kind_of_difference_is_listed():
    entry = parse_graph_expectations(ENTRY)["ci"]
    served = {"alliance": "2026jul22", "ctkp": "2025sep1", "new_source": None}
    assert entry.differences(graphs(served, tier_0="2025sep1")) == [
        "Tier 0 'translator_kg' is on '2025sep1', not '2026jul22'",
        "Tier 1 'alliance' is on '2026jul22', not '2025sep1'",
        "Tier 1 'ctkp' is on '2025sep1', not '2026jul22'",
        "Tier 1 'new_source' is on None, not '2025sep1'",
        "Tier 1 has no graph named 'dakp'",
    ]


def test_differences_escape_what_retriever_sent():
    entry = parse_graph_expectations("ci: {tier_0: 2026jul22, tier_1: 2026jul22}")["ci"]
    (line,) = entry.differences(graphs({"\x1b[31mevil": "\x1b[0m" + "x" * 1000}))
    assert "\x1b" not in line
    assert len(line) < 500


def test_a_rendered_entry_is_the_one_in_the_file():
    assert render_entry("ci", graphs(SERVED), ISSUE) == ENTRY


@pytest.mark.parametrize(
    "served",
    [
        SERVED,
        {"a": "2025sep1", "b": "2026jul22"},  # A tie.
        {"a": "2026jul22", "b": "2026jul22"},
        {"a": "2025sep1", "b": "2026jul22", "c": "2026aug1-dev", "d": "2025sep1"},
        # Names that YAML would read as something else, or that would break out of the list.
        {"a": "2026jul22", "b": "2026jul22", "no": "2025sep1", "null": "2025sep1", "1": "2025sep1"},
        {"a": "2026jul22", "b": "2026jul22", "x]\nprod: {": "2025sep1", "\x1b\x7f\u202e'\"": "2025sep1"},
    ],
)
def test_a_rendered_entry_describes_what_is_served(served):
    text = render_entry("ci", graphs(served), ISSUE)
    assert "\x1b" not in text and "\x7f" not in text
    entries = parse_graph_expectations(text)
    assert list(entries) == ["ci"]
    assert entries["ci"].differences(graphs(served)) == []


def test_known_mix_is_rendered_only_while_there_is_a_mix():
    one_release = {"a": "2026jul22"}
    assert render_entry("ci", graphs(one_release), ISSUE) == "ci:\n  tier_0: 2026jul22\n  tier_1: 2026jul22\n"
    # A mix between the tiers counts, as on a target whose tiers each have one release.
    assert "known_mix" in render_entry("ci", graphs(one_release, tier_0="2025sep1"), ISSUE)
    assert "known_mix" not in render_entry("ci", graphs(one_release, tier_0="2025sep1"), None)


@pytest.mark.parametrize(
    "text, message",
    [
        ("", "the file: must be a mapping"),
        ("- ci", "the file: must be a mapping"),
        ("ci:", "ci: must be a mapping"),
        ("ci: {tier_0: 2026jul22}", "needs 'tier_1'"),
        ("ci: {tier_0: 2026jul22, tier_1: 2026jul22, tier_2: 2026jul22}", "unknown key 'tier_2'"),
        ("ci: {tier_0: latest, tier_1: 2026jul22}", "ci.tier_0: 'latest' is not a Babel release"),
        ("ci: {tier_0: 2026feb30, tier_1: 2026jul22}", "not a Babel release"),
        ("ci: {tier_0: null, tier_1: 2026jul22}", "ci.tier_0: None is not a Babel release"),
        ("ci: {tier_0: 2026jul22, tier_1: {except: {2025sep1: [a]}}}", "ci.tier_1.release: None"),
        ("ci: {tier_0: 2026jul22, tier_1: {release: 2026jul22, excpt: {}}}", "unknown key 'excpt'"),
        ("ci: {tier_0: 2026jul22, tier_1: {release: 2026jul22, except: {}}}", "except: must be a mapping"),
        ("ci: {tier_0: 2026jul22, tier_1: {release: 2026jul22, except: {2026jul22: [a]}}}", "tier's own 'release'"),
        ("ci: {tier_0: 2026jul22, tier_1: {release: 2026jul22, except: {2025sep1: a}}}", "must be a list"),
        ("ci: {tier_0: 2026jul22, tier_1: {release: 2026jul22, except: {2025sep1: [no]}}}", "not a graph name"),
        ("ci: {tier_0: 2026jul22, tier_1: {release: 2026jul22, except: {2025sep1: [a, a]}}}", "'a' is listed twice"),
        ("ci: {known_mix: 612, tier_0: 2026jul22, tier_1: 2026jul22}", "ci.known_mix: must be an issue"),
        ("ci: {known_mix: null, tier_0: 2026jul22, tier_1: 2026jul22}", "ci.known_mix: must be an issue"),
        ("ci: {tier_0: 2026jul22, tier_0: 2025sep1, tier_1: 2026jul22}", "duplicate key"),
        ("ci: [", "not valid YAML"),
    ],
)
def test_the_loader_rejects(text, message):
    with pytest.raises(GraphExpectationsError) as e:
        parse_graph_expectations(text)
    assert message in str(e.value)


def test_a_missing_file_is_an_error(tmp_path):
    with pytest.raises(GraphExpectationsError, match="could not be read"):
        load_graph_expectations(tmp_path / "absent.yaml")
