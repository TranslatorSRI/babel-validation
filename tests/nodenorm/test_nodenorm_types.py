#
# Tests for the NodeNorm API Biolink types.
# These aren't covered in the GSheet tests, because those mostly check whether the first (most specific) Biolink type
# is correct. These tests are intended to cover whether all the Biolink types are correct, for both normal entries
# and conflated entries.
#
# Babel gives each clique one Biolink type; NodeNorm adds that type's ancestors at query time, from
# the Biolink Model release the deployment loads (bmt's get_ancestors(), in both the Redis and the
# Elasticsearch NodeNorm). So the lists below follow the Biolink Model, not the Babel release: the
# Elasticsearch NodeNorm, asked for the Babel 2025sep1 index it still holds (with `babel_version` in
# the request), returns them too: same Biolink v4.4.3, older Babel data, same types. They are what
# every target returned on Biolink v4.4.3 (checked 2026-12-15), and differ from what earlier releases
# gave in three ways:
#   1. Biolink v4.3.1 made `biolink:OntologyClass` a mixin of `biolink:MolecularEntity` and
#      `biolink:DiseaseOrPhenotypicFeature`, so it follows the second type for MESH:D014867 and
#      NCIT:C34373. `biolink:ChemicalEntity` has no such mixin, so UNII:K16AIQ8CTM lacks it unless
#      DrugChemical conflation appends it.
#   2. Biolink v4.4.0 made `biolink:GeneOrGeneProductOrGeneFamily` a mixin of `biolink:Gene`, so it
#      follows `biolink:GeneOrGeneProduct` on gene cliques.
#   3. Because of (1), `biolink:OntologyClass` comes with MESH:D014867's own types rather than being
#      appended by DrugChemical conflation, so its position moves.
# The order is asserted as well as the membership; check_biolink_types() says which of the two differs.
# Every test skips a target whose NodeNorm loads a Biolink Model older than v4.4.0.
#

import urllib.parse

import requests

from babel_validation.services.service_checks import require_biolink_model, truncated_repr

# The first Biolink Model release whose ancestors the expectations below describe.
MINIMUM_BIOLINK_MODEL = "4.4.0"


def check_biolink_types(target_info, expected, conflate, drug_chemical_conflate, allowed_individual_types):
    """
    Query get_normalized_nodes for every CURIE in `expected` and compare the returned Biolink types.

    Skips a target loading a Biolink Model older than MINIMUM_BIOLINK_MODEL. Every mismatch across
    every CURIE is collected and reported in a single assertion, so that one bad clique doesn't hide
    the others. `allowed_individual_types` is called with the types actually returned for the clique
    and should return the set of types each equivalent identifier may have. Everything NodeNorm
    returned goes into the message through truncated_repr(), because it is untrusted text.
    """
    require_biolink_model(target_info, MINIMUM_BIOLINK_MODEL)

    url = urllib.parse.urljoin(target_info["NodeNormURL"], "get_normalized_nodes")
    response = requests.post(
        url,
        json={
            "curies": list(expected.keys()),
            "conflate": conflate,
            "drug_chemical_conflate": drug_chemical_conflate,
            "individual_types": True,
        },
    )
    assert response.ok, f"POST {url} returned HTTP {response.status_code}: {truncated_repr(response.text)}"
    results = response.json()
    assert isinstance(results, dict), f"{url} did not return a JSON object: {truncated_repr(results)}"

    errors = []
    for curie, expected_types in expected.items():
        result = results.get(curie)
        if result is None:
            errors.append(f"{curie}: no result returned")
            continue

        # A node of the wrong shape is one more difference to report, not an exception: raising
        # would lose what was found for every other CURIE. Everything below assumes these checks.
        if not isinstance(result, dict):
            errors.append(f"{curie}: result is not a JSON object: {truncated_repr(result)}")
            continue
        actual_types = result.get("type")
        if not (isinstance(actual_types, list) and actual_types and all(isinstance(t, str) for t in actual_types)):
            errors.append(f"{curie}: 'type' is not a non-empty list of strings: {truncated_repr(actual_types)}")
            continue

        if actual_types != expected_types:
            missing = [t for t in expected_types if t not in actual_types]
            extra = [t for t in actual_types if t not in expected_types]
            reordered = not missing and not extra
            errors.append(
                f"{curie}: Biolink types differ ({'reordered only' if reordered else 'membership differs'})\n"
                f"  expected: {expected_types}\n"
                f"  actual:   {truncated_repr(actual_types)}\n"
                f"  missing from actual: {missing}\n"
                f"  unexpected in actual: {truncated_repr(extra)}"
            )

        equivalents = result.get("equivalent_identifiers")
        if not isinstance(equivalents, list):
            errors.append(f"{curie}: 'equivalent_identifiers' is not a list: {truncated_repr(equivalents)}")
            continue
        allowed = allowed_individual_types(actual_types)
        for eq in equivalents:
            if not isinstance(eq, dict):
                errors.append(f"{curie}: equivalent identifier {truncated_repr(eq)} is not a JSON object")
                continue
            # A missing or non-string type can't be in `allowed`, a set of strings; checking for str
            # first keeps an unhashable list from raising in the membership test.
            if not isinstance(eq.get("type"), str) or eq["type"] not in allowed:
                errors.append(
                    f"{curie}: equivalent identifier {truncated_repr(eq.get('identifier'))} has type "
                    f"{truncated_repr(eq.get('type'))}, expected one of {truncated_repr(sorted(allowed))}"
                )

    assert not errors, f"{len(errors)} difference(s) found:\n\n" + "\n\n".join(errors)


