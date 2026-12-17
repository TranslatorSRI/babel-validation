"""A malformed OpenAPI document must produce a readable failure, not a raw exception.

Everything checked here comes off the network, so the only thing that can be assumed
about the parsed document is that it is JSON: `info`, `x-translator` and `infores` can
each be missing, or present as something other than what they should be. Reaching into
any of them without checking raises AttributeError or TypeError, which is exactly the
unreadable failure these helpers exist to replace.
"""

import datetime

import pytest

import babel_validation.services.service_checks as service_checks
from babel_validation.core.babel_release import babel_release_date
from babel_validation.services.service_checks import (
    MAX_KEYS_LISTED,
    MAX_REPR_LENGTH,
    assert_backend,
    assert_x_translator,
    babel_release_params,
    biolink_model_version,
    get_openapi,
    get_status,
    nameres_version,
    nodenorm_version,
    offered_babel_releases,
    openapi_url,
    parse_babel_version,
    parse_nameres_version,
    require_babel_release,
    require_biolink_model,
    truncated_keys_repr,
    truncated_repr,
)

pytestmark = pytest.mark.unit

INFORES = "infores:sri-node-normalizer"
URL = "https://example.org/openapi.json"


def valid_document():
    return {"info": {"title": "NodeNorm", "x-translator": {"infores": INFORES}}}


def test_a_valid_document_passes():
    assert_x_translator(URL, valid_document(), INFORES)


@pytest.mark.parametrize(
    "document, expected_message",
    [
        # A document that isn't an object at all: FastAPI would never return this, but a
        # proxy or an error page rendered as JSON might.
        ([], "did not return a JSON object"),
        ("not a document", "did not return a JSON object"),
        # An info that is absent, or present as something we can't look inside.
        ({"openapi": "3.1.0"}, "has no info block"),
        ({"info": None}, "has an info that is not a JSON object"),
        ({"info": "NodeNorm"}, "has an info that is not a JSON object"),
        # The case this all started from: FastAPI's default document, which has an info
        # but no x-translator in it.
        ({"info": {"title": "FastAPI", "version": "0.1.0"}}, "has no info.x-translator block"),
        # An x-translator that is present but malformed reports as malformed, not as
        # absent — "missing it altogether" points at the wrong diagnosis here.
        ({"info": {"x-translator": []}}, "has an info.x-translator that is not a JSON object"),
        (
            {"info": {"x-translator": "infores:sri-node-normalizer"}},
            "has an info.x-translator that is not a JSON object",
        ),
        # The right shape, the wrong service.
        ({"info": {"x-translator": {"infores": "infores:sri-name-resolver"}}}, "declares info.x-translator.infores"),
        ({"info": {"x-translator": {}}}, "declares info.x-translator.infores"),
    ],
)
def test_a_malformed_document_fails_with_a_readable_message(document, expected_message):
    with pytest.raises(AssertionError) as excinfo:
        assert_x_translator(URL, document, INFORES)

    assert expected_message in str(excinfo.value)


def test_the_failure_message_is_bounded_however_large_the_document():
    """The message is kept in pytest's report, so a service cannot be allowed to choose its size."""
    document = {"info": {str(i): "x" * 10_000 for i in range(1000)}}

    with pytest.raises(AssertionError) as excinfo:
        assert_x_translator(URL, document, INFORES)

    message = str(excinfo.value)
    assert "has no info.x-translator block" in message
    assert len(message) < 1000
    assert "(+980 more)" in message


def test_the_failure_message_escapes_control_characters():
    """repr() is the whole defence for text that reaches a terminal or a log line."""
    document = {"info": {"x-translator": {"infores": "\x1b[2Jinfores:not-this-one‮"}}}

    with pytest.raises(AssertionError) as excinfo:
        assert_x_translator(URL, document, INFORES)

    message = str(excinfo.value)
    assert "\x1b" not in message
    assert "‮" not in message
    assert "\\x1b[2Jinfores:not-this-one\\u202e" in message


