import urllib.parse

import pytest
import requests

from babel_validation.sources.google_sheets.google_sheet_test_cases import GoogleSheetTestCases
from babel_validation.tools.generate_report import validate_source_url
from tests._pytest_helpers import deselected_by_markexpr, repo_expectations

# A stalled NodeNorm would otherwise hold each ID until pytest's --timeout.
NODENORM_TIMEOUT = 30

# The Google Sheet is downloaded lazily in pytest_generate_tests so that runs
# which deselect these tests (e.g. `pytest -m unit`) never hit the network.
_gsheet = None


def _get_gsheet() -> GoogleSheetTestCases:
    global _gsheet
    if _gsheet is None:
        _gsheet = GoogleSheetTestCases()
    return _gsheet


def pytest_generate_tests(metafunc):
    if "test_row" not in metafunc.fixturenames:
        return
    if deselected_by_markexpr(metafunc):
        metafunc.parametrize("test_row", [])
        return
    metafunc.parametrize(
        "test_row",
        _get_gsheet().test_rows(
            "test_nodenorm_from_gsheet.test_row",
            test_nodenorm=True,
            test_nameres=False,
            expectations=repo_expectations(),
        ),
    )


def test_normalization(target_info, test_row, test_category, record_property, repositories_allowlist):
    nodenorm_url = target_info["NodeNormURL"]

    # Structured metadata for the dashboard report (--report-jsonl); forwarded
    # to the controller by xdist as user_properties.
    record_property("category", test_row.Category)
    record_property("source", test_row.Source)
    # Only an allowlisted Source URL is recorded or printed: the cell is free text and could link
    # to another Google Sheet, and the raw records and messages reach public logs and artifacts (#197).
    source_url = validate_source_url(test_row.SourceURL, repositories_allowlist)
    record_property("source_url", source_url)
    record_property("query_id", test_row.QueryID)
    record_property("query_label", test_row.QueryLabel)
    # Not shown in the report: release_triage uses it to propose an expectations.yaml entry for
    # a row that has neither of the two above.
    record_property("preferred_id", test_row.PreferredID)

    category = test_row.Category
    if not test_category(category):
        pytest.skip(f"Skipping category {category} because of the category filter.")

    preferred_label = test_row.PreferredLabel

    expected_id = test_row.PreferredID
    # Query in sheet order, dropping repeats (dict.fromkeys keeps the first): with a set, which ID's
    # failure message a row reported depended on the hash seed (#193).
    query_ids = list(dict.fromkeys([test_row.QueryID, test_row.PreferredID, *test_row.AdditionalIDs]))

    # Test these IDs against NodeNorm
    for query_id in query_ids:
        if not query_id:
            continue

        nodenorm_url_lookup = urllib.parse.urljoin(nodenorm_url, "get_normalized_nodes")
        request = {"curie": [query_id], "conflate": "false"}
        if test_row.Conflations:
            leftover_conflations = set(test_row.Conflations)
            if "" in leftover_conflations:
                leftover_conflations.remove("")
            if "gene_protein" in test_row.Conflations:
                request["conflate"] = "true"
                leftover_conflations.remove("gene_protein")
            if "drug_chemical" in test_row.Conflations:
                request["drug_chemical_conflate"] = "true"
                leftover_conflations.remove("drug_chemical")
            assert leftover_conflations == set(), f"Unknown conflations in for {test_row}: {leftover_conflations}"

        test_summary = f"Queried {query_id} ({preferred_label}) on {nodenorm_url_lookup} with test_row {test_row}"
        response = requests.get(nodenorm_url_lookup, request, timeout=NODENORM_TIMEOUT)

        assert response.ok, f"Could not send request {request} to GET {nodenorm_url_lookup}: {response}"
        results = response.json()

        assert query_id in results, f"{test_summary} but no result returned for {query_id} in results: {results}"
        result = results[query_id]

        if not result:
            if "negative" in test_row.Flags:
                assert not result, f"{test_summary} not found in NodeNorm as expected."
            else:
                assert result, f"{test_summary} but NodeNorm could not normalize {query_id} and returned null"
            # Can't do later tests without results, so skip them.
            continue

        assert "id" in result, f"{test_summary} but no 'id' in result: {result}"

        # Test preferred identifier
        assert result["id"]["identifier"] == expected_id, (
            f"{test_summary} but normalized to {result['id']['identifier']} ({result['id']['label']}), not expected "
            f"identifier {expected_id}."
        )

        # Test preferred label
        if preferred_label:
            assert result["id"]["label"].lower() == preferred_label.lower(), (
                f"{test_summary} but preferred label is {result['id']['label']}, not expected label {preferred_label}."
            )

        # Test Biolink types
        biolink_types = result["type"]
        for biolink_type in test_row.BiolinkClasses:
            if not biolink_type:
                continue
            elif biolink_type.startswith("!"):
                biolink_type = biolink_type[1:]
                assert biolink_type not in set(biolink_types), (
                    f"{test_summary} excluded biolink type {biolink_type} found in types: {biolink_types}"
                )
            else:
                assert biolink_type in set(biolink_types), (
                    f"{test_summary} biolink type {biolink_type} not found in types: {biolink_types}"
                )
