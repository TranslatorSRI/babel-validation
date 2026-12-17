"""Unit tests for the csv-to-babeltests CLI helpers.

These exercise the pure-function parts of the tool — CSV parsing, block
construction, YAML emission, and round-trip parsing through the same regex
+ yaml.safe_load that the GitHub-issue test discovery uses. No network.
"""

import re
from pathlib import Path

import click
import pytest
import requests
import yaml
from click.testing import CliRunner

from babel_validation import parse_babel_tests
from babel_validation.core.testrow import TestStatus
from babel_validation.tools.csv_to_babeltests import (
    BlockEntry,
    build_blocks,
    conflations_option,
    emit_yaml,
    main,
    read_csv,
    read_google_sheet,
    validate_blocks,
)

# Path to the committed CSV fixture used by the data-asset tests.
FIXTURE_CSV = Path(__file__).parent / "csv_to_babeltests_fixture.csv"


pytestmark = pytest.mark.unit


# Same regex as src/babel_validation/sources/github/github_issues_test_cases.py
GITHUB_YAML_PATTERN = re.compile(r"```yaml\s+babel_tests:\s+.*?\s+```", re.DOTALL)


def _parse_emitted(yaml_text: str) -> dict:
    """Run emit_yaml() output through the GitHub-issue parser path."""
    match = GITHUB_YAML_PATTERN.search(yaml_text)
    assert match is not None, f"emitted YAML didn't match the issue regex:\n{yaml_text}"
    return yaml.safe_load(match.group(0).removeprefix("```yaml").removesuffix("```"))


# --- read_csv --------------------------------------------------------------


def test_read_csv_basic(tmp_path: Path):
    p = tmp_path / "in.csv"
    p.write_text("CURIE,Label\nCHEBI:15365,aspirin\nMONDO:1,asthma\n", encoding="utf-8")
    rows = read_csv(p)
    assert rows == [
        {"CURIE": "CHEBI:15365", "Label": "aspirin"},
        {"CURIE": "MONDO:1", "Label": "asthma"},
    ]


def test_read_csv_strips_bom(tmp_path: Path):
    p = tmp_path / "in.csv"
    p.write_bytes("﻿CURIE,Label\nCHEBI:1,foo\n".encode())
    rows = read_csv(p)
    assert rows[0]["CURIE"] == "CHEBI:1"


def test_read_csv_handles_quoted_field_with_comma(tmp_path: Path):
    p = tmp_path / "in.csv"
    p.write_text('CURIE,"Long, Name"\nCHEBI:1,"foo, bar"\n', encoding="utf-8")
    rows = read_csv(p)
    assert rows[0] == {"CURIE": "CHEBI:1", "Long, Name": "foo, bar"}


# --- build_blocks ----------------------------------------------------------

ROWS = [
    {"OutputID": "CHEBI:15365", "Label": "aspirin", "Type": "biolink:SmallMolecule", "Equiv": "PUBCHEM.COMPOUND:1"},
    {"OutputID": "MONDO:0005015", "Label": "diabetes", "Type": "biolink:Disease", "Equiv": ""},
    {"OutputID": "", "Label": "missing", "Type": "", "Equiv": ""},
    {
        "OutputID": "CHEBI:15365",
        "Label": "aspirin",
        "Type": "biolink:SmallMolecule",
        "Equiv": "PUBCHEM.COMPOUND:1",
    },  # dup
]


def test_build_blocks_haslabel_only():
    blocks, warnings = build_blocks(
        ROWS,
        curie_column="OutputID",
        label_column="Label",
        type_column=None,
        equivalent_curie_column=None,
        emit_resolves=False,
        dedupe=False,
        skip_empty=True,
    )
    assert set(blocks) == {"HasLabel"}
    assert [e.param_set for e in blocks["HasLabel"]] == [
        ["CHEBI:15365", "aspirin"],
        ["MONDO:0005015", "diabetes"],
        ["CHEBI:15365", "aspirin"],  # dup kept (dedupe=False)
    ]
    # row 4 (offset 2 → row index 4) was empty CURIE.
    assert any("row 4" in w and "OutputID" in w for w in warnings)


def test_build_blocks_dedupe_drops_duplicate_param_sets():
    blocks, _ = build_blocks(
        ROWS,
        curie_column="OutputID",
        label_column="Label",
        type_column=None,
        equivalent_curie_column=None,
        emit_resolves=False,
        dedupe=True,
        skip_empty=True,
    )
    assert [e.param_set for e in blocks["HasLabel"]] == [
        ["CHEBI:15365", "aspirin"],
        ["MONDO:0005015", "diabetes"],
    ]


