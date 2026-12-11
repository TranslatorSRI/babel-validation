#
# Tests for the NameRes API
# These tests are intended to ensure that all the API endpoints on NameRes are working as intended.
#
import urllib.parse

import pytest
import requests
from openapi_spec_validator import validate
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError

from babel_validation.services.service_checks import (
    assert_x_translator,
    get_openapi,
    get_status,
    parse_nameres_version,
    truncated_keys_repr,
)

# NameRes v1.7.0 was built against FastAPI 0.137.0 or later, which stopped serving a schema
# assigned to `app.openapi_schema`, so its /openapi.json has FastAPI's default `info` block
# with no `x-translator` (https://github.com/NCATSTranslator/NameResolution/issues/294). The
# cause is the FastAPI version an image was built with, not NameRes's own code: v1.5.2 serves
# the block, v1.7.1 restores it, and no release between those two was checked. So only v1.7.0
# is expected to fail, and any other release that drops the block fails this test plainly.
NAMERES_VERSION_WITHOUT_X_TRANSLATOR = (1, 7, 0)


class XTranslatorBlockDropped(AssertionError):
    """
    Raised only when the OpenAPI document has an `info` block with no `x-translator` in it,
    which is the ``raises=`` of the strict xfail on NameRes v1.7.0. A block with the wrong
    infores, or a document that does not validate, fails the test as it would anywhere else.
    """


def nameres_version_if_known(target_info):
    """
    The release a Solr-backed NameRes's /status reports, or None if it reports none we can read
    or its /status cannot be fetched at all.

    Only for deciding whether to expect the v1.7.0 bug, where None means "not v1.7.0": a test
    that is gated on the version itself should call nameres_version(), which fails instead.
    get_status() fails the calling test on an outage, so that failure is caught here, or a
    /status that is down would fail test_openapi_json with an OpenAPI document that is fine.
    The outage still fails the tests gated on the version, such as the taxon_specific ones.
    """
    try:
        _, status_json = get_status(target_info, "NameResURL")
    except (AssertionError, requests.RequestException):
        # RequestException also covers a body that is not JSON (requests.JSONDecodeError).
        return None
    return parse_nameres_version(status_json.get("nameres_version"))


def test_openapi_json(request, target_info):
    """
    Test the OpenAPI specification.
    """

    url, openapi_json = get_openapi(target_info, "NameResURL", "NameResOpenAPIPath")

    # The version only decides whether to expect the v1.7.0 bug, so a NameRes that reports none
    # we can read (an older or locally built one), or whose /status is down, is taken not to be
    # v1.7.0 and checked like any other. The Elasticsearch-backed NameRes reports none at all, so
    # it is not asked.
    if (
        target_info.get("NameResBackend", "solr") == "solr"
        and nameres_version_if_known(target_info) == NAMERES_VERSION_WITHOUT_X_TRANSLATOR
    ):
        # applymarker, not pytest.xfail(): that stops the test unrun, so it could never XPASS.
        request.applymarker(
            pytest.mark.xfail(
                strict=True,
                raises=XTranslatorBlockDropped,
                reason="NameRes v1.7.0 serves no info.x-translator block; fixed in v1.7.1: "
                "https://github.com/NCATSTranslator/NameResolution/issues/294",
            )
        )
        info = openapi_json.get("info") if isinstance(openapi_json, dict) else None
        if isinstance(info, dict) and "x-translator" not in info:
            raise XTranslatorBlockDropped(
                f"{url} has no info.x-translator block (info keys: {truncated_keys_repr(info)})."
            )

    assert_x_translator(url, openapi_json, "infores:sri-name-resolver")

    try:
        # Validate the document we already parsed as JSON, rather than validate_url(url),
        # which re-fetches it and reads it as YAML. YAML 1.1 requires a '.' and a signed
        # exponent in a float, so it parses this service's `1e-06` as the *string*
        # '1e-06' and reports "'1e-06' is not of type 'number'" against a document whose
        # JSON is perfectly valid. That is a spurious failure, and it hid a real one.
        validate(openapi_json, base_uri=url)
    except OpenAPIValidationError as e:
        pytest.fail(f"Could not validate OpenAPI at {url}: {e}")


