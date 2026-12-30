"""
Cached client for the NodeNorm ``get_normalized_nodes`` API.

Caching model
-------------
Each response is stored under the key ``(curie, params_key(params))``.
Entries are never evicted automatically; call ``invalidate_curie()`` to force
a fresh lookup for a specific identifier.

Cache-warming pattern
---------------------
When you need to normalize many CURIEs for the same logical task (e.g. all
CURIEs referenced in a GitHub issue), call ``normalize_curies()`` once with
the full list.  That issues a single HTTP request and populates the cache.
Subsequent ``normalize_curie()`` calls for any of those identifiers return
immediately from cache — no additional HTTP traffic.
"""

import logging
import time
from collections.abc import Collection
from typing import Protocol

import requests

from babel_validation.services import params_key

cached_node_norms_by_url = {}

# The conflations NodeNorm can apply, as Babel names them, and the get_normalized_nodes parameter
# that turns each on.
CONFLATION_FLAGS = {"GeneProtein": "conflate", "DrugChemical": "drug_chemical_conflate"}


class NodeNormService(Protocol):
    """Interface that callers should depend on.

    Type parameters against this Protocol rather than ``CachedNodeNorm``
    directly so that a future drop-in library replacement requires no caller
    changes.
    """

    def normalize_curies(self, curies: list[str], **params) -> dict[str, dict | None]: ...
    def normalize_curie(self, curie: str, **params) -> dict | None: ...
    def invalidate_curie(self, curie: str) -> None: ...


class CachedNodeNorm:
    def __init__(self, nodenorm_url: str):
        self.nodenorm_url = nodenorm_url
        self.logger = logging.getLogger(str(self))
        self.cache = {}

    def __str__(self):
        return f"CachedNodeNorm({self.nodenorm_url})"

    @staticmethod
    def from_url(nodenorm_url: str) -> "CachedNodeNorm":
        """Return the singleton ``CachedNodeNorm`` for *nodenorm_url*.

        The singleton ensures that cache entries accumulated during one part of
        a test run are reused by later parts that share the same URL.  Prefer
        this over direct construction unless you explicitly want a fresh cache.
        """
        if nodenorm_url not in cached_node_norms_by_url:
            cached_node_norms_by_url[nodenorm_url] = CachedNodeNorm(nodenorm_url)
        return cached_node_norms_by_url[nodenorm_url]

    def normalize_curies(self, curies: list[str], **params) -> dict[str, dict | None]:
        """Normalize *curies* in bulk, returning a ``{curie: result}`` mapping.

        Already-cached CURIEs are served from the cache; the remainder are
        fetched from NodeNorm in a single HTTP POST to ``get_normalized_nodes``
        and cached.  The return value is then assembled from the cache.

        *curies* must be a non-empty list — the NodeNorm API rejects empty
        requests, so this method raises ``ValueError`` immediately.

        The returned dict has exactly one entry per requested CURIE, in the
        order requested, with a value of ``None`` for CURIEs NodeNorm could not
        resolve or silently omitted from its response.  Callers may therefore
        iterate it and trust that every CURIE they asked about is represented.
        Use this as the cache-warming call; subsequent ``normalize_curie()``
        calls for these identifiers will be free.
        """
        if not curies:
            raise ValueError(f"curies must not be empty when calling normalize_curies({curies}, {params}) on {self}")
        if not isinstance(curies, list):
            raise ValueError(f"curies must be a list when calling normalize_curies({curies}, {params}) on {self}")

        time_started = time.time_ns()
        key = params_key(params)
        curies_set = set(curies)
        cached_curies = {c for c in curies_set if (c, key) in self.cache}
        curies_to_be_queried = curies_set - cached_curies

        # Make query.
        if curies_to_be_queried:
            api_params = dict(params)
            api_params["curies"] = list(curies_to_be_queried)

            self.logger.debug("Called NodeNorm %s with params %s", self, api_params)
            response = requests.post(self.nodenorm_url + "get_normalized_nodes", json=api_params, timeout=30)
            response.raise_for_status()
            result = response.json()

            for curie in curies_to_be_queried:
                self.cache[(curie, key)] = result.get(curie, None)

        time_taken_sec = (time.time_ns() - time_started) / 1e9
        self.logger.info(
            "Normalizing %d CURIEs %s (with %d CURIEs cached) with params %s on %s in %.3fs",
            len(curies_to_be_queried),
            curies_to_be_queried,
            len(cached_curies),
            params,
            self,
            time_taken_sec,
        )

        # Build the result from *curies*, not from the response: NodeNorm may
        # silently omit a requested CURIE, and a missing key is invisible to a
        # caller that iterates the returned dict. Every CURIE is in the cache by
        # this point, either from a previous call or from the loop above.
        return {curie: self.cache[(curie, key)] for curie in curies}

    def normalize_curie(self, curie: str, **params) -> dict | None:
        """Normalize a single *curie*, returning the NodeNorm result or ``None``.

        Checks the cache first; on a miss, delegates to ``normalize_curies()``
        (one HTTP call) and returns the result.  If you expect to normalize many
        CURIEs, call ``normalize_curies()`` upfront so this method never makes
        an HTTP call.

        Uses ``.get()`` rather than direct indexing so that a NodeNorm response
        that silently omits a requested CURIE returns ``None`` instead of
        raising ``KeyError``.
        """
        cache_key = (curie, params_key(params))
        if cache_key in self.cache:
            return self.cache[cache_key]
        return self.normalize_curies([curie], **params).get(curie)

    def invalidate_curie(self, curie: str) -> None:
        """Remove all cached results for *curie* (across every param variant).

        The next call to ``normalize_curie()`` or ``normalize_curies()`` for
        this identifier will issue a fresh HTTP request.
        """
        keys_to_delete = [k for k in self.cache if k[0] == curie]
        for k in keys_to_delete:
            del self.cache[k]


