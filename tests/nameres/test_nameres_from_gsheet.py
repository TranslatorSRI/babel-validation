import time
import urllib.parse

import pytest
import requests

from babel_validation.core.testrow import TestRow
from babel_validation.sources.google_sheets.google_sheet_test_cases import GoogleSheetTestCases
from babel_validation.tools.generate_report import validate_source_url
from tests._pytest_helpers import deselected_by_markexpr, repo_expectations

# Configuration options
NAMERES_TIMEOUT = 10  # If we don't get a response in 10 seconds, that's a fail.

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
            "test_nameres_from_gsheet.test_label",
            test_nodenorm=False,
            test_nameres=True,
            expectations=repo_expectations(),
        ),
    )


def test_label(target_info, test_row, test_category, record_property, repositories_allowlist):
    """
    :param target_info: The target_info object (really a config object).
    :param test_row: A test row to be tested.
    :param test_category: A function that can be called with a category name to determine whether or not a particular
        category should be tested.
    :return: The number of queries generated.
    """

    nameres_url = target_info["NameResURL"]
    limit = target_info["NameResLimit"]
    nameres_xfail_if_in_top = int(target_info["NameResXFailIfInTop"])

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

    source_info = f"{test_row.Source!r} ({source_url or 'no allowlisted Source URL'})"

    # Look each label up with no Biolink class as well, after the row's own classes. A new list,
    # because the same TestRow is shared by every target's test.
    biolink_classes = [*test_row.BiolinkClasses, ""]

    # Query in sheet order, dropping repeats (dict.fromkeys keeps the first). The loop stops at the
    # first label that misses, xfailing or failing by how far down the expected CURIE is, so a
    # set's per-process iteration order made the outcome depend on the hash seed (#193).
    expected_id = test_row.PreferredID
    query_labels = list(
        dict.fromkeys(
            label.strip() for label in [test_row.QueryLabel, test_row.PreferredLabel, *test_row.AdditionalLabels]
        )
    )

    # Test these labels against NameRes
    count_tested_labels = 0
    for label in query_labels:
        if not label:
            continue

        for biolink_class in biolink_classes:
            biolink_class_exclude = ""
            if biolink_class.startswith("!"):
                biolink_class_exclude = biolink_class[1:]
                biolink_class = ""

            # Only turn on autocomplete if the autocomplete flag is on.
            autocomplete_flag = "false"
            if "autocomplete" in test_row.Flags:
                autocomplete_flag = "true"

            nameres_url_lookup = urllib.parse.urljoin(nameres_url, "lookup")
            request = {
                "string": label,
                "autocomplete": autocomplete_flag,
                "biolink_type": [biolink_class],
                "limit": limit,
            }
            if test_row.Prefixes:
                only_prefixes = []
                exclude_prefixes = []
                for prefix in test_row.Prefixes:
                    if prefix.startswith("^"):
                        # Strip again: "^ HP" or a lone "^" would otherwise send " HP" or "".
                        prefix = prefix[1:].strip()
                        if prefix:
                            exclude_prefixes.append(prefix)
                    else:
                        only_prefixes.append(prefix)
                if only_prefixes:
                    request["only_prefixes"] = "|".join(only_prefixes)
                if exclude_prefixes:
                    request["exclude_prefixes"] = "|".join(exclude_prefixes)
            if test_row.OnlyTaxa:
                request["only_taxa"] = "|".join(test_row.OnlyTaxa)

            test_summary = f"querying {nameres_url_lookup} with label '{label}' and biolink_type {biolink_class}"
            # Name the filters too, or a failing filtered row reads like a plain label search.
            for param in ("only_prefixes", "exclude_prefixes", "only_taxa"):
                if param in request:
                    test_summary += f", {param} {request[param]!r}"
            if not test_row.PreferredID:
                pytest.xfail(f"Test {test_summary} cannot be tested without a preferred ID, skipping.")

            response = requests.get(nameres_url_lookup, params=request, timeout=NAMERES_TIMEOUT)
            count_tested_labels += 1

            assert response.ok, f"Could not send request {request} to GET {nameres_url_lookup}: {response}"
            results = response.json()

            # All curies
            all_curies = list(map(lambda r: r["curie"], results))

            # Check for negative results
            if "negative" in test_row.Flags:
                if not results:
                    assert not results, f"Negative test {test_summary} successful: no results found."
                    continue

                if expected_id in all_curies:
                    expected_index = all_curies.index(expected_id)
                    assert expected_id not in all_curies, (
                        f"Negative test {test_summary} found expected CURIE {expected_id} in top {limit} results: {results[expected_index]}"
                    )
                else:
                    assert expected_id not in all_curies, (
                        f"Negative test {test_summary} did not find expected ID {expected_id} in top {limit} results."
                    )

                continue

            # There are three possible responses:
            if not results:
                # 1. We got back no results.
                pytest.fail(f"No results for {test_summary} from {source_info}: {request}")
            elif expected_id == "":
                pytest.fail(f"No expected CURIE for {test_summary} from {source_info}: best result is {results[0]}")
            elif results[0]["curie"] == expected_id:
                top_result = results[0]
                assert top_result["curie"] == expected_id, (
                    f"{test_summary} returned expected ID {expected_id} as top result"
                )

                # Test the preferred label if there is one.
                if test_row.PreferredLabel:
                    assert top_result["label"].lower() == test_row.PreferredLabel.lower(), (
                        f"{test_summary} returned preferred "
                        + f"label {top_result['label']} instead of {test_row.PreferredLabel}."
                    )

                # Additionally, test the biolink_class_exclude field if there is one.
                if biolink_class_exclude:
                    assert biolink_class_exclude not in top_result["types"], (
                        f"Biolink types for {top_result['curie']} are {top_result['types']}, which includes {biolink_class_exclude} which should be excluded."
                    )

            elif expected_id in all_curies:
                expected_index = all_curies.index(expected_id)

                fail_message = (
                    f"{test_summary} returns {results[0]['curie']} ('{results[0]['label']}') as the "
                    f"top result, but {expected_id} is at {expected_index} index."
                )
                if expected_index <= nameres_xfail_if_in_top:
                    pytest.xfail(fail_message)
                else:
                    pytest.fail(fail_message)
            else:
                pytest.fail(f"{test_summary} but expected result {expected_id} not found: {results}")

    if count_tested_labels == 0:
        pytest.fail(f"No labels were tested for test row: {test_row}")

    # count_tested_labels goes up by one for every request sent.
    return count_tested_labels


