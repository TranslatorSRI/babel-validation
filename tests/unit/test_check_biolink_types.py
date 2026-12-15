"""
Offline tests for check_biolink_types() in tests/nodenorm/test_nodenorm_types.py.

The live tests only ever see well-formed nodes, so these feed it malformed ones: a node that is
not what NodeNorm promises must become one entry in the report, not an exception that loses the
differences found for every other CURIE.
"""

import pytest

from tests.nodenorm import test_nodenorm_types

pytestmark = pytest.mark.unit

TARGET_INFO = {"NodeNormURL": "https://nodenorm.example.org/"}
GOOD_TYPES = ["biolink:Disease", "biolink:NamedThing"]
GOOD_NODE = {
    "type": GOOD_TYPES,
    "equivalent_identifiers": [{"identifier": "MONDO:1", "type": "biolink:Disease"}],
}


class _Response:
    ok = True
    status_code = 200

    def __init__(self, body):
        self._body = body
        self.text = repr(body)

    def json(self):
        return self._body


def _check(monkeypatch, results, expected):
    monkeypatch.setattr(test_nodenorm_types, "require_biolink_model", lambda target_info, minimum: None)
    monkeypatch.setattr(test_nodenorm_types.requests, "post", lambda url, json: _Response(results))
    with pytest.raises(AssertionError) as excinfo:
        test_nodenorm_types.check_biolink_types(
            TARGET_INFO,
            expected,
            conflate=False,
            drug_chemical_conflate=False,
            allowed_individual_types=lambda actual_types: {actual_types[0]},
        )
    return str(excinfo.value)


@pytest.mark.parametrize(
    "bad_node, expected_complaint",
    [
        pytest.param("not a node", "is not a JSON object", id="node-not-an-object"),
        pytest.param({"equivalent_identifiers": []}, "'type' is not a non-empty list of strings", id="no-type"),
        pytest.param({"type": [], "equivalent_identifiers": []}, "'type' is not a non-empty list", id="empty-type"),
        pytest.param({"type": [["biolink:Disease"]]}, "'type' is not a non-empty list", id="type-of-lists"),
        pytest.param({"type": "biolink:Disease"}, "'type' is not a non-empty list", id="type-a-string"),
        pytest.param({"type": GOOD_TYPES}, "'equivalent_identifiers' is not a list", id="no-equivalents"),
        pytest.param(
            {"type": GOOD_TYPES, "equivalent_identifiers": ["MONDO:1"]},
            "equivalent identifier 'MONDO:1' is not a JSON object",
            id="equivalent-not-an-object",
        ),
        pytest.param(
            {"type": GOOD_TYPES, "equivalent_identifiers": [{"identifier": "MONDO:1"}]},
            "equivalent identifier 'MONDO:1' has type None",
            id="equivalent-without-type",
        ),
        pytest.param(
            {"type": GOOD_TYPES, "equivalent_identifiers": [{"identifier": "MONDO:1", "type": ["biolink:Disease"]}]},
            "equivalent identifier 'MONDO:1' has type ['biolink:Disease']",
            id="equivalent-type-a-list",
        ),
    ],
)
def test_a_malformed_node_is_reported_alongside_the_other_differences(monkeypatch, bad_node, expected_complaint):
    results = {"BAD:1": bad_node, "WRONG:1": GOOD_NODE}
    expected = {"BAD:1": GOOD_TYPES, "WRONG:1": ["biolink:Gene", "biolink:NamedThing"]}

    message = _check(monkeypatch, results, expected)

    assert expected_complaint in message
    # The other CURIE's difference is still reported.
    assert "WRONG:1: Biolink types differ (membership differs)" in message


def test_what_the_service_returned_is_escaped(monkeypatch):
    message = _check(monkeypatch, {"BAD:1": {"type": ["\x1b[2J"]}}, {"BAD:1": GOOD_TYPES})

    assert "\x1b" not in message
    assert "\\x1b[2J" in message


def test_a_well_formed_matching_node_passes(monkeypatch):
    monkeypatch.setattr(test_nodenorm_types, "require_biolink_model", lambda target_info, minimum: None)
    monkeypatch.setattr(test_nodenorm_types.requests, "post", lambda url, json: _Response({"GOOD:1": GOOD_NODE}))

    test_nodenorm_types.check_biolink_types(
        TARGET_INFO,
        {"GOOD:1": GOOD_TYPES},
        conflate=False,
        drug_chemical_conflate=False,
        allowed_individual_types=lambda actual_types: {actual_types[0]},
    )