def test_truncated_repr_keeps_short_values_intact():
    assert truncated_repr("short") == "'short'"


def test_truncated_repr_caps_long_values():
    text = truncated_repr("x" * 10_000)

    assert len(text) < MAX_REPR_LENGTH + 100
    assert "truncated to" in text


def test_truncated_keys_repr_caps_the_number_of_keys():
    text = truncated_keys_repr({str(i): i for i in range(MAX_KEYS_LISTED + 5)})

    assert "(+5 more)" in text


class TestOpenAPIURL:
    """The path to the document is per-target: the -es deployments don't serve it at the root."""

    def test_it_defaults_to_the_fastapi_location(self):
        target_info = {"NodeNormURL": "https://nodenorm.example.org/"}

        assert (
            openapi_url(target_info, "NodeNormURL", "NodeNormOpenAPIPath")
            == "https://nodenorm.example.org/openapi.json"
        )

    def test_it_uses_the_configured_path(self):
        target_info = {
            "NodeNormURL": "https://nodenorm-es.example.org/",
            "NodeNormOpenAPIPath": "webapp/openapi.json",
        }

        assert (
            openapi_url(target_info, "NodeNormURL", "NodeNormOpenAPIPath")
            == "https://nodenorm-es.example.org/webapp/openapi.json"
        )


class TestBackend:
    """Which backend a target talks to is configuration, and /status is how we hold it to that."""

    def test_the_configured_backend_passes(self):
        assert_backend(URL, {"status": "running", "backend": "elasticsearch"}, "elasticsearch")

    def test_the_other_backend_fails(self):
        with pytest.raises(AssertionError) as excinfo:
            assert_backend(URL, {"status": "running", "backend": "redis"}, "elasticsearch")

        message = str(excinfo.value)
        assert "reports backend 'redis'" in message
        assert "configured as 'elasticsearch'" in message

    def test_a_status_that_is_not_an_object_fails_readably(self):
        with pytest.raises(AssertionError) as excinfo:
            assert_backend(URL, ["running"], "redis")

        assert "did not return a JSON object" in str(excinfo.value)

    def test_a_backend_that_is_not_a_string_is_reported_safely(self):
        with pytest.raises(AssertionError) as excinfo:
            assert_backend(URL, {"backend": {"name": "\x1b[2Jredis"}}, "redis")

        message = str(excinfo.value)
        assert "\x1b" not in message
        assert "\\x1b[2Jredis" in message


STATUS_URL = "https://example.org/status"


@pytest.mark.parametrize("babel_version", ["2026sep24", "2025sep1", "2026sep24-dev", "2026feb28-rc1"])
def test_a_babel_release_name_is_accepted(babel_version):
    assert parse_babel_version(STATUS_URL, {"babel_version": babel_version}) == babel_version


@pytest.mark.parametrize(
    "status_json, expected_message",
    [
        # What NodeNorm ES has actually reported: biothings/NodeNormalizationAPI#24, and later
        # nodenorm-es.ci. These are the regressions this check exists to catch.
        ({"babel_version": "1.9"}, "not a Babel release name"),
        ({"babel_version": "VERSION.txt"}, "not a Babel release name"),
        # Near misses on the name itself.
        ({"babel_version": "2026SEP24"}, "not a Babel release name"),
        ({"babel_version": "2026sept24"}, "not a Babel release name"),
        ({"babel_version": "2026sep24-"}, "not a Babel release name"),
        ({"babel_version": "2026sep24-dev-2"}, "not a Babel release name"),
        ({"babel_version": " 2026sep24"}, "not a Babel release name"),
        ({"babel_version": "2026sep24\n"}, "not a Babel release name"),
        ({"babel_version": "2026feb30"}, "not a real date"),
        # Not a string at all, or too long to be one.
        ({"babel_version": None}, "not a Babel release name"),
        ({"babel_version": 20260924}, "not a Babel release name"),
        ({"babel_version": "2026sep24-" + "x" * 100}, "not a Babel release name"),
        ({}, "does not report a babel_version"),
    ],
)
def test_a_malformed_babel_version_names_the_problem(status_json, expected_message):
    with pytest.raises(AssertionError, match=expected_message):
        parse_babel_version(STATUS_URL, status_json)


