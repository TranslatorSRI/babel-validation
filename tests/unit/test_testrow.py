"""TestRow.from_data_row keeps the sheet's order for the fields the sheet tests loop over."""
import os

import pytest

from src.babel_validation.core.testrow import TestRow
from src.babel_validation.tools.generate_report import read_targets

pytestmark = pytest.mark.unit


def test_biolink_classes_keep_sheet_order_and_repeats():
    # test_label stops at the first class that misses, so a set here made its outcome depend on
    # the hash seed (#193). Enough entries that a set would almost never keep this order.
    classes = [f"biolink:Class{i}" for i in range(20, 0, -1)] + ["biolink:Class5"]
    row = TestRow.from_data_row({"Biolink Classes": "|".join(classes)})
    assert row.BiolinkClasses == classes


def test_empty_biolink_classes_cell_is_one_empty_entry():
    # An empty cell is what makes test_label query without a Biolink class.
    assert TestRow.from_data_row({}).BiolinkClasses == [""]


def test_prefixes_keep_sheet_order():
    # test_label joins these into only_prefixes/exclude_prefixes, so a set reordered the request
    # from one process to the next (#193).
    prefixes = [f"PREFIX{i}" for i in range(20, 0, -1)] + ["^UMLS"]
    assert TestRow.from_data_row({"Prefixes": "|".join(prefixes)}).Prefixes == prefixes


@pytest.mark.parametrize("cell,expected", [("", []), ("CHEBI|", ["CHEBI"]), ("|^UMLS", ["^UMLS"])])
def test_prefixes_drop_empty_entries(cell, expected):
    # An empty entry used to make test_label send only_prefixes='' for every row.
    assert TestRow.from_data_row({"Prefixes": cell}).Prefixes == expected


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
    targets_ini = os.path.join(os.path.dirname(__file__), "..", "targets.ini")
    allowlist = read_targets(targets_ini)[1]
    assert TestRow.PUBLIC_SOURCE_REPOSITORIES <= set(allowlist)


def test_str_escapes_cells():
    row = TestRow.from_data_row({"Category": "\x1b[2J‮evil"})
    assert "\x1b" not in str(row) and "‮" not in str(row)
    assert "'\\x1b[2J\\u202eevil'" in str(row)