# Each request gets its own timeout, so a hung service fails here, naming the request,
# rather than at pytest's 300s limit with nothing to say which call it was stuck on.
NAMERES_TIMEOUT = 30

CURIES_SHOULD_WORK = ["UBERON:8420000"]
CURIES_SHOULD_NOT_WORK = ["ENSEMBL:xarg", "ENSEMBL:ENSDARG00000111928"]


def check_curie_lookup(url, param):
    """
    POST and then GET `url` with every test CURIE under `param`, checking each response
    before sending the next: a filled entry for every CURIE that resolves, and an empty
    one for every CURIE that does not.
    """
    curies = CURIES_SHOULD_NOT_WORK + CURIES_SHOULD_WORK
    for method, kwargs in [
        ("POST", {"json": {param: curies}}),
        ("GET", {"params": {param: curies}}),
    ]:
        response = requests.request(method, url, timeout=NAMERES_TIMEOUT, **kwargs)
        assert response.ok, f"{method} {url} returned {response}"
        response_json = response.json()

        for working_curie in CURIES_SHOULD_WORK:
            assert response_json[working_curie]["curie"] == working_curie
            assert response_json[working_curie]["preferred_name"] is not None
            assert response_json[working_curie]["preferred_name"] != ""

        for not_working_curie in CURIES_SHOULD_NOT_WORK:
            assert response_json[not_working_curie] == {}


def test_synonyms(target_info):
    """
    Test the /synonyms endpoint, by POST and by GET.

    /synonyms replaced /reverse_lookup (NCATSTranslator/NameResolution#136).

    :param target_info: The target information for this set of tests.
    """
    check_curie_lookup(urllib.parse.urljoin(target_info["NameResURL"], "synonyms"), "preferred_curies")


def test_reverse_lookup(target_info, request):
    """
    Test the deprecated /reverse_lookup endpoint, by POST and by GET.

    The Solr-backed NameRes still serves it and clients still call it, so a regression
    there matters. The Elasticsearch-backed NameRes does not serve it at all (a 404):
    that is a difference between the two flavours, which is exactly what this repo
    exists to report, so it is a strict xfail rather than a deleted test. If the ES
    NameRes gains the endpoint, the XPASS says this mark can go.

    :param target_info: The target information for this set of tests.
    """
    if target_info.get("NameResBackend", "solr") == "elasticsearch":
        # applymarker, not pytest.xfail(): that stops the test unrun, so it could never XPASS.
        request.applymarker(
            pytest.mark.xfail(
                strict=True,
                reason="The Elasticsearch-backed NameRes does not serve /reverse_lookup; use /synonyms.",
            )
        )
    check_curie_lookup(urllib.parse.urljoin(target_info["NameResURL"], "reverse_lookup"), "curies")


@pytest.mark.unit
class TestNameResVersionIfKnown:
    """A /status that is down or reports no readable version reads as "not v1.7.0", not as a failure."""

    TARGET = {"NameResURL": "https://example.org/"}

    def _status(self, monkeypatch, fake_get_status):
        # nameres_version_if_known() looks get_status up in this module's globals when it runs.
        monkeypatch.setitem(globals(), "get_status", fake_get_status)
        return nameres_version_if_known(self.TARGET)

    def test_a_release_number_is_read(self, monkeypatch):
        version = self._status(monkeypatch, lambda target_info, url_key: (url_key, {"nameres_version": "v1.7.0"}))
        assert version == NAMERES_VERSION_WITHOUT_X_TRANSLATOR

    @pytest.mark.parametrize("status_json", [{}, {"nameres_version": None}, {"nameres_version": "latest"}])
    def test_an_unreadable_version_is_none(self, monkeypatch, status_json):
        assert self._status(monkeypatch, lambda target_info, url_key: (url_key, status_json)) is None

    @pytest.mark.parametrize(
        "failure",
        [
            AssertionError("Could not GET https://example.org/status: <Response [502]>"),
            AssertionError("https://example.org/status did not return a JSON object: None"),
            requests.ConnectionError("NameRes is down"),
            requests.JSONDecodeError("Expecting value", "<html>", 0),
        ],
    )
    def test_a_status_that_cannot_be_fetched_is_none(self, monkeypatch, failure):
        def fake_get_status(target_info, url_key):
            raise failure

        assert self._status(monkeypatch, fake_get_status) is None