def test_build_blocks_multiple_assertions():
    blocks, _ = build_blocks(
        ROWS,
        curie_column="OutputID",
        label_column="Label",
        type_column="Type",
        equivalent_curie_column="Equiv",
        emit_resolves=True,
        dedupe=True,
        skip_empty=True,
    )
    # All four assertion blocks should be present.
    assert set(blocks) == {"HasLabel", "ResolvesWithType", "ResolvesWith", "Resolves"}
    # ResolvesWithType places the Biolink type first.
    rwt = [e.param_set for e in blocks["ResolvesWithType"]]
    assert rwt == [
        ["biolink:SmallMolecule", "CHEBI:15365"],
        ["biolink:Disease", "MONDO:0005015"],
    ]
    # ResolvesWith only fires when Equiv is non-empty.
    rw = [e.param_set for e in blocks["ResolvesWith"]]
    assert rw == [["CHEBI:15365", "PUBCHEM.COMPOUND:1"]]


def test_build_blocks_row_indices_match_spreadsheet_rows():
    """row_idx should be 1-based with the header at row 1 — matches spreadsheet UIs."""
    blocks, _ = build_blocks(
        ROWS,
        curie_column="OutputID",
        label_column="Label",
        type_column=None,
        equivalent_curie_column=None,
        emit_resolves=False,
        dedupe=False,
        skip_empty=True,
    )
    indices = [e.row_idx for e in blocks["HasLabel"]]
    # ROWS[0] → row 2, ROWS[1] → row 3, ROWS[3] → row 5 (ROWS[2] was empty).
    assert indices == [2, 3, 5]


# --- emit_yaml -------------------------------------------------------------


def test_emit_yaml_round_trips_through_github_parser():
    blocks = {
        "HasLabel": [
            BlockEntry(2, ["CHEBI:15365", "aspirin"]),
            BlockEntry(3, ["MONDO:0005015", "type 2 diabetes mellitus"]),
        ],
        "ResolvesWithType": [
            BlockEntry(2, ["biolink:SmallMolecule", "CHEBI:15365"]),
        ],
    }
    out = emit_yaml(blocks, fence=True, header=None)
    parsed = _parse_emitted(out)
    assert list(parsed["babel_tests"].keys()) == ["HasLabel", "ResolvesWithType"]
    assert parsed["babel_tests"]["HasLabel"] == [
        ["CHEBI:15365", "aspirin"],
        ["MONDO:0005015", "type 2 diabetes mellitus"],
    ]
    assert parsed["babel_tests"]["ResolvesWithType"] == [
        ["biolink:SmallMolecule", "CHEBI:15365"],
    ]


def test_emit_yaml_with_special_characters():
    """Labels with apostrophes, commas, brackets must round-trip."""
    blocks = {
        "HasLabel": [
            BlockEntry(2, ["DRUGBANK:DB00001", "Adenosine 5'-phosphosulfate"]),
            BlockEntry(3, ["CHEBI:1", "foo, bar [baz]"]),
            BlockEntry(4, ["CHEBI:2", ""]),  # empty label edge case
        ],
    }
    out = emit_yaml(blocks)
    parsed = _parse_emitted(out)
    assert parsed["babel_tests"]["HasLabel"] == [
        ["DRUGBANK:DB00001", "Adenosine 5'-phosphosulfate"],
        ["CHEBI:1", "foo, bar [baz]"],
        ["CHEBI:2", ""],
    ]


def test_emit_yaml_no_fence():
    blocks = {"Resolves": [BlockEntry(2, ["CHEBI:15365"])]}
    out = emit_yaml(blocks, fence=False)
    assert "```" not in out
    assert "babel_tests:" in out
    # Without the fence the GitHub parser regex shouldn't find a match.
    assert GITHUB_YAML_PATTERN.search(out) is None


def test_emit_yaml_with_header_comment():
    blocks = {"Resolves": [BlockEntry(2, ["CHEBI:15365"])]}
    out = emit_yaml(blocks, header="from data/test-assets.csv")
    assert out.startswith("# from data/test-assets.csv\n")
    # Header doesn't break the round-trip.
    parsed = _parse_emitted(out)
    # Single-element param_sets are emitted as bare strings (matching the
    # convention in assertions/nodenorm.py); the GitHub parser later wraps
    # them back into [["CHEBI:15365"]].
    assert parsed["babel_tests"]["Resolves"] == ["CHEBI:15365"]


