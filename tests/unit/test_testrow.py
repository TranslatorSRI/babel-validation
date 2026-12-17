"""Unit tests for reading a Google Sheet row into a TestRow (src/babel_validation/core/testrow.py). No network."""

import os

import pytest

from babel_validation.core.testrow import TestRow, current_source_url
from babel_validation.tools.generate_report import read_targets, validate_source_url

pytestmark = pytest.mark.unit

TARGETS_INI = os.path.join(os.path.dirname(__file__), "..", "targets.ini")


@pytest.mark.parametrize(
    "url, expected",
    [
        (
            "https://github.com/TranslatorSRI/NodeNormalization/issues/85",
            "https://github.com/NCATSTranslator/NodeNormalization/issues/85",
        ),
        (
            "https://github.com/translatorsri/nameresolution/issues/26#issuecomment-1809231866",
            "https://github.com/NCATSTranslator/NameResolution/issues/26#issuecomment-1809231866",
        ),
        (
            "https://github.com/TranslatorSRI/Babel/issues/308",
            "https://github.com/NCATSTranslator/Babel/issues/308",
        ),
        (
            "https://github.com/TranslatorSRI/Babel",
            "https://github.com/NCATSTranslator/Babel",
        ),
    ],
)
def test_old_repo_names_are_rewritten(url, expected):
    assert current_source_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://github.com/NCATSTranslator/Babel/issues/525",
        "https://github.com/TranslatorSRI/babel-validation/issues/1",
        "https://github.com/TranslatorSRI/NodeNormalizationX/issues/1",
        "https://github.com/TranslatorSRI/NodeNormalization.evil/issues/1",
        "https://github.com/TranslatorSRI",
        "http://github.com/TranslatorSRI/Babel/issues/1",
        "https://github.com.evil.example/TranslatorSRI/Babel/issues/1",
        "https://example.org/TranslatorSRI/Babel/issues/1",
        "see https://github.com/TranslatorSRI/Babel/issues/1",
    ],
)
def test_other_urls_are_unchanged(url):
    assert current_source_url(url) == url


def test_sheet_row_source_url_passes_the_allowlist():
    # The point of the rewrite: a row citing an old repo name now gets a link in the
    # dashboard and the end-of-run summary.
    allowlist = read_targets(TARGETS_INI)[1]
    old = "https://github.com/TranslatorSRI/NodeNormalization/issues/85"
    assert validate_source_url(old, allowlist) is None

    row = TestRow.from_data_row({"Source URL": old})
    assert row.SourceURL == ("https://github.com/NCATSTranslator/NodeNormalization/issues/85")
    assert validate_source_url(row.SourceURL, allowlist) == row.SourceURL


def test_biolink_classes_keep_sheet_order_and_repeats():
    # test_label stops at the first class that misses, so a set here made its outcome depend on
    # the hash seed (#193). Enough entries that a set would almost never keep this order.
    classes = [f"biolink:Class{i}" for i in range(20, 0, -1)] + ["biolink:Class5"]
    row = TestRow.from_data_row({"Biolink Classes": "|".join(classes)})
    assert row.BiolinkClasses == classes


@pytest.mark.parametrize("cell,expected", [("", []), (" biolink:Disease | |", ["biolink:Disease"])])
def test_biolink_classes_drop_empty_entries(cell, expected):
    # test_label adds the query without a Biolink class itself, for every row.
    assert TestRow.from_data_row({"Biolink Classes": cell}).BiolinkClasses == expected


def test_prefixes_keep_sheet_order():
    # test_label joins these into only_prefixes/exclude_prefixes, so a set reordered the request
    # from one process to the next (#193).
    prefixes = [f"PREFIX{i}" for i in range(20, 0, -1)] + ["^UMLS"]
    assert TestRow.from_data_row({"Prefixes": "|".join(prefixes)}).Prefixes == prefixes


@pytest.mark.parametrize("cell,expected", [("", []), ("CHEBI|", ["CHEBI"]), ("|^UMLS", ["^UMLS"])])
def test_prefixes_drop_empty_entries(cell, expected):
    # An empty entry used to make test_label send only_prefixes='' for every row.
    assert TestRow.from_data_row({"Prefixes": cell}).Prefixes == expected


@pytest.mark.parametrize(
    "cell,expected",
    [
        ("", []),
        ("NCBITaxon:9606", ["NCBITaxon:9606"]),
        (
            "NCBITaxon:9606|NCBITaxon:10090|NCBITaxon:10116|NCBITaxon:7955",
            ["NCBITaxon:9606", "NCBITaxon:10090", "NCBITaxon:10116", "NCBITaxon:7955"],
        ),
        (" NCBITaxon:9606 | |NCBITaxon:10090|", ["NCBITaxon:9606", "NCBITaxon:10090"]),
    ],
)
def test_only_taxa(cell, expected):
    # test_label sends only_taxa only when this is non-empty.
    assert TestRow.from_data_row({"Only Taxa": cell}).OnlyTaxa == expected


