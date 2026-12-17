# Test for https://github.com/biothings/NodeNormalizationAPI/issues/40
# The NodeNorm ES loader enumerated the Babel compendia by hand
# (plugins/nodenorm/static.py), and its list had neither Food.txt (new in
# Babel 2026jul22) nor CellLine.txt (present since at least 2025sep1). Any
# identifier whose clique lives only in one of those files comes back null from
# the Elasticsearch-backed NodeNorm while the Redis-backed one resolves it.
#
# #40 is closed because the loader is fixed (biothings/annotation-hub#6), but
# the ES targets serve an index loaded before that, so these stay a strict xfail
# until Babel 2026jul22 is loaded again (AGENTS.md, beside this file).
import pytest

from babel_validation.services.service_checks import (
    NotNormalizable,
    get_normalized_node,
    require_babel_release,
    truncated_repr,
)

# Food.txt first appeared in this release; CLO cell lines resolve on it too. Older
# deployments are skipped. Unlike the tests for #41, #62 and #65, these are not held
# to 2026jul22 with babel_release_params(): a later release resolves these CURIEs only
# if its compendia were loaded, so an XPASS there does show that the loader is fixed.
BABEL_RELEASE = "2026jul22"

# CURIE -> (label, Babel type). Food.txt cliques are DrugBank/UNII/CHEBI-led; the
# UMLS-led "Food" cliques live in umls.txt, which *is* loaded, so they would not
# catch this. CellLine.txt cliques are CLO-led.
CURIES = {
    "DRUGBANK:DB10501": ("Apple", "biolink:Food"),
    "DRUGBANK:DB10542": ("Goat milk", "biolink:Food"),
    "DRUGBANK:DB11158": ("Pectin", "biolink:Food"),
    "UNII:14C97E680P": ("Wheat germ oil", "biolink:Food"),
    "CLO:0003684": ("HeLa cell", "biolink:CellLine"),
    "CLO:0003685": ("HeLa 229 cell", "biolink:CellLine"),
}


def _xfail_on_elasticsearch(request, target_info):
    """Strict xfail on the ES-backed targets until the issue is fixed: once the index
    contains these compendia the XPASS will fail the run, and the marker comes out.

    Only a null answer is expected (``raises=NotNormalizable``), since that is all an unloaded
    compendium produces. An outage, an HTTP error, or the CURIE resolving with the wrong type
    fails the test as it would on Redis."""
    if target_info["NodeNormBackend"] == "elasticsearch":
        request.node.add_marker(
            pytest.mark.xfail(
                strict=True,
                raises=NotNormalizable,
                reason="biothings/NodeNormalizationAPI#40: Food.txt and CellLine.txt are not loaded into NodeNorm ES",
            )
        )


@pytest.mark.parametrize("curie", sorted(CURIES))
def test_compendium_is_loaded(request, target_info, curie):
    require_babel_release(target_info, BABEL_RELEASE)
    _xfail_on_elasticsearch(request, target_info)
    label, expected_type = CURIES[curie]
    node = get_normalized_node(target_info, curie)
    types = node.get("type")
    assert isinstance(types, list) and types and types[0] == expected_type, (
        f"{curie} ({label!r}) should be a {expected_type}, got {truncated_repr(types)}"
    )