@pytest.mark.parametrize(
    "babel_version, expected",
    [
        ("2026jul22", datetime.date(2026, 7, 22)),
        ("2025sep1", datetime.date(2025, 9, 1)),
        ("2026jul22-dev", datetime.date(2026, 7, 22)),
        ("2026feb30", None),
        ("VERSION.txt", None),
        (None, None),
    ],
)
def test_babel_release_date_orders_releases(babel_version, expected):
    assert babel_release_date(babel_version) == expected


def test_babel_release_dates_compare_across_releases():
    assert babel_release_date("2025sep1") < babel_release_date("2026jul22")
    assert babel_release_date("2026jul22-dev") == babel_release_date("2026jul22")


class TestRequireBabelRelease:
    """require_babel_release() skips an older release, and fails one it cannot read."""

    TARGET = {"NodeNormURL": "https://example.org/"}

    def _status(self, monkeypatch, status_json):
        monkeypatch.setattr(service_checks, "get_status", lambda target_info: (STATUS_URL, status_json))

    @pytest.mark.parametrize("babel_version", ["2026jul22", "2026jul22-dev", "2026sep24"])
    def test_the_minimum_release_or_a_later_one_runs(self, monkeypatch, babel_version):
        self._status(monkeypatch, {"babel_version": babel_version})
        require_babel_release(self.TARGET, "2026jul22")

    def test_an_older_release_skips(self, monkeypatch):
        self._status(monkeypatch, {"babel_version": "2025sep1"})
        with pytest.raises(pytest.skip.Exception, match="serves Babel 2025sep1"):
            require_babel_release(self.TARGET, "2026jul22")

    @pytest.mark.parametrize(
        "status_json, expected_message",
        [
            # A skip here would make a run green that tested nothing: nodenorm-es.ci has
            # reported 'VERSION.txt', and it is the one ES target these tests exist for.
            ({"status": "running"}, "does not report a babel_version"),
            ({"babel_version": "VERSION.txt"}, "not a Babel release name"),
        ],
    )
    def test_an_unreadable_release_fails(self, monkeypatch, status_json, expected_message):
        self._status(monkeypatch, status_json)
        with pytest.raises(AssertionError, match=expected_message):
            require_babel_release(self.TARGET, "2026jul22")

    def test_the_failure_escapes_what_the_service_said(self, monkeypatch):
        self._status(monkeypatch, {"babel_version": "\x1b[2Jnope"})
        with pytest.raises(AssertionError) as excinfo:
            require_babel_release(self.TARGET, "2026jul22")
        assert "\x1b" not in str(excinfo.value)

    def test_a_malformed_minimum_is_a_test_bug(self, monkeypatch):
        self._status(monkeypatch, {"babel_version": "2026jul22"})
        with pytest.raises(AssertionError, match="not a Babel release name"):
            require_babel_release(self.TARGET, "latest")


