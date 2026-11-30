"""Offline tests for the caching in CachedNodeNorm and CachedNameRes.

The live tests that use these classes (the GitHub issue tests, through
``babel_validation.assertions``, and ``tests/test_environment``) only see
whether an answer was right, not whether it came from the cache or the right
endpoint. A cache that silently stops caching just makes a run slower, and one
that answers from the wrong entry looks like a NameRes or NodeNorm bug, so the
caching itself is pinned here.

``requests.post`` is replaced by a recorder, so nothing here touches the
network.
"""

import pytest

from babel_validation.services import nameres as nameres_module
from babel_validation.services import nodenorm as nodenorm_module
from babel_validation.services.nameres import CachedNameRes
from babel_validation.services.nodenorm import CachedNodeNorm

pytestmark = pytest.mark.unit


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class Recorder:
    """Stand-in for ``requests.post`` that records calls and replays a payload.

    ``payload`` may be a value or a callable taking the keyword arguments of
    the request, which lets a fake response echo back whatever was asked for.
    """

    def __init__(self, payload):
        self._payload = payload
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        payload = self._payload(kwargs) if callable(self._payload) else self._payload
        return FakeResponse(payload)

    @property
    def call_count(self):
        return len(self.calls)


def echo_curies(kwargs):
    """A NodeNorm response resolving every requested CURIE to a stub record."""
    return {curie: {"id": {"identifier": curie}} for curie in kwargs["json"]["curies"]}


def echo_strings(kwargs):
    """A NameRes bulk-lookup response returning one stub hit per requested string."""
    return {string: [{"curie": f"CURIE:{string}"}] for string in kwargs["json"]["strings"]}


def either_endpoint(kwargs):
    """Answer /bulk-lookup (a JSON body) and /lookup (a query string) alike, as NameRes would."""
    if "json" in kwargs:
        return echo_strings(kwargs)
    return [{"curie": f"CURIE:{kwargs['params']['string']}"}]


@pytest.fixture
def nodenorm(monkeypatch):
    """A CachedNodeNorm whose HTTP calls are recorded instead of sent."""
    recorder = Recorder(echo_curies)
    monkeypatch.setattr(nodenorm_module.requests, "post", recorder)
    return CachedNodeNorm("https://nodenorm.example/"), recorder


@pytest.fixture
def nameres(monkeypatch):
    """A CachedNameRes whose HTTP calls are recorded instead of sent."""
    recorder = Recorder(echo_strings)
    monkeypatch.setattr(nameres_module.requests, "post", recorder)
    return CachedNameRes("https://nameres.example/"), recorder


# --- CachedNodeNorm -------------------------------------------------------


def test_repeated_normalize_curies_makes_one_request(nodenorm):
    nn, recorder = nodenorm

    first = nn.normalize_curies(["MONDO:0005148", "HP:0000118"])
    second = nn.normalize_curies(["MONDO:0005148", "HP:0000118"])

    assert first == second
    assert recorder.call_count == 1, "the second call should have been served entirely from cache"


def test_normalize_curies_requests_only_the_uncached_remainder(nodenorm):
    nn, recorder = nodenorm

    nn.normalize_curies(["MONDO:0005148"])
    result = nn.normalize_curies(["MONDO:0005148", "HP:0000118"])

    assert recorder.call_count == 2
    assert recorder.calls[1][1]["json"]["curies"] == ["HP:0000118"], "cached CURIE was re-requested"
    # The merged result still covers both, not just the CURIE that was fetched.
    assert set(result) == {"MONDO:0005148", "HP:0000118"}


def test_normalize_curie_is_free_after_warming(nodenorm):
    nn, recorder = nodenorm

    nn.normalize_curies(["MONDO:0005148", "HP:0000118"])
    result = nn.normalize_curie("HP:0000118")

    assert result == {"id": {"identifier": "HP:0000118"}}
    assert recorder.call_count == 1, "this is the cache-warming pattern the module docstring promises"


def test_params_are_part_of_the_cache_key(nodenorm):
    nn, recorder = nodenorm

    nn.normalize_curie("MONDO:0005148")
    nn.normalize_curie("MONDO:0005148", conflate=True)

    assert recorder.call_count == 2, "a different params combination must not reuse the cached response"