@pytest.mark.parametrize(
    "category_and_expected_times",
    [
        # We expect unit tests to run in less than half a second each query and name.
        {"category": "Unit Tests", "expected_time_per_query": 0.5},
        # {'category': 'Slow Tests', 'expected_time_per_query': 1},
    ],
)
def test_query_rates(target_info, category_and_expected_times, repositories_allowlist):
    """
    This is being done in service of https://github.com/TranslatorSRI/NameResolution/issues/113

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
        count_queries += test_label(
            target_info, row, lambda cat: True, lambda name, value: None, repositories_allowlist
        )
    time_ended = time.time_ns()
    time_taken = time_ended - time_started
    time_taken_secs = float(time_taken) / 1e9

    time_per_test_row = time_taken_secs / len(rows_to_test)
    time_per_query = time_taken_secs / count_queries
    print(
        f"NameRes took {time_taken_secs:.3f} seconds to process {len(rows_to_test)} test rows "
        + f"({time_per_test_row:.3f} seconds/test row, {time_per_query:.3f} seconds/query) on {target_info}"
    )

    assert len(rows_to_test) > 20, "Categories with fewer than twenty test rows are not likely to be representative."
    assert count_queries > 20, "Categories with fewer than twenty queries are not likely to be representative."

    if "expected_time_per_query" in category_and_expected_times:
        assert time_per_query < category_and_expected_times["expected_time_per_query"]
