# Test for https://github.com/biothings/NodeNormalizationAPI/issues/65
# With drug_chemical_conflate=true, NodeNorm ES 1.2.0 answers null for a CURIE it
# can normalize if any other clique in its conflated group is one it refuses on
# its own: a duplicate clique leader, which the index holds with a list-valued
# `type` (biothings/NodeNormalizationAPI#62, tested in test_issue_62.py).
# NodeNorm Redis returns the conflated node.
#
# In Babel 2026jul22 three DrugChemical groups contain a duplicate leader, and
# each has an example below. The same CURIEs with drug_chemical_conflate=false
# are the control: they resolve, so the null comes from the conflation.
# count_conflated_nulls.py, beside this file, finds such groups and asks about every
# other CURIE in them: on 2026-12-16 ci answered 470 of 471 with null, and dev none.
#
# An XPASS does not by itself show that the API treats a refused clique
# differently. Loading 2026jul22 again with the fixed loader leaves these groups with
# no such clique, and the null goes away whatever the API does. So does a Babel
# release without duplicate leaders (Babel #1124), which is why NodeNorm ES is asked
# for 2026jul22 by name for as long as it offers it (AGENTS.md, beside this file).
import pytest

from babel_validation.services.service_checks import (
    NotNormalizable,
    babel_release_params,
    get_normalized_node,
    truncated_repr,
)

# The groups below are 2026jul22's. Deployments that only have older releases are skipped.
BABEL_RELEASE = "2026jul22"

# CURIE -> (label, the duplicate leader in its DrugChemical group, the leader of
# another clique in that group). Each CURIE is in one compendium only, per
# reports/duckdb/duplicate_curies.tsv for 2026jul22: one that is also in a clique
# outside the group can be answered with that clique, as DRUGBANK:DB00072 is.
CONFLATED_WITH_DUPLICATE_LEADER = {
    "UNII:P188ANX8CK": ("Trastuzumab", "MESH:C000630669", "CHEMBL.COMPOUND:CHEMBL1201585"),
    "RXCUI:142061": ("immunoglobulin G, human 160 MG/ML Injectable Solution", "MESH:C558471", "RXCUI:204569"),
    "RXCUI:2101279": ("Anavip Injectable Product", "MESH:C585824", "RXCUI:2101275"),
}


def _identifiers(curie, node):
    eqids = node.get("equivalent_identifiers")
    assert isinstance(eqids, list), f"{curie}: equivalent_identifiers is {truncated_repr(eqids)}"
    return [eqid.get("identifier") for eqid in eqids if isinstance(eqid, dict)]


@pytest.mark.parametrize("curie", sorted(CONFLATED_WITH_DUPLICATE_LEADER))
def test_normalizes_with_conflation(request, target_info, curie):
    release = babel_release_params(target_info, BABEL_RELEASE)
    label, duplicate_leader, other_member = CONFLATED_WITH_DUPLICATE_LEADER[curie]
    if target_info["NodeNormBackend"] == "elasticsearch":
        # Only the null is expected: an outage, an HTTP error or a node without the rest of
        # the group fails the test as it would on Redis.
        request.node.add_marker(
            pytest.mark.xfail(
                strict=True,
                raises=NotNormalizable,
                reason="biothings/NodeNormalizationAPI#65: NodeNorm ES returns null for a CURIE conflated with a "
                "duplicate clique leader",
            )
        )
    identifiers = _identifiers(curie, get_normalized_node(target_info, curie, drug_chemical_conflate=True, **release))
    # Without the second CURIE, a backend that ignored drug_chemical_conflate would pass. The
    # duplicate leader itself is not required: leaving it out of the node is what #65 suggests.
    for expected in (curie, other_member):
        assert expected in identifiers, (
            f"{curie} ({label!r}, conflated with the duplicate leader {duplicate_leader}) normalized with "
            f"drug_chemical_conflate=true to a node without {expected}: {truncated_repr(identifiers)}"
        )


@pytest.mark.parametrize("curie", sorted(CONFLATED_WITH_DUPLICATE_LEADER))
def test_normalizes_without_conflation(target_info, curie):
    """Control: the same CURIEs normalize on every backend when they are not conflated."""
    release = babel_release_params(target_info, BABEL_RELEASE)
    identifiers = _identifiers(curie, get_normalized_node(target_info, curie, drug_chemical_conflate=False, **release))
    assert curie in identifiers, f"{curie} normalized to a node without itself: {truncated_repr(identifiers)}"