def test_emit_yaml_single_element_param_sets_emit_as_bare_strings():
    """Single-element param_sets should match the existing YAML examples in
    assertions/nodenorm.py — bare strings, not single-item flow lists."""
    blocks = {"Resolves": [BlockEntry(2, ["CHEBI:15365"]), BlockEntry(3, ["MONDO:1"])]}
    out = emit_yaml(blocks, fence=False)
    # Bare-string form, not single-element flow lists.
    assert "- CHEBI:15365" in out
    assert "- [CHEBI:15365]" not in out


# --- assertion-name compatibility with ASSERTION_HANDLERS ------------------


def test_emitted_assertion_names_match_handler_registry():
    """The names build_blocks emits must each resolve in ASSERTION_HANDLERS."""
    from babel_validation.assertions import ASSERTION_HANDLERS

    blocks, _ = build_blocks(
        ROWS,
        curie_column="OutputID",
        label_column="Label",
        type_column="Type",
        equivalent_curie_column="Equiv",
        emit_resolves=True,
        dedupe=True,
        skip_empty=True,
    )
    for assertion in blocks:
        assert assertion.lower() in ASSERTION_HANDLERS, f"build_blocks emitted unknown assertion name {assertion!r}"


# --- validate_blocks -------------------------------------------------------


class RecordingNodeNorm:
    """A NodeNorm stand-in that resolves every CURIE to itself and records what it was sent."""

    def __init__(self):
        self.requested: list[str] = []

    def normalize_curies(self, curies, **params):
        self.requested.extend(curies)
        return {c: {"id": {"identifier": c, "label": "x"}, "type": ["biolink:NamedThing"]} for c in curies}

    def normalize_curie(self, curie, **params):
        return self.normalize_curies([curie])[curie]


def test_validate_blocks_never_sends_a_bad_cell_to_nodenorm():
    """The pre-warm batch filters as test_with_nodenorm() does: a blank or malformed cell
    gets a failure, and is never posted to NodeNorm."""
    blocks = {
        "Resolves": [
            BlockEntry(row_idx=2, param_set=["CHEBI:15365"]),
            BlockEntry(row_idx=3, param_set=[""]),
            BlockEntry(row_idx=4, param_set=["not a curie"]),
        ],
    }
    nodenorm = RecordingNodeNorm()
    results = validate_blocks(blocks, nodenorm)

    assert set(nodenorm.requested) == {"CHEBI:15365"}
    assert [(r.row_idx, r.status) for r in results] == [
        (2, TestStatus.Passed),
        (3, TestStatus.Failed),
        (4, TestStatus.Failed),
    ]


def test_validate_blocks_reports_a_cell_the_issue_parser_would_refuse():
    blocks = {"Resolves": [BlockEntry(2, ["CHEBI:15365"]), BlockEntry(3, ["CHEBI=15365"])]}
    nodenorm = RecordingNodeNorm()
    results = validate_blocks(blocks, nodenorm)
    assert [(r.row_idx, r.status) for r in results] == [(2, TestStatus.Passed), (3, TestStatus.Failed)]
    assert "would be refused" in results[1].messages[0]
    assert set(nodenorm.requested) == {"CHEBI:15365"}


# --- --conflations-column ---------------------------------------------------


@pytest.mark.parametrize(
    "cell, option",
    [
        ("", "conflations=none"),
        (" none ", "conflations=none"),
        ("gene_protein", "conflations=GeneProtein"),
        ("drug_chemical", "conflations=DrugChemical"),
        ("DrugChemical", "conflations=DrugChemical"),
        # Both is what a BabelTest runs with when it names none.
        ("gene_protein|drug_chemical", None),
        ("DrugChemical + GeneProtein", None),
    ],
)
def test_conflations_option(cell, option):
    assert conflations_option(cell) == option


def _with_conflations(*cells, **options):
    rows = [{"CURIE": "CHEBI:1", "Equiv": "CHEBI:2", "Conflations": cell} for cell in cells]
    arguments = {"label_column": None, "type_column": None, "emit_resolves": True, "dedupe": True, "skip_empty": True}
    return build_blocks(rows, curie_column="CURIE", equivalent_curie_column="Equiv", **(arguments | options))


def test_each_row_runs_with_its_own_conflations_and_the_issue_parser_reads_them():
    blocks, _ = _with_conflations("", "gene_protein|drug_chemical", "", conflations_column="Conflations")
    [with_equivalent, resolves] = parse_babel_tests(emit_yaml(blocks))
    # The third row repeats the first; the second asks a different question, so it is not a duplicate.
    assert with_equivalent.param_sets == [["CHEBI:1", "CHEBI:2", "conflations=none"], ["CHEBI:1", "CHEBI:2"]]
    assert resolves.param_sets == [["CHEBI:1", "conflations=none"], ["CHEBI:1"]]