class TestBabelReleaseParams:
    """NodeNorm ES is asked for a release by name while it offers it; nothing else is."""

    REDIS = {"NodeNormURL": "https://example.org/", "NodeNormBackend": "redis"}
    ES = {"NodeNormURL": "https://example.org/", "NodeNormBackend": "elasticsearch"}

    def _status(self, monkeypatch, default, available):
        status_json = {
            "babel_version": default,
            "babel": {"default_version": default, "available_versions": available},
        }
        monkeypatch.setattr(service_checks, "get_status", lambda target_info: (STATUS_URL, status_json))

    def test_the_offered_releases_are_read_from_status(self, monkeypatch):
        self._status(monkeypatch, "2026jul22", {"2025sep1": "url", "2026jul22": "url"})
        assert offered_babel_releases(self.ES) == ("2026jul22", {"2025sep1", "2026jul22"})

    @pytest.mark.parametrize("default", ["2025sep1", "2026jul22", "2026oct20"])
    def test_an_offered_release_is_asked_for_whatever_the_default(self, monkeypatch, default):
        self._status(monkeypatch, default, {"2025sep1": "", "2026jul22": "", "2026oct20": ""})
        assert babel_release_params(self.ES, "2026jul22") == {"babel_version": "2026jul22"}

    def test_a_retired_release_runs_on_the_later_default(self, monkeypatch):
        self._status(monkeypatch, "2026oct20", {"2026oct20": ""})
        assert babel_release_params(self.ES, "2026jul22") == {}

    def test_a_release_not_loaded_yet_skips(self, monkeypatch):
        self._status(monkeypatch, "2025sep1", {"2025sep1": ""})
        with pytest.raises(pytest.skip.Exception, match="serves Babel 2025sep1"):
            babel_release_params(self.ES, "2026jul22")

    def test_redis_is_never_sent_the_parameter(self, monkeypatch):
        monkeypatch.setattr(
            service_checks, "get_status", lambda target_info: (STATUS_URL, {"babel_version": "2026jul22"})
        )
        assert babel_release_params(self.REDIS, "2026jul22") == {}
        with pytest.raises(AssertionError, match="Only NodeNorm ES"):
            offered_babel_releases(self.REDIS)

    @pytest.mark.parametrize(
        "babel, expected_message",
        [
            (None, "does not list the Babel releases"),
            ({"default_version": "2026jul22"}, "does not list the Babel releases"),
            ({"default_version": "2026jul22", "available_versions": {}}, "does not list the Babel releases"),
            ({"default_version": "2026jul22", "available_versions": {"\x1b[2J": ""}}, "not a Babel release name"),
            ({"available_versions": {"2026jul22": ""}}, "not a Babel release name"),
            (
                {"default_version": "2026jul22", "available_versions": {"2025sep1": ""}},
                "does not offer its own default",
            ),
        ],
    )
    def test_an_unreadable_list_fails_rather_than_skips(self, monkeypatch, babel, expected_message):
        status_json = {"babel_version": "2026jul22", "babel": babel}
        monkeypatch.setattr(service_checks, "get_status", lambda target_info: (STATUS_URL, status_json))
        with pytest.raises(AssertionError, match=expected_message) as excinfo:
            babel_release_params(self.ES, "2026jul22")
        assert "\x1b" not in str(excinfo.value)

    def test_a_malformed_release_is_a_test_bug(self):
        with pytest.raises(AssertionError, match="not a Babel release name"):
            babel_release_params(self.ES, "latest")


