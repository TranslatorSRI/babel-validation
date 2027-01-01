"""Offline tests for tools/babel_build.py: answering as NodeNorm would from a Babel build's own files."""

import gzip
import json

import pytest

from babel_validation.services.nodenorm import ConflatedNodeNorm
from babel_validation.tools import babel_build
from babel_validation.tools.babel_build import BuildNodeNorm, NotExtracted, ancestors_in, extract

pytestmark = pytest.mark.unit

ANCESTORS = {"biolink:Gene": ["biolink:Gene", "biolink:NamedThing"], "biolink:Protein": ["biolink:Protein", "biolink:NamedThing"]}  # fmt: skip


def _clique(biolink_type, *identifiers, **extra):
    listed = [{"i": curie, "l": label} if label else {"i": curie} for curie, label in identifiers]
    return {"type": biolink_type, "ic": None, "identifiers": listed} | extra


GENE = _clique("biolink:Gene", ("NCBIGene:1", "GENE1"), ("HGNC:5", None))
PROTEIN = _clique("biolink:Protein", ("UniProtKB:P1", "protein one"), ("PR:P1", None))
OTHER_PROTEIN = _clique("biolink:Protein", ("UniProtKB:P2", "protein two"))
UNRELATED = _clique("biolink:Protein", ("UniProtKB:P9", "unrelated"))


@pytest.fixture
def build(tmp_path):
    """A build restored from backup: compressed or not, and with a directory repeated, as an archive may leave it."""
    compendia = tmp_path / "compendia" / "compendia"
    compendia.mkdir(parents=True)
    with gzip.open(compendia / "Protein.txt.gz", "wt") as file:
        file.writelines(json.dumps(clique) + "\n" for clique in (UNRELATED, PROTEIN, OTHER_PROTEIN))
    (compendia / "Gene.txt").write_text(json.dumps(GENE))  # with no newline at the end
    (tmp_path / "conflation").mkdir()
    (tmp_path / "conflation" / "GeneProtein.txt").write_text(
        '["NCBIGene:7", "UniProtKB:P9"]\n["NCBIGene:1", "UniProtKB:P1", "UniProtKB:P2", "UniProtKB:GONE"]\n'
    )
    return tmp_path


def _service(build, *curies):
    extracted = extract(build, set(curies))
    return BuildNodeNorm(extracted | {"release": "2022dec2", "ancestors": ANCESTORS})


def _ask(service, curie, *conflations):
    return ConflatedNodeNorm(service, conflations).normalize_curie(curie)


def test_only_the_wanted_cliques_are_extracted(build):
    extracted = extract(build, {"HGNC:5"})
    # The proteins are not asked for, but answering with conflation needs them.
    assert [c["identifiers"][0]["i"] for c in extracted["cliques"]] == ["NCBIGene:1", "UniProtKB:P1", "UniProtKB:P2"]
    assert extracted["looked_for"] == ["HGNC:5"]
    assert set(extracted["conflations"]) == {"GeneProtein"} and len(extracted["conflations"]["GeneProtein"]) == 1


def test_a_clique_past_the_first_block_of_a_file_is_found(build, monkeypatch):
    monkeypatch.setattr(babel_build, "BLOCK_BYTES", 10)
    assert len(extract(build, {"UniProtKB:P2"})["cliques"]) == 3


def test_a_curie_is_found_whatever_its_case_and_only_whole(build):
    assert _ask(_service(build, "hgnc:5"), "hgnc:5")["id"]["identifier"] == "NCBIGene:1"
    assert _ask(_service(build, "UniProtKB:P"), "UniProtKB:P") is None
    # A label that is spelled like an identifier is not one.
    assert _ask(_service(build, "GENE1"), "GENE1") is None


def test_an_unfinished_download_is_an_error(build):
    path = build / "compendia" / "compendia" / "Protein.txt.gz"
    path.write_bytes(path.read_bytes()[:-20])
    with pytest.raises(EOFError):
        extract(build, {"UniProtKB:P1"})


@pytest.mark.parametrize("missing", ["compendia", "conflation"])
def test_a_build_without_its_files_is_an_error(build, missing):
    for path in list((build / missing).rglob("*.txt*")):
        path.unlink()
    with pytest.raises(SystemExit, match=missing):
        extract(build, {"HGNC:5"})


def test_a_build_still_being_copied_is_an_error(build):
    (build / "compendia" / "compendia" / ".Drug.txt.gz.LL5BbTq5ve").touch()  # as rsync names one
    with pytest.raises(SystemExit, match="still being copied"):
        extract(build, {"HGNC:5"})


def test_a_compendium_that_is_only_there_in_parts_is_an_error(build):
    compendia = build / "compendia" / "compendia"
    (compendia / "Gene.txt.00").touch()  # Babel splits its largest files and keeps the whole one too
    assert extract(build, {"HGNC:5"})["cliques"]
    (compendia / "Drug.txt.00.gz").touch()
    with pytest.raises(SystemExit, match="Drug.txt"):
        extract(build, {"HGNC:5"})