def test_list_valued_params_are_cached(nodenorm):
    nn, recorder = nodenorm

    # frozenset(params.items()) used to raise TypeError here, before any request.
    nn.normalize_curie("MONDO:0005148", extra=["a", "b"])
    nn.normalize_curie("MONDO:0005148", extra=["a", "b"])
    nn.normalize_curie("MONDO:0005148", extra=["b", "a"])

    assert recorder.call_count == 2, "an equal list should hit the cache, a reordered one should not"


def test_unresolvable_curie_caches_none(nodenorm, monkeypatch):
    nn, _ = nodenorm
    # NodeNorm omits CURIEs it cannot resolve rather than returning null for them.
    recorder = Recorder({})
    monkeypatch.setattr(nodenorm_module.requests, "post", recorder)

    assert nn.normalize_curie("NOSUCH:1") is None
    assert nn.normalize_curie("NOSUCH:1") is None
    assert recorder.call_count == 1, "a negative result should be cached too, not retried every time"


def test_invalidate_curie_clears_every_param_variant(nodenorm):
    nn, recorder = nodenorm

    nn.normalize_curie("MONDO:0005148")
    nn.normalize_curie("MONDO:0005148", conflate=True)
    nn.invalidate_curie("MONDO:0005148")
    nn.normalize_curie("MONDO:0005148")
    nn.normalize_curie("MONDO:0005148", conflate=True)

    assert recorder.call_count == 4, "invalidation must drop the entries for all params, not just the default"


def test_invalidate_curie_leaves_other_curies_cached(nodenorm):
    nn, recorder = nodenorm

    nn.normalize_curies(["MONDO:0005148", "HP:0000118"])
    nn.invalidate_curie("MONDO:0005148")
    nn.normalize_curie("HP:0000118")

    assert recorder.call_count == 1, "invalidating one CURIE should not flush the whole cache"


@pytest.mark.parametrize("bad", [[], "MONDO:0005148", ("MONDO:0005148",)])
def test_normalize_curies_rejects_bad_input(nodenorm, bad):
    nn, recorder = nodenorm

    # NodeNorm rejects an empty request, and a bare string would be sent as a
    # list of characters, so both are refused before any HTTP call is made.
    with pytest.raises(ValueError):
        nn.normalize_curies(bad)
    assert recorder.call_count == 0


def test_from_url_returns_a_shared_instance(monkeypatch):
    # An empty registry, so the fake URL is not left behind for later tests.
    monkeypatch.setattr(nodenorm_module, "cached_node_norms_by_url", {})
    url = "https://nodenorm-singleton.example/"
    assert CachedNodeNorm.from_url(url) is CachedNodeNorm.from_url(url)
    assert CachedNodeNorm.from_url(url) is not CachedNodeNorm(url)


# --- CachedNameRes --------------------------------------------------------


def test_repeated_bulk_lookup_makes_one_request(nameres):
    nr, recorder = nameres

    first = nr.bulk_lookup(["diabetes", "asthma"])
    second = nr.bulk_lookup(["diabetes", "asthma"])

    assert first == second
    assert recorder.call_count == 1


def test_bulk_lookup_requests_only_the_uncached_remainder(nameres):
    nr, recorder = nameres

    nr.bulk_lookup(["diabetes"])
    result = nr.bulk_lookup(["diabetes", "asthma"])

    assert recorder.call_count == 2
    assert recorder.calls[1][1]["json"]["strings"] == ["asthma"]
    assert set(result) == {"diabetes", "asthma"}


def test_bulk_lookup_posts_strings_to_the_bulk_endpoint(nameres):
    nr, recorder = nameres

    nr.bulk_lookup(["diabetes"], limit=5)

    url, kwargs = recorder.calls[0]
    assert url == "https://nameres.example/bulk-lookup"
    # bulk-lookup takes a JSON body keyed `strings`; `lookup` differs on both counts.
    assert kwargs["json"] == {"limit": 5, "strings": ["diabetes"]}
    assert "params" not in kwargs


