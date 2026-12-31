"""Unit tests for finding identifiers' names in Babel's downloads. Every file and name here is made up."""

import pytest

from babel_validation.tools.babel_names import find_names

pytestmark = pytest.mark.unit


def _atom(cui, source, code, name, tty="PT", restriction="0", suppress="N", language="ENG", preferred="P|PF|Y"):
    """A line of MRCONSO.RRF, whose columns UMLS documents in its reference manual (NBK9685, table 3)."""
    status, form, is_preferred = preferred.split("|")
    fields = [cui, language, status, "L1", form, "S1", is_preferred, "A1", "", "", "", source, tty, code, name]
    return "|".join([*fields, restriction, suppress, "", ""])


@pytest.fixture
def downloads(tmp_path):
    files = {
        "DOID/labels": "DOID:1\tegg allergy\nDOID:11\tother\n",
        "MESH/labels": "MESH:D1\tAging\nMESH:A01\tA01\n",
        "common/ubergraph/labels": "DOID:1\tfrom ubergraph\nNCIT:C1\ta regimen\n",
        "UMLS/MRCONSO.RRF": "",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf8")
    return tmp_path


def _names(downloads, curies, atoms=(), reports=""):
    (downloads / "UMLS/MRCONSO.RRF").write_text("".join(f"{atom}\n" for atom in atoms), encoding="utf8")
    return {curie: found["name"] for curie, found in find_names(downloads, set(curies), reports).items()}


def test_a_vocabularys_own_labels_come_before_ubergraphs(downloads):
    found = find_names(downloads, {"DOID:1", "NCIT:C1", "DOID:404"}, "")
    assert found == {
        "DOID:1": {"name": "egg allergy", "source": "DOID/labels"},
        "NCIT:C1": {"name": "a regimen", "source": "common/ubergraph/labels"},
    }


def test_an_identifier_is_found_whatever_its_case_and_kept_as_asked(downloads):
    assert _names(downloads, ["mesh:d1"]) == {"mesh:d1": "Aging"}


def test_an_identifier_repeated_as_its_label_is_not_a_name(downloads):
    assert _names(downloads, ["MESH:A01"]) == {}


@pytest.mark.parametrize(
    "atoms, expected",
    [
        ([_atom("C1", "RXNORM", "7", "tylenol", tty="SY"), _atom("C1", "RXNORM", "7", "Tylenol", tty="BN")], "Tylenol"),
        ([_atom("C1", "RXNORM", "7", "Old", tty="BN", suppress="O"), _atom("C1", "RXNORM", "7", "New", tty="SY")], "New"),
        ([_atom("C1", "RXNORM", "7", "Old", tty="BN", suppress="O")], "Old"),
        ([_atom("C1", "RXNORM", "7", "Nom", language="FRE")], None),
        ([_atom("C1", "MDR", "7", "Another vocabulary's 7")], None),
        ([_atom("C1", "RXNORM", "77", "Another drug")], None),
    ],
)  # fmt: skip
def test_a_name_from_a_vocabulary_in_umls(downloads, atoms, expected):
    assert _names(downloads, ["RXCUI:7"], atoms).get("RXCUI:7") == expected


def test_a_umls_concept_has_its_preferred_name(downloads):
    atoms = [
        _atom("C0000001", "X", "1", "A synonym", preferred="S|PF|Y"),
        _atom("C0000001", "X", "2", "THE NAME", preferred="P|VC|Y"),
        _atom("C0000001", "X", "3", "The name", tty="SY"),
    ]
    assert _names(downloads, ["UMLS:C0000001"], atoms) == {"UMLS:C0000001": "The name"}


@pytest.mark.parametrize(
    "reports, expected",
    [
        ("", None),
        ("[basal insulin](https://example.org/C0000001)", "Basal insulin"),
        ("about basal insulin\nand C0000001", None),  # the report does not say that they are the same
        ("basal insulin C00000019", None),
        ("basal insulins C0000001", None),
    ],
)
def test_a_name_under_licence_is_taken_only_from_a_report_that_gives_it(downloads, reports, expected):
    atoms = [_atom("C0000001", "SNOMEDCT_US", "1", "Basal insulin", restriction="9", suppress="O")]
    assert _names(downloads, ["UMLS:C0000001"], atoms, reports).get("UMLS:C0000001") == expected


def test_a_free_name_is_used_when_the_preferred_one_is_under_licence(downloads):
    atoms = [
        _atom("C0000001", "MDR", "1", "Licensed", restriction="3"),
        _atom("C0000001", "MSH", "2", "Free", preferred="S|PF|N"),
    ]
    assert _names(downloads, ["UMLS:C0000001"], atoms) == {"UMLS:C0000001": "Free"}


@pytest.mark.parametrize("missing", ["common/ubergraph/labels", "UMLS/MRCONSO.RRF"])
def test_a_missing_file_is_an_error_not_an_identifier_without_a_name(downloads, missing):
    (downloads / missing).unlink()
    with pytest.raises(SystemExit, match=missing):
        find_names(downloads, {"DOID:1"}, "")
