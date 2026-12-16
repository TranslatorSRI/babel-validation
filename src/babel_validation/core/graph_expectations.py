"""The Babel release each environment's knowledge graphs are expected to be on: tests/retriever_graphs.yaml.

Retriever deploys new graphs without telling anybody here, and they can move to an older Babel
release as well as a newer one. This file records what each target is known to serve, so that a
change fails a test and somebody looks at it:

    ci:                                                     # a target in tests/targets.ini
      known_mix: NCATSTranslator/translator-ingests#612     # optional: the issue about the mix
      tier_0: 2026jul22                                     # every graph in the tier
      tier_1:
        release: 2025sep1                                   # every graph not listed below
        except:
          2026jul22: [ctkp, dakp]

`known_mix` says that graphs on more than one Babel release are a reported problem on that
target, so the test for a mix is expected to fail there. It belongs only on a target that has one.

The file is checked in, so it is trusted as tests/targets.ini is, but nothing in it is ignored: an
unknown key, a missing tier or a name that is not a Babel release is an error. What Retriever sent
is untrusted, and is escaped in everything returned from here. docs/release-triage.md says when to
change the file.
"""

import json
import re
from dataclasses import dataclass, field

import yaml

from ..services.retriever import TIERS, count_releases
from ..services.service_checks import truncated_repr
from ..sources.github.github_issues_test_cases import _NoAliasSafeLoader
from .babel_release import babel_release_date

# What messages call the file.
GRAPH_EXPECTATIONS_FILE = "tests/retriever_graphs.yaml"

_TIER_KEYS = {f"tier_{tier}": tier for tier in TIERS}
# "org/repo#N". Each part is a disjoint character class or a literal, so nothing backtracks.
_ISSUE_ID_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+")
# A graph name that YAML reads back as itself without quotes.
_PLAIN_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")


class GraphExpectationsError(ValueError):
    """tests/retriever_graphs.yaml could not be read, or holds something the loader rejects."""


@dataclass(frozen=True)
class TierExpectation:
    """The Babel release every graph in a tier should be on, and the graphs that differ from it."""

    release: str
    exceptions: dict[str, str] = field(default_factory=dict)  # graph name -> release

    def release_of(self, graph_name: str) -> str:
        """The release the named graph should be on, whether or not the file mentions it."""
        return self.exceptions.get(graph_name, self.release)


@dataclass(frozen=True)
class GraphExpectations:
    """One target's entry: what each tier should be on, and the issue about its mix, if it has one."""

    tiers: dict[int, TierExpectation]
    known_mix: str | None = None

    def differences(self, graphs) -> list[str]:
        """
        Compare the graphs a target serves with this entry.

        :param graphs: Every KnowledgeGraph in every tier.
        :return: A line per graph on another release, and per graph the entry lists as an
            exception that the tier does not have. Empty if the entry is right.
        """
        lines = []
        for tier, expected in self.tiers.items():
            in_tier = [graph for graph in graphs if graph.tier == tier]
            for graph in in_tier:
                release = expected.release_of(graph.name)
                if graph.babel_release != release:
                    lines.append(
                        f"Tier {tier} {truncated_repr(graph.name)} is on {truncated_repr(graph.babel_version)}, "
                        f"not {release!r}"
                    )
            names = {graph.name for graph in in_tier}
            lines += [f"Tier {tier} has no graph named {name!r}" for name in expected.exceptions if name not in names]
        return lines


def render_entry(target: str, graphs, known_mix: str | None = None) -> str:
    """
    Write the entry that describes what a target serves now, to paste over its old one.

    :param target: The target's name.
    :param graphs: Every KnowledgeGraph in every tier, each with a readable Babel release.
    :param known_mix: The issue in the target's current entry, kept only if there is still a mix.
    :return: The entry as YAML.
    """
    lines = [f"{target}:"]
    if known_mix and len(count_releases(graphs)) > 1:
        lines.append(f"  known_mix: {known_mix}")
    for tier in TIERS:
        in_tier = [graph for graph in graphs if graph.tier == tier]
        counts = count_releases(in_tier)
        # The release most graphs are on, so the list of exceptions is the shorter one. max()
        # returns the first of equals, and the newest release comes first.
        usual = max(counts, key=counts.get)
        if len(counts) == 1:
            lines.append(f"  tier_{tier}: {usual}")
            continue
        lines += [f"  tier_{tier}:", f"    release: {usual}", "    except:"]
        for release in counts:
            if release != usual:
                names = sorted({graph.name for graph in in_tier if graph.babel_release == release})
                lines.append(f"      {release}: [{', '.join(_yaml_name(name) for name in names)}]")
    return "\n".join(lines) + "\n"