def test_without_conflation_a_curie_has_its_own_clique(build):
    node = _ask(_service(build, "PR:P1"), "PR:P1")
    assert node["id"] == {"identifier": "UniProtKB:P1", "label": "protein one"}
    assert [i["identifier"] for i in node["equivalent_identifiers"]] == ["UniProtKB:P1", "PR:P1"]
    assert node["type"] == ANCESTORS["biolink:Protein"]


def test_conflation_joins_cliques_in_the_order_the_build_gives(build):
    node = _ask(_service(build, "PR:P1"), "PR:P1", "GeneProtein", "DrugChemical")
    assert node["id"] == {"identifier": "NCBIGene:1", "label": "GENE1"}
    found = [i["identifier"] for i in node["equivalent_identifiers"]]
    assert found == ["NCBIGene:1", "HGNC:5", "UniProtKB:P1", "PR:P1", "UniProtKB:P2"]
    assert node["type"] == ["biolink:Gene", "biolink:NamedThing", "biolink:Protein"]


def test_a_conflation_that_is_off_or_that_the_build_lacks_changes_nothing(build):
    assert _ask(_service(build, "PR:P1"), "PR:P1", "DrugChemical")["id"]["identifier"] == "UniProtKB:P1"


def test_a_curie_nobody_looked_for_is_not_reported_as_missing_from_babel(build):
    service = _service(build, "HGNC:5", "X:1")
    assert _ask(service, "X:1") is None
    with pytest.raises(NotExtracted):
        _ask(service, "X:2")
    with pytest.raises(NotExtracted):
        service.normalize_curies(["X:1", "X:2"], conflate=False, drug_chemical_conflate=False)


@pytest.mark.parametrize(
    "clique, expected",
    [
        # Babel's own choice, in the builds that record one.
        (_clique("biolink:Disease", ("A:1", "first"), preferred_name="chosen"), "chosen"),
        (_clique("biolink:Disease", ("A:1", None), ("A:2", "second"), preferred_name=""), "second"),
        # Otherwise as NodeNorm chooses: a chemical's by prefix, and a short one if there is one.
        (_clique("biolink:Drug", ("PUBCHEM.COMPOUND:1", "pub"), ("CHEBI:1", "chebi")), "chebi"),
        (_clique("biolink:Disease", ("A:1", "a very long name indeed"), ("A:2", "short")), "short"),
        (_clique("biolink:Disease", ("A:1", "a very long name indeed")), "a very long name indeed"),
        (_clique("biolink:Disease", ("A:1", "CHEMBL25"), ("A:2", "aspirin")), "aspirin"),
        (_clique("biolink:Disease", ("A:1", None)), None),
    ],
)
def test_a_cliques_label(clique, expected):
    ancestors = {"biolink:Drug": ["biolink:Drug", "biolink:ChemicalEntity"], "biolink:Disease": ["biolink:Disease"]}
    curie = clique["identifiers"][0]["i"]
    built = {"release": "r", "looked_for": [curie], "cliques": [clique], "conflations": {}, "ancestors": ancestors}
    assert _ask(BuildNodeNorm(built), curie)["id"].get("label") == expected


def test_a_curie_in_two_cliques_is_read_each_way():
    cliques = [_clique("biolink:Drug", ("A:1", None), ("B:1", None)), _clique("biolink:Protein", ("B:1", None))]
    built = {"release": "r", "looked_for": ["A:1", "B:1"], "cliques": cliques, "conflations": {}, "ancestors": {}}
    service = BuildNodeNorm(built)
    assert len(service.readings(["A:1"])) == 1
    readings = service.readings(["A:1", "b:1"])
    assert [_ask(reading, "B:1")["type"] for reading in readings] == [["biolink:Drug"], ["biolink:Protein"]]
    assert {_ask(reading, "A:1")["id"]["identifier"] for reading in readings} == {"A:1"}


def test_ancestors_include_mixins_and_leave_out_entity():
    model = {
        "classes": {
            "entity": None,
            "named thing": {"is_a": "entity"},
            "gene product mixin": {"mixin": True},
            "transcript": {"is_a": "named thing"},
            "RNA product": {"is_a": "transcript", "mixins": ["gene product mixin"]},
        }
    }
    found = ancestors_in(model, "biolink:RNAProduct")
    assert found[0] == "biolink:RNAProduct"
    assert set(found[1:]) == {"biolink:Transcript", "biolink:NamedThing", "biolink:GeneProductMixin"}
    # A type that the model has since dropped still has itself.
    assert ancestors_in(model, "biolink:Retired") == ["biolink:Retired"]
