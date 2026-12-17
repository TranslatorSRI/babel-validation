import time
import urllib.parse

import pytest
import requests

from babel_validation.core.testrow import TestRow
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
    """
    Test normalization on NodeNorm.

    :param target_info: The target information to test.
    :param test_row: The TestRow to test.
    :param test_category: A function that accepts a category name and
    :return: The number of queries executed.
    """
    count_queries = 0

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
        # Both conflations are always named, so a row means the same thing on NodeNorm Redis and
        # NodeNorm ES, whose defaults differ (TestRow.nodenorm_conflation_params()).
        request = {"curie": [query_id], **test_row.nodenorm_conflation_params()}

        test_summary = f"Queried {query_id} ({preferred_label}) on {nodenorm_url_lookup} with test_row {test_row}"
        response = requests.get(nodenorm_url_lookup, request, timeout=NODENORM_TIMEOUT)
        count_queries += 1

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

    return count_queries


@pytest.mark.parametrize(
    "category_and_expected_times",
    [
        # We expect unit tests to run in less than half a second each query and name.
        {"category": "Unit Tests", "expected_time_per_query": 0.2},
    ],
)
def test_normalization_rates(target_info, category_and_expected_times, repositories_allowlist):
    """
    This is being done in service of https://github.com/TranslatorSRI/NodeNormalization/issues/205

    To ensure that we can handle 20 simultaneous queries within 10 seconds, we will run a set of
    rows from the Google Sheet, and measure the rate at which we process those queries.

    :param target_info: The target_info object (really a config object).
    """

    category = category_and_expected_times["category"]
    rows_to_test = [TestRow.from_data_row(row) for row in _get_gsheet().rows if row.get("Category", "") == category]
    assert len(rows_to_test) > 0, f"Category '{category}' not found in Google Sheet {_get_gsheet()}."

    time_started = time.time_ns()
    count_queries = 0
    for row in rows_to_test:
        count_queries += test_normalization(
            target_info, row, lambda cat: True, lambda name, value: None, repositories_allowlist
        )
    time_ended = time.time_ns()
    time_taken = time_ended - time_started
    time_taken_secs = float(time_taken) / 1e9

    time_per_test_row = time_taken_secs / len(rows_to_test)
    time_per_query = time_taken_secs / count_queries
    print(
        f"NodeNorm took {time_taken_secs:.3f} seconds to process {len(rows_to_test)} test rows "
        + f"({time_per_test_row:.3f} seconds/test row, {time_per_query:.3f} seconds/query) on {target_info}"
    )

    assert len(rows_to_test) > 20, "Categories with fewer than twenty test rows are not likely to be representative."
    assert count_queries > 20, "Categories with fewer than twenty queries are not likely to be representative."

    if "expected_time_per_query" in category_and_expected_times:
        assert time_per_query < category_and_expected_times["expected_time_per_query"]