def test_without_the_column_nothing_is_said_about_conflations():
    blocks, _ = _with_conflations("gene_protein")
    assert [e.param_set for e in blocks["ResolvesWith"]] == [["CHEBI:1", "CHEBI:2"]]


def test_an_unknown_conflation_names_its_row():
    with pytest.raises(click.ClickException, match="row 3: unknown conflations 'drug_protein'"):
        _with_conflations("", "drug_protein", conflations_column="Conflations")


def test_main_takes_the_conflations_column(tmp_path):
    path = tmp_path / "in.csv"
    path.write_text("CURIE,Conflations\nCHEBI:1,drug_chemical\n")
    result = CliRunner().invoke(main, [str(path), "--curie-column", "CURIE", "--conflations-column", "Conflations"])
    assert result.exit_code == 0, result.output
    [resolves] = parse_babel_tests(result.output)
    assert resolves.param_sets == [["CHEBI:1", "conflations=DrugChemical"]]
    result = CliRunner().invoke(main, [str(path), "--curie-column", "CURIE", "--conflations-column", "Missing"])
    assert result.exit_code == 1 and "--conflations-column 'Missing' not found" in result.output


# --- CSV data-asset tests (csv_to_babeltests_fixture.csv, next to this file) ---
# Add tricky cases to that file; these tests exercise the full pipeline from
# CSV → build_blocks → emit_yaml → yaml.safe_load without hitting the network.


def test_fixture_csv_exists():
    assert FIXTURE_CSV.is_file(), f"Fixture CSV not found: {FIXTURE_CSV}"


def test_fixture_csv_labels_round_trip():
    """All non-empty Label values survive the full CSV → YAML → parse cycle."""
    rows = read_csv(FIXTURE_CSV)
    blocks, warnings = build_blocks(
        rows,
        curie_column="OutputID",
        label_column="Label",
        type_column=None,
        equivalent_curie_column=None,
        emit_resolves=False,
        dedupe=False,
        skip_empty=True,
    )
    assert "HasLabel" in blocks

    out = emit_yaml(blocks, fence=True)
    parsed = _parse_emitted(out)
    label_pairs = parsed["babel_tests"]["HasLabel"]

    # Every row with a non-empty OutputID and non-empty Label must appear.
    expected = [
        (r["OutputID"].strip(), r["Label"].strip()) for r in rows if r["OutputID"].strip() and r["Label"].strip()
    ]
    actual = [(p[0], p[1]) for p in label_pairs]
    assert actual == expected, "Label round-trip mismatch"


def test_fixture_csv_tricky_labels():
    """Labels that contain commas, apostrophes, and brackets must survive intact."""
    rows = read_csv(FIXTURE_CSV)
    blocks, _ = build_blocks(
        rows,
        curie_column="OutputID",
        label_column="Label",
        type_column=None,
        equivalent_curie_column=None,
        emit_resolves=False,
        dedupe=False,
        skip_empty=True,
    )
    out = emit_yaml(blocks, fence=True)
    parsed = _parse_emitted(out)
    pairs = {p[0]: p[1] for p in parsed["babel_tests"]["HasLabel"]}

    assert pairs["CHEBI:27732"] == "caffeine, anhydrous"  # comma
    assert pairs["DRUGBANK:DB00001"] == "Adenosine 5'-phosphosulfate"  # apostrophe
    assert pairs["CHEBI:1"] == "foo [bar] (baz)"  # brackets + parens


def test_fixture_csv_empty_curie_produces_warning():
    """A row with an empty OutputID must be skipped and produce a warning."""
    rows = read_csv(FIXTURE_CSV)
    _, warnings = build_blocks(
        rows,
        curie_column="OutputID",
        label_column="Label",
        type_column=None,
        equivalent_curie_column=None,
        emit_resolves=False,
        dedupe=False,
        skip_empty=True,
    )
    assert any("empty" in w and "OutputID" in w for w in warnings), (
        f"Expected a warning about empty OutputID; got: {warnings}"
    )


def test_fixture_csv_dedupe_removes_duplicate_row():
    """The fixture has one exact duplicate row; --dedupe should drop it."""
    rows = read_csv(FIXTURE_CSV)
    blocks_keep, _ = build_blocks(
        rows,
        curie_column="OutputID",
        label_column="Label",
        type_column=None,
        equivalent_curie_column=None,
        emit_resolves=False,
        dedupe=False,
        skip_empty=True,
    )
    blocks_dedup, _ = build_blocks(
        rows,
        curie_column="OutputID",
        label_column="Label",
        type_column=None,
        equivalent_curie_column=None,
        emit_resolves=False,
        dedupe=True,
        skip_empty=True,
    )
    # With dedupe=True there should be exactly one fewer HasLabel entry.
    assert len(blocks_dedup["HasLabel"]) == len(blocks_keep["HasLabel"]) - 1