def _yaml_name(name: str) -> str:
    # YAML reads an unquoted `no` or `null` as something other than a string. A JSON string is
    # also a YAML one, with every non-ASCII and control character but DEL escaped.
    if _PLAIN_NAME_RE.fullmatch(name) and yaml.safe_load(name) == name:
        return name
    return json.dumps(name).replace("\x7f", "\\u007f")


def load_graph_expectations(path) -> dict[str, GraphExpectations]:
    """
    Read and check an expected-graphs file.

    :param path: The file, normally tests/retriever_graphs.yaml.
    :return: Each target's entry, by target name.
    :raises GraphExpectationsError: If the file cannot be read, or anything in it is rejected.
    """
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise GraphExpectationsError(f"{path} could not be read: {e}") from e
    return parse_graph_expectations(text, source=str(path))


def parse_graph_expectations(text: str, source: str = GRAPH_EXPECTATIONS_FILE) -> dict[str, GraphExpectations]:
    """
    Check the text of an expected-graphs file and return each target's entry.

    :param text: The file's YAML.
    :param source: What to call the file in error messages.
    :raises GraphExpectationsError: On anything not described in this module's docstring.
    """

    def fail(where, problem):
        raise GraphExpectationsError(f"{source}: {where}: {problem}")

    def mapping(value, where, allowed=None):
        if not isinstance(value, dict) or not value:
            fail(where, f"must be a mapping with something in it, not {value!r}")
        for key in value:
            if not isinstance(key, str) or (allowed is not None and key not in allowed):
                fail(where, f"unknown key {key!r}" + (f" (expected one of {sorted(allowed)})" if allowed else ""))
        return value

    def release(value, where):
        if not babel_release_date(value):
            fail(where, f"{value!r} is not a Babel release such as '2026jul22'")
        return value

    def tier(value, where):
        if not isinstance(value, dict):
            return TierExpectation(release(value, where))
        mapping(value, where, {"release", "except"})
        usual = release(value.get("release"), f"{where}.release")
        exceptions = {}
        if "except" in value:
            for other, names in mapping(value["except"], f"{where}.except").items():
                at = f"{where}.except.{other}"
                if release(other, at) == usual:
                    fail(at, "is the tier's own 'release', so its graphs are not exceptions")
                if not isinstance(names, list) or not names:
                    fail(at, f"must be a list of graph names, not {names!r}")
                for name in names:
                    if not isinstance(name, str):
                        fail(at, f"{name!r} is not a graph name")
                    if name in exceptions:
                        fail(at, f"{name!r} is listed twice")
                    exceptions[name] = other
        return TierExpectation(usual, exceptions)

    try:
        data = yaml.load(text, Loader=_NoAliasSafeLoader)
    except yaml.YAMLError as e:
        raise GraphExpectationsError(f"{source}: not valid YAML: {str(e)[:500]}") from e

    expectations = {}
    for target, entry in mapping(data, "the file").items():
        mapping(entry, target, {"known_mix", *_TIER_KEYS})
        known_mix = entry.get("known_mix")
        if "known_mix" in entry and not (isinstance(known_mix, str) and _ISSUE_ID_RE.fullmatch(known_mix)):
            fail(f"{target}.known_mix", f"must be an issue such as 'org/repo#1', not {known_mix!r}")
        tiers = {}
        for key, number in _TIER_KEYS.items():
            if key not in entry:
                fail(target, f"needs {key!r}")
            tiers[number] = tier(entry[key], f"{target}.{key}")
        expectations[target] = GraphExpectations(tiers, known_mix)
    return expectations
