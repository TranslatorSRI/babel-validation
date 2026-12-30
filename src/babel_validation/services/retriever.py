"""Which Babel release each of Translator's knowledge graphs was built on, from Retriever.

NodeNorm and NameRes serving a new Babel release does not put it in front of Translator's users:
results come from knowledge graphs whose nodes were normalized when the graph was built. Retriever
serves those graphs in tiers, and describes the ones it has deployed at `/metadata/tier_<N>`:

- Tier 0 is one graph, merged from all the sources. Its release is `translator:babelVersion`.
- Tier 1 is one graph per source, in an object keyed by a deployment-specific name such as
  `ctd_20261015_ci_9e0eed3c`. Each graph's release is its `release.babel_version`, not the key in
  its `graph` block, which is `translator:babelVersion` in most graphs but `babelVersion` in some
  (`diseases`, `gene2phenotype` and `geneticskp` on 2026-12-16).

Tier 2 answered 501 ("not yet implemented") on 2026-12-16, so it is not in TIERS.

Only the parsing is here, without pytest, so that the dashboard's report and the tests read the
metadata alike. Tests should call `babel_validation.services.service_checks.get_graphs()`. The
metadata is untrusted: a KnowledgeGraph holds what Retriever sent, so escape it before showing it.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Any

from babel_validation.core.babel_release import babel_release_date

TIERS = (0, 1)

# How long to wait for a tier's metadata. Each is 2.5 to 3 MB, and took under a second from every
# deployment in 2026-12.
METADATA_TIMEOUT_SECONDS = 30


class RetrieverMetadataError(ValueError):
    """A tier's metadata is not in the shape described in this module's docstring."""


@dataclass(frozen=True)
class KnowledgeGraph:
    """One graph in a tier, with its fields as Retriever reported them: None if it did not."""

    tier: int
    name: str
    babel_version: Any = None
    version: Any = None
    biolink_version: Any = None
    build_date: Any = None

    @property
    def babel_release(self) -> str | None:
        """The Babel release the graph was built on, or None if babel_version does not name one."""
        return self.babel_version if babel_release_date(self.babel_version) else None


def metadata_url(retriever_url: str, tier: int) -> str:
    """
    :param retriever_url: A Retriever's base URL, from targets.ini.
    :param tier: One of TIERS.
    :return: The URL of that tier's metadata.
    """
    return f"{retriever_url.rstrip('/')}/metadata/tier_{tier}"


def parse_tier(tier: int, metadata) -> list[KnowledgeGraph]:
    """
    Return the graphs a tier's metadata describes, in the order it gives them.

    A graph whose Babel release is missing or malformed is returned like any other, with a
    babel_release of None. Leaving it out would let the rest of the tier stand for all of it.

    :param tier: One of TIERS.
    :param metadata: The parsed JSON of /metadata/tier_<tier>.
    :return: At least one graph.
    :raises RetrieverMetadataError: If the metadata is not an object, or describes no graphs.
    """
    if tier not in TIERS:
        raise ValueError(f"tier must be one of {TIERS}, not {tier!r}")
    if not isinstance(metadata, dict):
        raise RetrieverMetadataError(f"Tier {tier} metadata is a {type(metadata).__name__}, not an object")
    if tier == 0:
        # An object with neither key is an error body, or a tier in another shape, rather than a
        # graph that does not state its release.
        if "name" not in metadata and "translator:babelVersion" not in metadata:
            raise RetrieverMetadataError("Tier 0 metadata does not describe a graph")
        return [
            KnowledgeGraph(
                tier=0,
                name=_name(metadata.get("name"), "tier_0"),
                babel_version=metadata.get("translator:babelVersion"),
                version=metadata.get("version"),
                biolink_version=metadata.get("translator:biolinkVersion"),
                build_date=metadata.get("dateCreated"),
            )
        ]

    releases = {key: value.get("release") for key, value in metadata.items() if isinstance(value, dict)}
    # One graph without a release block is that graph's problem; none with one means this is not
    # a tier of graphs at all (an error body, or tier 0's shape).
    if not any(isinstance(release, dict) for release in releases.values()):
        raise RetrieverMetadataError("Tier 1 metadata does not describe any graphs")
    graphs = []
    for key in metadata:
        release = releases.get(key)
        if not isinstance(release, dict):
            release = {}
        graphs.append(
            KnowledgeGraph(
                tier=1,
                name=_name(release.get("source"), key),
                babel_version=release.get("babel_version"),
                version=release.get("release_version"),
                biolink_version=release.get("biolink_version"),
                build_date=release.get("build_date"),
            )
        )
    return graphs


def _name(name, default: str) -> str:
    return name if isinstance(name, str) and name.strip() else default


def count_releases(graphs) -> dict[str | None, int]:
    """
    How many graphs were built on each Babel release.

    :param graphs: KnowledgeGraphs, from any tiers.
    :return: A count per release, newest release first. Graphs whose release could not be read
        are counted under None, last.
    """
    counts = Counter(graph.babel_release for graph in graphs)
    readable = sorted(
        (release for release in counts if release is not None),
        key=lambda release: (babel_release_date(release), release),
        reverse=True,
    )
    return {release: counts[release] for release in readable + [None] if release in counts}