def test_unconflated_biolink_types(target_info):
    """
    Check a few Biolink types without conflation turned on.
    """
    curies_and_expected_results = {
        "MESH:D014867": [
            "biolink:SmallMolecule",
            "biolink:MolecularEntity",
            "biolink:OntologyClass",
            "biolink:ChemicalEntity",
            "biolink:PhysicalEssence",
            "biolink:ChemicalOrDrugOrTreatment",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
        ],
        "NCIT:C34373": [
            "biolink:Disease",
            "biolink:DiseaseOrPhenotypicFeature",
            "biolink:OntologyClass",
            "biolink:BiologicalEntity",
            "biolink:ThingWithTaxon",
            "biolink:NamedThing",
        ],
        "NCBIGene:22059": [
            "biolink:Gene",
            "biolink:GeneOrGeneProduct",
            "biolink:GeneOrGeneProductOrGeneFamily",
            "biolink:GenomicEntity",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:PhysicalEssence",
            "biolink:OntologyClass",
            "biolink:BiologicalEntity",
            "biolink:ThingWithTaxon",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
            "biolink:MacromolecularMachineMixin",
        ],
        "UNII:K16AIQ8CTM": [
            "biolink:ChemicalEntity",
            "biolink:PhysicalEssence",
            "biolink:ChemicalOrDrugOrTreatment",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
        ],
        "PR:Q9Y6J0": [
            "biolink:Protein",
            "biolink:GeneProductMixin",
            "biolink:Polypeptide",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
            "biolink:BiologicalEntity",
            "biolink:ThingWithTaxon",
            "biolink:NamedThing",
            "biolink:GeneOrGeneProduct",
            "biolink:MacromolecularMachineMixin",
        ],
        "GO:0003990": [
            "biolink:MolecularActivity",
            "biolink:Occurrent",
            "biolink:OntologyClass",
            "biolink:BiologicalProcessOrActivity",
            "biolink:BiologicalEntity",
            "biolink:ThingWithTaxon",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
        ],
    }

    # Without conflation, every individual type should be identical to the first Biolink type.
    check_biolink_types(
        target_info,
        curies_and_expected_results,
        conflate=False,
        drug_chemical_conflate=False,
        allowed_individual_types=lambda actual_types: {actual_types[0]},
    )


def test_geneprotein_conflated_biolink_types(target_info):
    """
    Check a few Biolink types with GeneProtein conflation turned on.
    """
    curies_and_expected_results = {
        "NCBIGene:22059": [
            "biolink:Gene",
            "biolink:GeneOrGeneProduct",
            "biolink:GeneOrGeneProductOrGeneFamily",
            "biolink:GenomicEntity",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:PhysicalEssence",
            "biolink:OntologyClass",
            "biolink:BiologicalEntity",
            "biolink:ThingWithTaxon",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
            "biolink:MacromolecularMachineMixin",
            "biolink:Protein",
            "biolink:GeneProductMixin",
            "biolink:Polypeptide",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
        ],
        "PR:Q9Y6J0": [
            "biolink:Gene",
            "biolink:GeneOrGeneProduct",
            "biolink:GeneOrGeneProductOrGeneFamily",
            "biolink:GenomicEntity",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:PhysicalEssence",
            "biolink:OntologyClass",
            "biolink:BiologicalEntity",
            "biolink:ThingWithTaxon",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
            "biolink:MacromolecularMachineMixin",
            "biolink:Protein",
            "biolink:GeneProductMixin",
            "biolink:Polypeptide",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
        ],
    }

    # With GeneProtein conflation, every individual type should be either 'biolink:Gene' or 'biolink:Protein'.
    check_biolink_types(
        target_info,
        curies_and_expected_results,
        conflate=True,
        drug_chemical_conflate=False,
        allowed_individual_types=lambda actual_types: {"biolink:Gene", "biolink:Protein"},
    )