class TestBiolinkModelVersion:
    """Both NodeNorm backends report the Biolink Model they load, each in its own shape."""

    TARGET = {"NodeNormURL": "https://example.org/"}

    def _status(self, monkeypatch, status_json):
        monkeypatch.setattr(service_checks, "get_status", lambda target_info: (STATUS_URL, status_json))

    @pytest.mark.parametrize(
        "status_json, expected",
        [
            # The Redis NodeNorm, as nodenormalization-sri.renci.org reported it in 2026-12.
            ({"biolink_model": {"tag": "v4.4.3", "url": "https://example.org/"}}, (4, 4, 3)),
            # The Elasticsearch NodeNorm, as nodenorm-es.transltr.io reported it in 2026-12.
            ({"biolink_model_toolkit_version": "v4.4.3"}, (4, 4, 3)),
            ({"biolink_model_toolkit_version": "4.3.1"}, (4, 3, 1)),
            ({"biolink_model": {"tag": "v4.4.0-rc1"}}, (4, 4, 0)),
        ],
    )
    def test_a_release_is_read_from_either_shape(self, monkeypatch, status_json, expected):
        self._status(monkeypatch, status_json)
        assert biolink_model_version(self.TARGET) == expected

    @pytest.mark.parametrize(
        "status_json",
        [
            {"status": "running"},
            # The Redis NodeNorm's default when its deployment sets no BIOLINK_MODEL_TAG.
            {"biolink_model": {"tag": "master"}},
            {"biolink_model": "v4.4.3"},
            {"biolink_model_toolkit_version": None},
        ],
    )
    def test_anything_else_fails(self, monkeypatch, status_json):
        self._status(monkeypatch, status_json)
        with pytest.raises(AssertionError, match="no Biolink Model release"):
            biolink_model_version(self.TARGET)

    def test_the_failure_escapes_what_the_service_said(self, monkeypatch):
        self._status(monkeypatch, {"biolink_model_toolkit_version": "\x1b[2Jnope"})
        with pytest.raises(AssertionError) as excinfo:
            biolink_model_version(self.TARGET)
        assert "\x1b" not in str(excinfo.value)

    @pytest.mark.parametrize("tag", ["v4.4.0", "v4.4.3", "v5.0.0"])
    def test_the_minimum_release_or_a_later_one_runs(self, monkeypatch, tag):
        self._status(monkeypatch, {"biolink_model": {"tag": tag}})
        require_biolink_model(self.TARGET, "4.4.0")

    def test_an_older_release_skips(self, monkeypatch):
        self._status(monkeypatch, {"biolink_model_toolkit_version": "v4.3.3"})
        with pytest.raises(pytest.skip.Exception, match="loads Biolink Model 4.3.3"):
            require_biolink_model(self.TARGET, "4.4.0")

    def test_an_unreadable_release_fails_rather_than_skips(self, monkeypatch):
        self._status(monkeypatch, {"biolink_model": {"tag": "master"}})
        with pytest.raises(AssertionError, match="no Biolink Model release"):
            require_biolink_model(self.TARGET, "4.4.0")

    def test_a_malformed_minimum_is_a_test_bug(self, monkeypatch):
        self._status(monkeypatch, {"biolink_model": {"tag": "v4.4.3"}})
        with pytest.raises(AssertionError, match="not a Biolink Model release"):
            require_biolink_model(self.TARGET, "latest")


class FakeResponse:
    def __init__(self, status_code, json_body):
        self.status_code = status_code
        self.ok = status_code < 400
        self._json_body = json_body

    def json(self):
        return self._json_body


class FetchesJSON:
    """Clears the shared fetch cache around each test, and fakes the responses it gets."""

    TARGET = {"NodeNormURL": "https://example.org/"}

    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        service_checks._fetch_json.cache_clear()
        yield
        service_checks._fetch_json.cache_clear()

    def _serve(self, monkeypatch, *responses):
        calls = []

        def fake_get(url, timeout=None):
            calls.append(timeout)
            return responses[len(calls) - 1]

        monkeypatch.setattr(service_checks.requests, "get", fake_get)
        return calls