def test_fixture_csv_skip_empty_type_suppresses_resolveswithtype():
    """Rows with an empty Type column must not produce ResolvesWithType entries."""
    rows = read_csv(FIXTURE_CSV)
    blocks, _ = build_blocks(
        rows,
        curie_column="OutputID",
        label_column=None,
        type_column="Type",
        equivalent_curie_column=None,
        emit_resolves=False,
        dedupe=False,
        skip_empty=True,
    )
    rwt_curies = [e.param_set[1] for e in blocks.get("ResolvesWithType", [])]
    # CHEBI:17968 has no Type value in the fixture; it must not appear.
    assert "CHEBI:17968" not in rwt_curies


def test_fixture_csv_passes_the_issue_parser():
    """What the tool emits is accepted by the parser the issue tests use, which is stricter
    than yaml.safe_load: no aliases, and every param must be a string."""
    from babel_validation.sources.github.github_issues_test_cases import GitHubIssuesTestCases
    from tests.github_issues.unit._helpers import _mock_issue

    rows = read_csv(FIXTURE_CSV)
    blocks, _ = build_blocks(
        rows,
        curie_column="OutputID",
        label_column="Label",
        type_column="Type",
        equivalent_curie_column="Equiv",
        emit_resolves=True,
        dedupe=False,
        skip_empty=True,
    )
    parser = GitHubIssuesTestCases("unit-test-dummy-token", ["test-org/test-repo"])
    parsed = parser.get_test_issues_from_issue(_mock_issue(emit_yaml(blocks, fence=True)))

    assert {t.assertion: t.param_sets for t in parsed} == {
        assertion: [e.param_set for e in entries] for assertion, entries in blocks.items()
    }


# --- --from-google-sheet ----------------------------------------------------

SHEET_URL = "https://docs.google.com/spreadsheets/d/SECRET-SHEET-ID/export?format=csv&gid=0"


class FakeSheetResponse:
    def __init__(self, status_code=200, content_type="text/csv", text="OutputID,Label\nCHEBI:15365,aspirin\n"):
        self.status_code = status_code
        self.reason = "Not Found" if status_code == 404 else "OK"
        self.headers = {"Content-Type": content_type}
        self.content = text.encode("utf-8")
        self.url = SHEET_URL

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(
                f"{self.status_code} Client Error: {self.reason} for url: {self.url}", response=self
            )


def test_read_google_sheet_parses_the_export(monkeypatch):
    calls = []

    def fake_get(url, **kwargs):
        calls.append(kwargs)
        return FakeSheetResponse()

    monkeypatch.setattr(requests, "get", fake_get)
    assert read_google_sheet(SHEET_URL) == [{"OutputID": "CHEBI:15365", "Label": "aspirin"}]
    assert calls[0].get("timeout"), "the download must not be able to hang forever"


@pytest.mark.parametrize(
    "failure",
    [
        lambda url, **kw: FakeSheetResponse(status_code=404),
        lambda url, **kw: (_ for _ in ()).throw(requests.ConnectionError(f"Max retries exceeded with url: {url}")),
    ],
)
def test_read_google_sheet_never_repeats_the_url(monkeypatch, failure):
    """The export URL holds the sheet's ID, which is the capability to read it, and a
    requests exception's message repeats the URL."""
    monkeypatch.setattr(requests, "get", failure)
    with pytest.raises(click.ClickException) as excinfo:
        read_google_sheet(SHEET_URL)
    assert "SECRET-SHEET-ID" not in excinfo.value.message
    assert excinfo.value.__cause__ is None and excinfo.value.__suppress_context__


def test_read_google_sheet_rejects_a_sign_in_page(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda url, **kw: FakeSheetResponse(content_type="text/html; charset=utf-8"))
    with pytest.raises(click.ClickException, match="other than CSV"):
        read_google_sheet(SHEET_URL)


@pytest.mark.parametrize(
    "args",
    [
        ["--curie-column", "OutputID"],
        [str(FIXTURE_CSV), "--from-google-sheet", SHEET_URL, "--curie-column", "OutputID"],
    ],
)
def test_main_needs_exactly_one_input(args):
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 2
    assert "exactly one of INPUT_CSV or --from-google-sheet" in result.output