def test_drugchemical_conflated_biolink_types(target_info):
    """
    Check a few Biolink types with DrugChemical conflation turned on.
    """
    curies_and_expected_results = {
        "MESH:D014867": [
            "biolink:SmallMolecule",
            "biolink:MolecularEntity",
            "biolink:OntologyClass",
            "biolink:ChemicalEntity",
            "biolink:PhysicalEssence",
            "biolink:ChemicalOrDrugOrTreatment",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
            "biolink:Drug",
            "biolink:MolecularMixture",
            "biolink:ChemicalMixture",
        ],
        "UNII:K16AIQ8CTM": [
            "biolink:ChemicalEntity",
            "biolink:PhysicalEssence",
            "biolink:ChemicalOrDrugOrTreatment",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
            "biolink:Drug",
            "biolink:OntologyClass",
            "biolink:MolecularMixture",
            "biolink:ChemicalMixture",
        ],
    }

    # With DrugChemical conflation, every individual type should be one of the chemical types.
    check_biolink_types(
        target_info,
        curies_and_expected_results,
        conflate=False,
        drug_chemical_conflate=True,
        allowed_individual_types=lambda actual_types: {
            "biolink:Drug",
            "biolink:SmallMolecule",
            "biolink:ChemicalEntity",
        },
    )


def test_fully_conflated_biolink_types(target_info):
    """
    Check a few Biolink types with conflation fully turned on.
    """
    curies_and_expected_results = {
        "MESH:D014867": [
            "biolink:SmallMolecule",
            "biolink:MolecularEntity",
            "biolink:OntologyClass",
            "biolink:ChemicalEntity",
            "biolink:PhysicalEssence",
            "biolink:ChemicalOrDrugOrTreatment",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
            "biolink:Drug",
            "biolink:MolecularMixture",
            "biolink:ChemicalMixture",
        ],
        "NCIT:C34373": [
            "biolink:Disease",
            "biolink:DiseaseOrPhenotypicFeature",
            "biolink:OntologyClass",
            "biolink:BiologicalEntity",
            "biolink:ThingWithTaxon",
            "biolink:NamedThing",
        ],
        "NCBIGene:22059": [
            "biolink:Gene",
            "biolink:GeneOrGeneProduct",
            "biolink:GeneOrGeneProductOrGeneFamily",
            "biolink:GenomicEntity",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:PhysicalEssence",
            "biolink:OntologyClass",
            "biolink:BiologicalEntity",
            "biolink:ThingWithTaxon",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
            "biolink:MacromolecularMachineMixin",
            "biolink:Protein",
            "biolink:GeneProductMixin",
            "biolink:Polypeptide",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
        ],
        "UNII:K16AIQ8CTM": [
            "biolink:ChemicalEntity",
            "biolink:PhysicalEssence",
            "biolink:ChemicalOrDrugOrTreatment",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
            "biolink:Drug",
            "biolink:OntologyClass",
            "biolink:MolecularMixture",
            "biolink:ChemicalMixture",
        ],
        "PR:Q9Y6J0": [
            "biolink:Gene",
            "biolink:GeneOrGeneProduct",
            "biolink:GeneOrGeneProductOrGeneFamily",
            "biolink:GenomicEntity",
            "biolink:ChemicalEntityOrGeneOrGeneProduct",
            "biolink:PhysicalEssence",
            "biolink:OntologyClass",
            "biolink:BiologicalEntity",
            "biolink:ThingWithTaxon",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
            "biolink:MacromolecularMachineMixin",
            "biolink:Protein",
            "biolink:GeneProductMixin",
            "biolink:Polypeptide",
            "biolink:ChemicalEntityOrProteinOrPolypeptide",
        ],
        "GO:0003990": [
            "biolink:MolecularActivity",
            "biolink:Occurrent",
            "biolink:OntologyClass",
            "biolink:BiologicalProcessOrActivity",
            "biolink:BiologicalEntity",
            "biolink:ThingWithTaxon",
            "biolink:NamedThing",
            "biolink:PhysicalEssenceOrOccurrent",
        ],
    }

    # With full conflation, every individual type should be one of the Biolink types for the overall clique.
    check_biolink_types(
        target_info,
        curies_and_expected_results,
        conflate=True,
        drug_chemical_conflate=True,
        allowed_individual_types=set,
    )