class TestGetStatus(FetchesJSON):
    """/status is fetched once per URL, but a failure is never remembered."""

    def test_a_transient_failure_is_retried_by_the_next_caller(self, monkeypatch):
        self._serve(monkeypatch, FakeResponse(503, None), FakeResponse(200, {"status": "ok"}))

        with pytest.raises(AssertionError, match="Could not GET"):
            get_status(self.TARGET)
        assert get_status(self.TARGET) == (STATUS_URL, {"status": "ok"})

    def test_a_success_is_cached_and_the_request_has_a_timeout(self, monkeypatch):
        calls = self._serve(monkeypatch, FakeResponse(200, {"status": "ok"}))

        get_status(self.TARGET)
        get_status(self.TARGET)
        assert calls == [service_checks.STATUS_TIMEOUT_SECONDS]

    def test_nameres_status_comes_from_the_nameres_url(self, monkeypatch):
        urls = []

        def fake_get(url, timeout=None):
            urls.append(url)
            return FakeResponse(200, {"status": "ok"})

        monkeypatch.setattr(service_checks.requests, "get", fake_get)
        target = {"NodeNormURL": "https://example.org/", "NameResURL": "https://example.com/nameres/"}
        assert get_status(target, "NameResURL") == ("https://example.com/nameres/status", {"status": "ok"})
        assert urls == ["https://example.com/nameres/status"]

    def test_a_status_that_is_not_an_object_fails(self, monkeypatch):
        self._serve(monkeypatch, FakeResponse(200, ["running"]))

        with pytest.raises(AssertionError, match="did not return a JSON object"):
            get_status(self.TARGET)

    def test_a_status_that_is_not_an_object_is_not_cached(self, monkeypatch):
        self._serve(monkeypatch, FakeResponse(200, None), FakeResponse(200, {"status": "ok"}))

        with pytest.raises(AssertionError, match="did not return a JSON object"):
            get_status(self.TARGET)
        assert get_status(self.TARGET) == (STATUS_URL, {"status": "ok"})


class TestGetOpenAPI(FetchesJSON):
    def test_an_openapi_document_shares_the_cache(self, monkeypatch):
        document = {"paths": {}}
        calls = self._serve(monkeypatch, FakeResponse(200, document))

        assert get_openapi(self.TARGET, "NodeNormURL", "NodeNormOpenAPIPath") == (
            "https://example.org/openapi.json",
            document,
        )
        get_openapi(self.TARGET, "NodeNormURL", "NodeNormOpenAPIPath")
        assert calls == [service_checks.OPENAPI_TIMEOUT_SECONDS]


class TestGetNormalizedNode:
    """Only an explicit null is NotNormalizable; every other bad answer is a plain failure."""

    TARGET = {"NodeNormURL": "https://example.org/"}

    def _node(self, monkeypatch, status_code, body, text="", headers=None, **params):
        response = FakeResponse(status_code, body)
        response.text = text
        response.headers = headers or {}
        monkeypatch.setattr(service_checks.requests, "post", lambda url, json=None: response)
        return service_checks.get_normalized_node(self.TARGET, "X:1", **params)

    def test_a_node_is_returned(self, monkeypatch):
        node = {"id": {"identifier": "X:1"}}
        assert self._node(monkeypatch, 200, {"X:1": node}) == node

    def test_null_raises_not_normalizable(self, monkeypatch):
        with pytest.raises(service_checks.NotNormalizable, match="X:1 is not normalizable"):
            self._node(monkeypatch, 200, {"X:1": None})

    def test_not_normalizable_is_an_assertion_error(self):
        # So a test that does not expect it still reports it as a failed assertion.
        assert issubclass(service_checks.NotNormalizable, AssertionError)

    @pytest.mark.parametrize(
        "status_code, body, expected_message",
        [
            (503, None, "returned HTTP 503"),
            (200, ["X:1"], "did not return a JSON object"),
            (200, {}, "returned no entry for X:1"),
            (200, {"Y:2": None}, "returned no entry for X:1"),
            (200, {"X:1": "a string"}, "returned a non-object for X:1"),
        ],
    )
    def test_anything_else_is_a_plain_failure(self, monkeypatch, status_code, body, expected_message):
        with pytest.raises(AssertionError, match=expected_message) as failure:
            self._node(monkeypatch, status_code, body, text="Service Unavailable")
        assert not isinstance(failure.value, service_checks.NotNormalizable)

    def test_the_requested_release_is_checked(self, monkeypatch):
        headers = {"X-Babel-Version": "2025sep1"}
        assert self._node(monkeypatch, 200, {"X:1": {}}, headers=headers, babel_version="2025sep1") == {}

    @pytest.mark.parametrize("headers", [{"X-Babel-Version": "2026jul22"}, {}])
    def test_a_null_from_another_release_is_a_plain_failure(self, monkeypatch, headers):
        # An xfail for NotNormalizable must not absorb a service that ignored babel_version.
        with pytest.raises(AssertionError, match="was asked for Babel '2025sep1'") as failure:
            self._node(monkeypatch, 200, {"X:1": None}, headers=headers, babel_version="2025sep1")
        assert not isinstance(failure.value, service_checks.NotNormalizable)


