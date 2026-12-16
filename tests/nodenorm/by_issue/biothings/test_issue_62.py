# Test for https://github.com/biothings/NodeNormalizationAPI/issues/62
# Babel emits some CURIEs as the clique leader in two compendia (Babel #276,
# #308). NodeNorm ES 1.2.0 answers every such CURIE with null, as if it did not
# know the identifier; NodeNorm Redis serves one of the two cliques. Of a random
# 400 of the 7,571 duplicate leaders in Babel 2026jul22, ES on ci returned null
# for all 400 and Redis returned a clique for all 400 (2026-12-02).
# sample_duplicate_leaders.py, beside this file, measures that again.
#
# The null is NodeNorm ES refusing a document with both cliques' types merged
# (biothings/NodeNormalizationAPI#46), which is how an index loaded before the
# fix for #41 stores them. Loading Babel 2026jul22 again should end it. Before
# 1.2.0, ES returned the merged types; test_issue_41.py tests that the types are
# well-formed. This file tests only that the CURIE normalizes at all.
import pytest

from babel_validation.services.service_checks import (
    NotNormalizable,
    babel_release_params,
    get_normalized_node,
    truncated_repr,
)

# The duplicate leaders below are 2026jul22's; each release rearranges them, and
# Babel #1124 stops a CURIE leading two cliques from the release after it. So
# NodeNorm ES is asked for 2026jul22 by name: an XPASS on a later release, which
# can still happen once a target retires 2026jul22, does not show that it handles
# a duplicate leader (AGENTS.md, beside this file).
BABEL_RELEASE = "2026jul22"

# CURIE -> the compendia it leads a clique in, per
# reports/duckdb/duplicate_clique_leaders.tsv for 2026jul22.
DUPLICATE_LEADERS = {
    "MESH:C469385": ("ChemicalEntity", "Protein"),
    "MESH:D008551": ("AnatomicalEntity", "Disease"),
    "ENSEMBL:YMR209C": ("Gene", "Protein"),
}

# A MeSH protein that leads a clique in Protein.txt only: positive control.
SINGLE_LEADER = "MESH:C088986"


@pytest.mark.parametrize("curie", sorted(DUPLICATE_LEADERS))
def test_duplicate_leader_normalizes(request, target_info, curie):
    release = babel_release_params(target_info, BABEL_RELEASE)
    if target_info["NodeNormBackend"] == "elasticsearch":
        # Only the null is expected: an outage, an HTTP error or a node of the wrong shape
        # fails the test as it would on Redis.
        request.node.add_marker(
            pytest.mark.xfail(
                strict=True,
                raises=NotNormalizable,
                reason="biothings/NodeNormalizationAPI#62: NodeNorm ES returns null for a duplicate clique leader",
            )
        )
    node = get_normalized_node(target_info, curie, **release)
    identifier = node.get("id", {}).get("identifier") if isinstance(node.get("id"), dict) else None
    assert isinstance(identifier, str) and identifier, (
        f"{curie} (a leader in {' and '.join(DUPLICATE_LEADERS[curie])}) normalized to a node with no "
        f"identifier: {truncated_repr(node)}"
    )


def test_single_leader_normalizes(target_info):
    """Positive control: a CURIE that leads one clique normalizes on every backend."""
    release = babel_release_params(target_info, BABEL_RELEASE)
    node = get_normalized_node(target_info, SINGLE_LEADER, **release)
    assert node.get("id", {}).get("identifier") == SINGLE_LEADER, truncated_repr(node)