def test_missing_columns_parse_empty():
    row = TestRow.from_data_row({})
    assert row.BiolinkClasses == row.Prefixes == row.OnlyTaxa == []


SHEET_LINK = "https://docs.google.com/spreadsheets/d/ANOTHER_SHEET_ID/edit"
PUBLIC_LINK = "https://github.com/NCATSTranslator/Babel/issues/525#issuecomment-1"


@pytest.mark.parametrize(
    "url",
    [
        SHEET_LINK,
        # In targets.ini's Repositories, but not one of the four TestRow knows about.
        "https://github.com/TranslatorSRI/babel-explorer/issues/ANOTHER_SHEET_ID",
        # Opens github.com/evil/ANOTHER_SHEET_ID in a browser.
        "https://github.com/NCATSTranslator/Babel/../../evil/ANOTHER_SHEET_ID",
        "https://github.com/NCATSTranslator/Babel/issues/1\nANOTHER_SHEET_ID",
    ],
)
def test_repr_and_str_leave_out_other_source_urls(url):
    # Pytest prints a failing test's arguments (test_row = TestRow(...)) and the sheet tests
    # format {test_row} into their messages, both into public Actions logs. The Source URL is
    # free text and could be a link to another sheet, whose ID is its capability (#197).
    row = TestRow.from_data_row({"Source": "An issue", "Source URL": url})
    assert "ANOTHER_SHEET_ID" not in repr(row)
    assert "ANOTHER_SHEET_ID" not in str(row)
    assert "SourceURL=<not shown: not a link into PUBLIC_SOURCE_REPOSITORIES>" in repr(row)
    assert str(row).endswith("from source 'An issue'")


def test_repr_and_str_show_a_public_source_url():
    row = TestRow.from_data_row({"Source": "An issue", "Source URL": PUBLIC_LINK})
    assert row.public_source_url == PUBLIC_LINK
    assert f"SourceURL={PUBLIC_LINK!r}, Notes=''" in repr(row)
    # Bare, so a terminal or the Actions log viewer makes it a link.
    assert str(row).endswith(f"from source 'An issue' ({PUBLIC_LINK})")


def test_repr_of_an_empty_source_url_is_empty():
    row = TestRow.from_data_row({})
    assert row.public_source_url is None
    assert "SourceURL=''" in repr(row)


def test_repr_is_otherwise_the_dataclass_repr():
    row = TestRow.from_data_row({"Category": "\x1b[2J", "Flags": "a", "Source URL": PUBLIC_LINK})
    assert repr(row).startswith("TestRow(Category='\\x1b[2J', ExpectPassInNodeNorm=False, ")
    assert "Flags={'a'}" in repr(row)


def test_public_source_repositories_are_in_targets_ini():
    # TestRow can't read targets.ini, so it has its own list; it must not show a link the
    # dashboard and the end-of-run summary would refuse.
    allowlist = read_targets(TARGETS_INI)[1]
    assert TestRow.PUBLIC_SOURCE_REPOSITORIES <= set(allowlist)


def test_str_escapes_cells():
    row = TestRow.from_data_row({"Category": "\x1b[2J‮evil"})
    assert "\x1b" not in str(row) and "‮" not in str(row)
    assert "'\\x1b[2J\\u202eevil'" in str(row)


@pytest.mark.parametrize(
    "cell, expected",
    [
        # An empty cell asks for no conflation, and says so: drug_chemical_conflate left out of the
        # request is true on NodeNorm Redis's GET and false on NodeNorm ES.
        ("", {"conflate": "false", "drug_chemical_conflate": "false"}),
        ("gene_protein", {"conflate": "true", "drug_chemical_conflate": "false"}),
        ("drug_chemical", {"conflate": "false", "drug_chemical_conflate": "true"}),
        ("gene_protein|drug_chemical", {"conflate": "true", "drug_chemical_conflate": "true"}),
        ("drug_chemical|", {"conflate": "false", "drug_chemical_conflate": "true"}),
    ],
)
def test_nodenorm_conflation_params_always_names_both_conflations(cell, expected):
    assert TestRow.from_data_row({"Conflations": cell}).nodenorm_conflation_params() == expected


def test_nodenorm_conflation_params_rejects_an_unknown_conflation():
    row = TestRow.from_data_row({"Conflations": "drug_chemical|Drug\x1b[31mChemical"})
    with pytest.raises(ValueError) as excinfo:
        row.nodenorm_conflation_params()
    assert "Unknown conflations" in str(excinfo.value)
    assert "\x1b" not in str(excinfo.value)
