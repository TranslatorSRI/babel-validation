"""Which Babel release Translator's knowledge graphs were built on, as each Retriever reports it.

A graph that is only behind the release NodeNorm serves fails nothing here: graphs are rebuilt
weeks or months after a Babel release, so that is the usual state, and the dashboard shows it.
What fails is graphs on more than one release at once, because then one node can have a different
name and different equivalent identifiers depending on which graph it came from, and a deployment
that is not what tests/retriever_graphs.yaml says it is.
"""

from pathlib import Path

import pytest

from babel_validation.core.graph_expectations import (
    GRAPH_EXPECTATIONS_FILE,
    load_graph_expectations,
    render_entry,
)
from babel_validation.services.retriever import TIERS, count_releases
from babel_validation.services.service_checks import get_graphs, truncated_repr

# The most graphs to name in a message.
MAX_LISTED = 50


class MixedBabelReleases(AssertionError):
    """A target's graphs are on more than one Babel release. Nothing else raises this, so it is all
    that a known_mix excuses: an outage or an unreadable release still fails."""


def fetch_graphs(target_info):
    """Every graph in every tier, failing if any does not say which Babel release it was built on."""
    graphs = [graph for tier in TIERS for graph in get_graphs(target_info, tier)]
    unreadable = [
        f"Tier {graph.tier} {truncated_repr(graph.name)}: {truncated_repr(graph.babel_version)}"
        for graph in graphs
        if graph.babel_release is None
    ]
    assert not unreadable, (
        f"{target_info['RetrieverURL']} serves {len(unreadable)} graphs that do not say which Babel release "
        f"they were built on:\n{_listing(unreadable)}"
    )
    return graphs


@pytest.fixture(autouse=True)
def _skip_without_a_retriever(target_info):
    if not target_info.get("RetrieverURL"):
        pytest.skip(f"{target_info.name} has no RetrieverURL in targets.ini")


@pytest.fixture
def expected_graphs(target_info):
    expectations = load_graph_expectations(Path(__file__).parent.parent / "retriever_graphs.yaml")
    assert target_info.name in expectations, (
        f"{target_info.name} has a RetrieverURL but no entry in {GRAPH_EXPECTATIONS_FILE}: add one."
    )
    return expectations[target_info.name]


def _listing(lines):
    more = [f"... and {len(lines) - MAX_LISTED} more"] if len(lines) > MAX_LISTED else []
    return "\n".join(f"  - {line}" for line in lines[:MAX_LISTED] + more)


def test_every_graph_names_its_babel_release(target_info):
    # The two tests below need this too, since a graph left out of either could be the one that
    # is different. On its own, it says that nothing but the metadata is wrong.
    fetch_graphs(target_info)


def test_graphs_are_on_the_expected_babel_releases(target_info, expected_graphs):
    graphs = fetch_graphs(target_info)
    differences = expected_graphs.differences(graphs)
    assert not differences, (
        f"{target_info['RetrieverURL']} does not serve what {GRAPH_EXPECTATIONS_FILE} says:\n"
        + _listing(differences)
        + "\nIf this is a deployment you can account for, replace the entry with:\n\n"
        + render_entry(target_info.name, graphs, expected_graphs.known_mix)
    )


def test_graphs_are_all_on_one_babel_release(request, target_info, expected_graphs):
    if expected_graphs.known_mix:
        request.applymarker(
            pytest.mark.xfail(
                strict=True,
                raises=MixedBabelReleases,
                reason=f"{expected_graphs.known_mix}: graphs on more than one Babel release. If this passes, the "
                f"mix is gone: delete {target_info.name}'s known_mix from {GRAPH_EXPECTATIONS_FILE}.",
            )
        )
    graphs = fetch_graphs(target_info)
    if len(count_releases(graphs)) > 1:
        tiers = [
            f"Tier {tier}: "
            + ", ".join(
                f"{count} on {release}"
                for release, count in count_releases(g for g in graphs if g.tier == tier).items()
            )
            for tier in TIERS
        ]
        raise MixedBabelReleases(
            f"{target_info['RetrieverURL']} serves graphs on more than one Babel release:\n" + _listing(tiers)
        )