class ConflatedNodeNorm:
    """A NodeNormService that asks *nodenorm* every question with one set of conflations.

    Every request names every conflation, on or off. One left out takes the server's default,
    which deployments do not agree on: see biothings/NodeNormalizationAPI#63 (Elasticsearch) and
    NCATSTranslator/NodeNormalization#398 (Redis).

    Answers are cached by the service it wraps, separately for each set of conflations. Its
    ``str()`` names the conflations, so a message that names the service says what was asked.
    """

    def __init__(self, nodenorm: NodeNormService, conflations: Collection[str]):
        """:param conflations: the names from CONFLATION_FLAGS to turn on; the rest are turned off."""
        unknown = set(conflations) - set(CONFLATION_FLAGS)
        if unknown:
            raise ValueError(f"Unknown conflations {sorted(unknown)!r}, expected some of {list(CONFLATION_FLAGS)}")
        self.nodenorm = nodenorm
        self.conflations = frozenset(conflations)
        self._flags = {flag: name in self.conflations for name, flag in CONFLATION_FLAGS.items()}

    def __str__(self):
        # As a BabelTest writes it (assertions/README.md, "Choosing Conflations").
        names = [name for name in CONFLATION_FLAGS if name in self.conflations]
        return f"{self.nodenorm} [conflations={'+'.join(names) or 'none'}]"

    def normalize_curies(self, curies: list[str], **params) -> dict[str, dict | None]:
        return self.nodenorm.normalize_curies(curies, **self._flags, **params)

    def normalize_curie(self, curie: str, **params) -> dict | None:
        return self.nodenorm.normalize_curie(curie, **self._flags, **params)

    def invalidate_curie(self, curie: str) -> None:
        self.nodenorm.invalidate_curie(curie)


class ReleaseNodeNorm:
    """A NodeNormService that asks *nodenorm* every question about one Babel release.

    Only the Elasticsearch NodeNorm can answer: the Redis one holds a single release and ignores
    ``babel_version``, so check offered_babel_releases() in service_checks.py first. The release is
    Babel's data only. Everything else, such as the Biolink Model whose ancestors a node's types
    are given, is what the deployment runs today, not what it ran when that release was current.
    """

    def __init__(self, nodenorm: NodeNormService, babel_version: str):
        self.nodenorm = nodenorm
        self.babel_version = babel_version

    def __str__(self):
        return f"{self.nodenorm} [babel_version={self.babel_version}]"

    def normalize_curies(self, curies: list[str], **params) -> dict[str, dict | None]:
        return self.nodenorm.normalize_curies(curies, babel_version=self.babel_version, **params)

    def normalize_curie(self, curie: str, **params) -> dict | None:
        return self.nodenorm.normalize_curie(curie, babel_version=self.babel_version, **params)

    def invalidate_curie(self, curie: str) -> None:
        self.nodenorm.invalidate_curie(curie)
