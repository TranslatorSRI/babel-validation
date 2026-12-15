"""
Cached client for the NameRes ``bulk-lookup`` and ``lookup`` APIs.

Caching model
-------------
Each response is stored under the key
``(endpoint, query, params_key(params))``, where ``params_key()`` freezes any
list-valued parameter so it can be hashed.  Entries are never evicted
automatically; call ``invalidate_query()`` to force a fresh lookup for a
specific query string.

``lookup()`` and ``bulk_lookup()`` keep separate entries, because the two
endpoints do not answer the same request the same way, so a result from one is
not a valid answer for the other.  As of NameRes in 2026-11
(``api/server.py``):

- They name the type filter differently -- ``biolink_type`` on ``/lookup``,
  ``biolink_types`` on ``/bulk-lookup`` -- and each silently ignores the other
  name, so the same keyword arguments filter on one endpoint and not the other.
- ``/lookup`` rejects a query shorter than NameRes's minimum length with an
  HTTP 422, where ``/bulk-lookup`` returns an empty list for it.

They used to share one keyspace, on the premise that equal parameters gave
equal hits.  Both differences above broke that, and a ``bulk_lookup()`` could
then hand unfiltered hits, or an ``[]`` in place of an error, to a later
``lookup()``.  Do not merge them again.

Cache-warming pattern
---------------------
When you need to look up many query strings for the same logical task, call
``bulk_lookup()`` once with the full list.  That issues a single HTTP POST to
the ``bulk-lookup`` endpoint and populates the cache.  Subsequent
``bulk_lookup()`` calls for any subset of those queries are served from cache.
This does not warm ``lookup()``, for the reasons above.

Endpoint differences
--------------------
``bulk_lookup()`` targets ``/bulk-lookup`` and sends the query list as a JSON
body.  ``lookup()`` targets the separate ``/lookup`` endpoint and sends its
parameters as a URL query string.  Their return types differ accordingly --
a ``{query: hits}`` mapping against a bare list of hits.
"""

import logging
import time
from typing import Protocol

import requests

from babel_validation.services import params_key

cached_nameres_by_url = {}

# The first element of every cache key, recording which endpoint produced the entry.
LOOKUP = "lookup"
BULK_LOOKUP = "bulk-lookup"
SYNONYMS = "synonyms"


class NameResService(Protocol):
    """Interface that callers should depend on.

    Type parameters against this Protocol rather than ``CachedNameRes``
    directly so that a future drop-in library replacement requires no caller
    changes.
    """

    # The mapping can lack a query that NameRes left out of its response; see
    # CachedNameRes.bulk_lookup().
    def bulk_lookup(self, queries: list[str], **params) -> dict[str, dict]: ...
    def lookup(self, query: str, **params) -> list[dict]: ...
    # Like bulk_lookup(), the mapping can lack a CURIE NameRes left out of its response.
    def synonyms(self, curies: list[str]) -> dict[str, dict]: ...
    def invalidate_query(self, query: str) -> None: ...


