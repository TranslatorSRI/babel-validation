"""Reading Retriever's tier metadata: both tiers' shapes, and the graphs that do not state a release."""

import pytest

from babel_validation.services import service_checks
from babel_validation.services.retriever import (
    KnowledgeGraph,
    RetrieverMetadataError,
    count_releases,
    metadata_url,
    parse_tier,
)
from babel_validation.services.service_checks import get_graphs

pytestmark = pytest.mark.unit

TIER_0 = {
    "@type": "Dataset",
    "name": "translator_kg",
    "version": "1.0.2",
    "dateCreated": "2026-09-28T23:55:52Z",
    "translator:biolinkVersion": "4.4.4",
    "translator:babelVersion": "2026jul22",
    "hasPart": [{"name": "alliance"}],
}


def tier_1_graph(source, babel_version, graph_key="translator:babelVersion"):
    return {
        "release": {
            "source": source,
            "babel_version": babel_version,
            "release_version": "1.0.2",
            "biolink_version": "4.4.4",
            "build_date": "2026-10-04T02:03:17Z",
        },
        "graph": {"name": source, graph_key: babel_version},
    }


TIER_1 = {
    "ctd_20261015_ci_9e0eed3c": tier_1_graph("ctd", "2025sep1"),
    "diseases_20261015_ci_9e0eed3c": tier_1_graph("diseases", "2025sep1", graph_key="babelVersion"),
    "ctkp_20261015_ci_9e0eed3c": tier_1_graph("ctkp", "2026jul22"),
}


def test_tier_0_is_one_graph():
    assert parse_tier(0, TIER_0) == [
        KnowledgeGraph(0, "translator_kg", "2026jul22", "1.0.2", "4.4.4", "2026-09-28T23:55:52Z")
    ]


def test_tier_1_is_a_graph_per_source_whichever_key_its_graph_block_uses():
    graphs = parse_tier(1, TIER_1)
    assert [(g.tier, g.name, g.babel_release) for g in graphs] == [
        (1, "ctd", "2025sep1"),
        (1, "diseases", "2025sep1"),
        (1, "ctkp", "2026jul22"),
    ]
    assert (graphs[0].version, graphs[0].biolink_version) == ("1.0.2", "4.4.4")
    assert graphs[0].build_date == "2026-10-04T02:03:17Z"


@pytest.mark.parametrize("babel_version", [None, "", "latest", "2026feb30", 20260722, ["2026jul22"]])
def test_a_graph_without_a_readable_release_is_kept(babel_version):
    (graph,) = parse_tier(0, {**TIER_0, "translator:babelVersion": babel_version})
    assert graph.babel_version == babel_version
    assert graph.babel_release is None

    graphs = parse_tier(1, {**TIER_1, "new": tier_1_graph("new", babel_version)})
    assert len(graphs) == 4
    assert graphs[-1].babel_release is None


@pytest.mark.parametrize("value", [None, "text", {}, {"release": None}, {"graph": {"babelVersion": "2026jul22"}}])
def test_a_tier_1_graph_with_no_release_block_is_kept_under_its_key(value):
    graph = parse_tier(1, {**TIER_1, "odd_one": value})[-1]
    assert (graph.name, graph.babel_release) == ("odd_one", None)


@pytest.mark.parametrize("tier", [0, 1])
@pytest.mark.parametrize("metadata", [None, [], "text", {}, {"detail": "Tier not yet implemented."}])
def test_metadata_that_describes_no_graphs_is_an_error(tier, metadata):
    with pytest.raises(RetrieverMetadataError):
        parse_tier(tier, metadata)


def test_one_tier_in_the_other_tiers_shape_is_an_error():
    with pytest.raises(RetrieverMetadataError):
        parse_tier(0, TIER_1)
    with pytest.raises(RetrieverMetadataError):
        parse_tier(1, TIER_0)


def test_an_unknown_tier_is_refused():
    with pytest.raises(ValueError, match="tier must be one of"):
        parse_tier(2, TIER_0)


def test_count_releases_puts_the_newest_first_and_the_unreadable_last():
    # By date: as strings, "2026jul22" sorts after "2026aug1".
    versions = ["2025sep1", None, "2026jul22", "2026aug1", "2025sep1"]
    graphs = [KnowledgeGraph(1, f"g{i}", version) for i, version in enumerate(versions)]
    assert list(count_releases(graphs).items()) == [("2026aug1", 1), ("2026jul22", 1), ("2025sep1", 2), (None, 1)]


@pytest.mark.parametrize("base", ["https://r.example", "https://r.example/"])
def test_metadata_url(base):
    assert metadata_url(base, 1) == "https://r.example/metadata/tier_1"


class TestGetGraphs:
    TARGET = {"RetrieverURL": "https://r.example/"}

    def _serve(self, monkeypatch, body):
        monkeypatch.setattr(service_checks, "_fetch_json", lambda url, timeout: body)

    def test_returns_the_tiers_graphs(self, monkeypatch):
        self._serve(monkeypatch, TIER_1)
        assert [graph.name for graph in get_graphs(self.TARGET, 1)] == ["ctd", "diseases", "ctkp"]

    def test_fails_the_test_on_metadata_it_cannot_read_and_escapes_it(self, monkeypatch):
        self._serve(monkeypatch, {"\x1b[31mdetail": "down"})
        with pytest.raises(AssertionError, match="r.example/metadata/tier_1") as e:
            get_graphs(self.TARGET, 1)
        assert "\x1b" not in str(e.value)