class TestNodeNormVersion(FetchesJSON):
    """A version gate needs a release number, in whichever of the usual spellings it comes."""

    def _version(self, monkeypatch, version):
        monkeypatch.setattr(
            service_checks.requests,
            "get",
            lambda url, timeout=None: FakeResponse(200, {"version": version}),
        )
        return nodenorm_version({"NodeNormURL": "https://example.org/"})

    @pytest.mark.parametrize(
        "version, expected",
        [
            ("1.2.0", (1, 2, 0)),
            ("v1.2.1", (1, 2, 1)),
            ("1.3", (1, 3, 0)),
            ("1.3.0-rc1", (1, 3, 0)),
            ("1.3.0.dev0", (1, 3, 0)),
            ("1.2.0.post1", (1, 2, 0)),
            ("1.3.dev0", (1, 3, 0)),
            ("10.0.12", (10, 0, 12)),
        ],
    )
    def test_a_release_number_is_read(self, monkeypatch, version, expected):
        assert self._version(monkeypatch, version) == expected

    @pytest.mark.parametrize("version", [None, 3, "", "latest", "1", "1.2.3.4", "x1.2.0"])
    def test_anything_else_fails(self, monkeypatch, version):
        with pytest.raises(AssertionError, match="no NodeNorm release number"):
            self._version(monkeypatch, version)


@pytest.mark.parametrize(
    "nameres_version,expected",
    [
        ("v1.6.0", (1, 6, 0)),
        ("1.6.0", (1, 6, 0)),
        ("v1.10.0", (1, 10, 0)),
        ("v1.5.2", (1, 5, 2)),
        ("v1.7.0-rc1", (1, 7, 0)),
        ("1.8.0.dev3", (1, 8, 0)),
        ("v1.7.0+abc123", (1, 7, 0)),
        ("1.2.3.4", None),
        ("1.6", None),
        ("latest", None),
        ("", None),
        # An explicit id, or pytest would put all 5000 digits in the test's node ID.
        pytest.param("1" * 5000 + ".0.0", None, id="overlong-number"),
        (None, None),
        (1.7, None),
    ],
)
def test_parse_nameres_version(nameres_version, expected):
    assert parse_nameres_version(nameres_version) == expected


class TestNameResVersion(FetchesJSON):
    """The Solr-backed NameRes reports its release as nameres_version; a gate needs to read it or fail."""

    def _version(self, monkeypatch, status_json):
        urls = []

        def fake_get(url, timeout=None):
            urls.append(url)
            return FakeResponse(200, status_json)

        monkeypatch.setattr(service_checks.requests, "get", fake_get)
        version = nameres_version(
            {"NodeNormURL": "https://nodenorm.example.org/", "NameResURL": "https://example.org/"}
        )
        assert urls == ["https://example.org/status"]
        return version

    def test_a_release_number_is_read_from_the_nameres_status(self, monkeypatch):
        assert self._version(monkeypatch, {"nameres_version": "v1.7.1"}) == (1, 7, 1)

    @pytest.mark.parametrize("status_json", [{}, {"nameres_version": None}, {"nameres_version": "latest"}])
    def test_anything_else_fails(self, monkeypatch, status_json):
        with pytest.raises(AssertionError, match="reports no NameRes release number"):
            self._version(monkeypatch, status_json)

    def test_the_failure_is_bounded_and_escaped(self, monkeypatch):
        with pytest.raises(AssertionError) as failure:
            self._version(monkeypatch, {"nameres_version": "\x1b[31m" + "x" * 100_000})
        assert "\x1b" not in str(failure.value)
        assert len(str(failure.value)) < 1000