class CachedNameRes:
    def __init__(self, nameres_url: str):
        self.nameres_url = nameres_url
        self.logger = logging.getLogger(str(self))
        self.cache = {}

    def __str__(self):
        return f"CachedNameRes({self.nameres_url})"

    @staticmethod
    def from_url(nameres_url: str) -> "CachedNameRes":
        """Return the singleton ``CachedNameRes`` for *nameres_url*.

        The singleton ensures that cache entries accumulated during one part of
        a test run are reused by later parts that share the same URL.  Prefer
        this over direct construction unless you explicitly want a fresh cache.
        """
        if nameres_url not in cached_nameres_by_url:
            cached_nameres_by_url[nameres_url] = CachedNameRes(nameres_url)
        return cached_nameres_by_url[nameres_url]

    def bulk_lookup(self, queries: list[str], **params) -> dict[str, dict]:
        """Look up *queries* in bulk, returning a ``{query: result}`` mapping.

        Already-cached queries are served from the cache; the remainder are
        fetched from NameRes in a single HTTP POST to ``bulk-lookup``.
        The response is merged with the cached results before returning.

        *queries* must be a non-empty list — the NameRes API rejects empty
        requests, so this method raises ``ValueError`` immediately.

        The mapping can lack some of *queries*: a string NameRes leaves out of
        its response is logged as a warning and left out of the result, so use
        ``result.get(query)`` rather than ``result[query]`` unless you have
        checked.  Such a string is not cached either, so every later call asks
        NameRes for it again (and warns again).  ``/bulk-lookup`` answers every
        string it is sent, so this should not happen; caching it as ``None``
        instead used to hand ``None`` back forever to callers expecting a list
        of hits.

        Use this as the cache-warming call; subsequent ``bulk_lookup()`` calls
        for any subset of these queries will be free.
        """
        if not queries:
            raise ValueError(f"queries must not be empty when calling bulk_lookup({queries}, {params}) on {self}")
        if not isinstance(queries, list):
            raise ValueError(f"queries must be a list when calling bulk_lookup({queries}, {params}) on {self}")

        time_started = time.time_ns()
        key = params_key(params)
        queries_set = set(queries)
        cached_queries = {q for q in queries_set if (BULK_LOOKUP, q, key) in self.cache}
        queries_to_be_queried = queries_set - cached_queries

        result = {}
        if queries_to_be_queried:
            api_params = dict(params)
            api_params["strings"] = list(queries_to_be_queried)

            self.logger.debug("Called NameRes %s with params %s", self, api_params)
            response = requests.post(self.nameres_url + "bulk-lookup", json=api_params, timeout=30)
            response.raise_for_status()
            result = response.json()

            # /bulk-lookup answers every string it is sent, so a missing one means a response we
            # do not understand. Leave it out of the result and the cache rather than caching
            # None, which would be handed back forever as if it were a list of hits.
            missing = queries_to_be_queried - result.keys()
            if missing:
                self.logger.warning(
                    "NameRes %s returned no result for %d of %d strings, e.g. %r; not caching them",
                    self,
                    len(missing),
                    len(queries_to_be_queried),
                    sorted(missing)[0][:100],
                )
            for query in queries_to_be_queried - missing:
                self.cache[(BULK_LOOKUP, query, key)] = result[query]

        for query in cached_queries:
            result[query] = self.cache[(BULK_LOOKUP, query, key)]

        time_taken_sec = (time.time_ns() - time_started) / 1e9
        self.logger.info(
            "Looked up %d queries (with %d cached) with params %s on %s in %.3fs",
            len(queries_to_be_queried),
            len(cached_queries),
            params,
            self,
            time_taken_sec,
        )

        return result

    def lookup(self, query: str, **params) -> list[dict]:
        """Look up a single *query* string via the NameRes ``/lookup`` endpoint.

        This targets a different endpoint from ``bulk_lookup()`` — parameters
        are sent as URL query string fields, and the response is a list of
        result dicts rather than a mapping.  Results are cached per
        ``(query, params)`` combination, separately from ``bulk_lookup()``'s:
        the two endpoints can answer the same parameters differently (see the
        module docstring), so neither serves the other from cache.

        This method does NOT delegate to ``bulk_lookup()``, for the same
        reason.  To cache-warm for single lookups, call this method upfront.
        """
        cache_key = (LOOKUP, query, params_key(params))
        if cache_key in self.cache:
            return self.cache[cache_key]

        api_params = dict(params)
        api_params["string"] = query
        self.logger.debug("Querying NameRes with params %s", api_params)

        response = requests.post(self.nameres_url + "lookup", params=api_params, timeout=30)
        response.raise_for_status()
        result = response.json()

        self.cache[cache_key] = result
        return result

    def synonyms(self, curies: list[str]) -> dict[str, dict]:
        """Return NameRes's record for each of *curies* from ``/synonyms``, as ``{curie: record}``.

        A record holds the clique's ``preferred_name``, its ``names`` (every synonym NameRes
        indexes for it), ``types`` and ``taxa``. **A CURIE that is not a clique's preferred
        identifier gets an empty record, ``{}``**, even if NodeNorm knows it: NameRes indexes
        cliques only under their preferred CURIE. So normalize a CURIE through NodeNorm before
        asking, and treat ``{}`` as "no record" rather than "no synonyms".

        Records are cached per CURIE (``{}`` included), and only the uncached CURIEs are sent,
        in one POST. As with ``bulk_lookup()``, a CURIE missing from the response is warned
        about and left out of both the result and the cache, so use ``result.get(curie)``.

        The response's shape is checked before anything is cached: it must be an object, each
        record an object, and each record's ``names`` (when present) a list of strings. Anything
        else raises ``ValueError`` and caches nothing. Otherwise a stray ``"names": "abc"``
        would turn a caller's ``in`` check into a substring match, and a malformed record would
        be handed back from the cache for the rest of the run.
        """
        if not curies:
            raise ValueError(f"curies must not be empty when calling synonyms({curies}) on {self}")
        if not isinstance(curies, list):
            raise ValueError(f"curies must be a list when calling synonyms({curies}) on {self}")

        key = params_key({})
        to_query = sorted({c for c in curies if (SYNONYMS, c, key) not in self.cache})
        if to_query:
            self.logger.debug("Called NameRes %s /synonyms for %s", self, to_query)
            response = requests.post(self.nameres_url + "synonyms", json={"preferred_curies": to_query}, timeout=30)
            response.raise_for_status()
            result = response.json()
            self._check_synonyms_response(result)

            missing = set(to_query) - result.keys()
            if missing:
                self.logger.warning(
                    "NameRes %s returned no /synonyms entry for %d of %d CURIEs, e.g. %r; not caching them",
                    self,
                    len(missing),
                    len(to_query),
                    sorted(missing)[0][:100],
                )
            for curie in set(to_query) - missing:
                self.cache[(SYNONYMS, curie, key)] = result[curie]

        return {c: self.cache[(SYNONYMS, c, key)] for c in curies if (SYNONYMS, c, key) in self.cache}

    def _check_synonyms_response(self, result) -> None:
        """Raise ValueError if a ``/synonyms`` response is not ``{curie: record}`` as documented.

        The messages name only types and our own (already validated) CURIEs, never the
        service's text, so nothing it returned reaches a log or a pytest report unescaped.
        """
        if not isinstance(result, dict):
            raise ValueError(f"NameRes {self} /synonyms returned a {type(result).__name__}, not an object of records")
        for curie, record in result.items():
            if not isinstance(record, dict):
                raise ValueError(
                    f"NameRes {self} /synonyms returned a {type(record).__name__} for {curie[:100]!r}, not a record"
                )
            names = record.get("names")
            if names is not None and not (isinstance(names, list) and all(isinstance(n, str) for n in names)):
                raise ValueError(
                    f"NameRes {self} /synonyms returned 'names' for {curie[:100]!r} that is not a list of strings"
                )

    def invalidate_query(self, query: str) -> None:
        """Remove all cached results for *query* (across every param variant and every endpoint).

        The next call to ``lookup()`` or ``bulk_lookup()`` for this query string, or to
        ``synonyms()`` for it as a CURIE, will issue a fresh HTTP request. Lookup queries and
        ``/synonyms`` CURIEs share the second slot of the cache key, so invalidating a string
        that is both (a CURIE someone also searched for) drops both.
        """
        keys_to_delete = [k for k in self.cache if k[1] == query]
        for k in keys_to_delete:
            del self.cache[k]