def test_bulk_lookup_accepts_a_list_of_biolink_types(nameres):
    nr, recorder = nameres

    # /bulk-lookup takes its type filter as a list. Building the cache key from
    # frozenset(params.items()) raised TypeError on it before anything was sent.
    types = ["biolink:Disease", "biolink:PhenotypicFeature"]
    first = nr.bulk_lookup(["diabetes"], biolink_types=types)
    second = nr.bulk_lookup(["diabetes"], biolink_types=list(types))

    assert first == second
    assert recorder.call_count == 1
    assert recorder.calls[0][1]["json"]["biolink_types"] == types, "the list must be sent as given"


def test_lookup_accepts_a_list_valued_param(monkeypatch):
    recorder = Recorder([{"curie": "MONDO:0005148"}])
    monkeypatch.setattr(nameres_module.requests, "post", recorder)
    nr = CachedNameRes("https://nameres.example/")

    # The form tests/nameres/test_nameres_from_gsheet.py sends: a repeated query parameter.
    nr.lookup("diabetes", biolink_type=["biolink:Disease"])
    nr.lookup("diabetes", biolink_type=["biolink:Disease"])
    nr.lookup("diabetes", biolink_type=["biolink:Gene"])

    assert recorder.call_count == 2
    assert recorder.calls[0][1]["params"]["biolink_type"] == ["biolink:Disease"]


def test_lookup_sends_a_query_string_to_the_lookup_endpoint(monkeypatch):
    recorder = Recorder([{"curie": "MONDO:0005148"}])
    monkeypatch.setattr(nameres_module.requests, "post", recorder)
    nr = CachedNameRes("https://nameres.example/")

    result = nr.lookup("diabetes", limit=5)

    url, kwargs = recorder.calls[0]
    assert url == "https://nameres.example/lookup"
    assert kwargs["params"] == {"limit": 5, "string": "diabetes"}
    assert "json" not in kwargs
    # A list of hits, not the {string: hits} mapping bulk_lookup returns.
    assert result == [{"curie": "MONDO:0005148"}]

    assert nr.lookup("diabetes", limit=5) == result
    assert recorder.call_count == 1


@pytest.mark.parametrize("first", ["lookup", "bulk_lookup"])
def test_lookup_and_bulk_lookup_keep_separate_caches(monkeypatch, first):
    """A result from one endpoint is never served as the other's.

    The endpoints are not interchangeable: /lookup filters on `biolink_type`
    and /bulk-lookup on `biolink_types`, each ignoring the other's name, and
    /lookup rejects a too-short query with a 422 where /bulk-lookup returns
    []. So with a shared cache, `bulk_lookup(["diabetes"],
    biolink_type="biolink:Disease")` would cache unfiltered hits for a later
    `lookup()` with the same arguments to return. This test is offline and
    cannot see those differences itself; it checks that the cache keeps the
    endpoints apart, which is what stops them mattering.
    """
    recorder = Recorder(either_endpoint)
    monkeypatch.setattr(nameres_module.requests, "post", recorder)
    nr = CachedNameRes("https://nameres.example/")
    calls = {
        "lookup": lambda: nr.lookup("diabetes", biolink_type="biolink:Disease"),
        "bulk_lookup": lambda: nr.bulk_lookup(["diabetes"], biolink_type="biolink:Disease"),
    }
    second = "bulk_lookup" if first == "lookup" else "lookup"

    calls[first]()
    calls[second]()

    assert [url.rsplit("/", 1)[1] for url, _ in recorder.calls] == [
        first.replace("_", "-"),
        second.replace("_", "-"),
    ], "the second endpoint was answered from the first one's cache entry"


def test_invalidate_query_clears_both_endpoints(monkeypatch):
    recorder = Recorder(either_endpoint)
    monkeypatch.setattr(nameres_module.requests, "post", recorder)
    nr = CachedNameRes("https://nameres.example/")

    nr.lookup("diabetes")
    nr.bulk_lookup(["diabetes", "asthma"])
    nr.invalidate_query("diabetes")
    nr.lookup("diabetes")
    nr.bulk_lookup(["diabetes", "asthma"])

    assert recorder.call_count == 4, "invalidation must drop the entries from both endpoints"
    assert recorder.calls[3][1]["json"]["strings"] == ["diabetes"], "invalidating one query flushed another"


def test_bulk_lookup_does_not_cache_strings_missing_from_the_response(monkeypatch, caplog):
    """A string /bulk-lookup left out is retried, not cached as None.

    Caching None used to hand it back on every later call for that string, to
    callers expecting a list of hits.
    """
    recorder = Recorder({"diabetes": [{"curie": "MONDO:0005015"}]})
    monkeypatch.setattr(nameres_module.requests, "post", recorder)
    nr = CachedNameRes("https://nameres.example/")

    first = nr.bulk_lookup(["diabetes", "asthma"])
    second = nr.bulk_lookup(["diabetes", "asthma"])

    assert first == {"diabetes": [{"curie": "MONDO:0005015"}]}
    assert second == first
    assert recorder.call_count == 2
    assert recorder.calls[1][1]["json"]["strings"] == ["asthma"], "the missing string was not retried"
    assert any("returned no result" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("bad", [[], "diabetes", ("diabetes",)])
def test_bulk_lookup_rejects_bad_input(nameres, bad):
    nr, recorder = nameres

    with pytest.raises(ValueError):
        nr.bulk_lookup(bad)
    assert recorder.call_count == 0


def test_from_url_returns_a_shared_instance_for_nameres(monkeypatch):
    monkeypatch.setattr(nameres_module, "cached_nameres_by_url", {})
    url = "https://nameres-singleton.example/"
    assert CachedNameRes.from_url(url) is CachedNameRes.from_url(url)


def echo_synonyms(kwargs):
    """A NameRes /synonyms response: a record for X:1 and an empty one for anything else."""
    return {
        curie: ({"curie": curie, "names": ["x one"]} if curie == "X:1" else {})
        for curie in kwargs["json"]["preferred_curies"]
    }


def test_synonyms_posts_preferred_curies_and_caches_empty_records(monkeypatch):
    recorder = Recorder(echo_synonyms)
    monkeypatch.setattr(nameres_module.requests, "post", recorder)
    nr = CachedNameRes("https://nameres.example/")

    result = nr.synonyms(["X:1", "Y:1"])

    url, kwargs = recorder.calls[0]
    assert url == "https://nameres.example/synonyms"
    assert kwargs["json"] == {"preferred_curies": ["X:1", "Y:1"]}
    assert result == {"X:1": {"curie": "X:1", "names": ["x one"]}, "Y:1": {}}

    # {} is NameRes's answer for a CURIE it has no clique under, so it is cached too.
    assert nr.synonyms(["Y:1", "X:1"]) == result
    assert recorder.call_count == 1

    nr.synonyms(["X:1", "Z:1"])
    assert recorder.calls[1][1]["json"] == {"preferred_curies": ["Z:1"]}, "cached CURIE was re-requested"


def test_synonyms_leaves_out_a_curie_missing_from_the_response(monkeypatch):
    recorder = Recorder({})
    monkeypatch.setattr(nameres_module.requests, "post", recorder)
    nr = CachedNameRes("https://nameres.example/")

    assert nr.synonyms(["X:1"]) == {}
    nr.synonyms(["X:1"])
    assert recorder.call_count == 2, "a CURIE missing from the response must not be cached"


@pytest.mark.parametrize(
    "response, complaint",
    [
        (["X:1"], "returned a list, not an object of records"),
        ({"X:1": "oops"}, "returned a str for 'X:1', not a record"),
        ({"X:1": {"names": "x one"}}, "'names' for 'X:1' that is not a list of strings"),
        ({"X:1": {"names": ["x one", 1]}}, "'names' for 'X:1' that is not a list of strings"),
    ],
)
def test_synonyms_rejects_a_malformed_response_and_caches_nothing(monkeypatch, response, complaint):
    """A string of names would make a caller's `in` check match substrings, not whole names."""
    recorder = Recorder(response)
    monkeypatch.setattr(nameres_module.requests, "post", recorder)
    nr = CachedNameRes("https://nameres.example/")

    with pytest.raises(ValueError, match=complaint):
        nr.synonyms(["X:1"])
    assert nr.cache == {}


def test_invalidate_query_drops_a_curies_synonyms_record(monkeypatch):
    recorder = Recorder(echo_synonyms)
    monkeypatch.setattr(nameres_module.requests, "post", recorder)
    nr = CachedNameRes("https://nameres.example/")

    nr.synonyms(["X:1"])
    nr.invalidate_query("X:1")
    nr.synonyms(["X:1"])
    assert recorder.call_count == 2
