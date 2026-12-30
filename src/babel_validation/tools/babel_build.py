#
# babel_build.py - ask an old Babel build what NodeNorm would have answered, from the build's own files.
#
# NodeNorm ES holds only the last few Babel releases. For an older one restored from backup, extract()
# reads its compendia/ and conflation/ directories and keeps only the cliques that hold the CURIEs asked
# about, which is small enough to commit, and BuildNodeNorm answers from those. review_drafts.py uses both.
#
# BuildNodeNorm answers as today's NodeNorm would if it had loaded that build, just as asking NodeNorm ES
# for an old release does: Babel's data is the build's, and the rest (how a label is chosen, the Biolink
# Model that a type's ancestors come from) is today's. It follows get_normalized_nodes() and create_node()
# in https://github.com/NCATSTranslator/NodeNormalization/blob/master/node_normalizer/normalizer.py
#
# Three things are never guessed:
#   - Which clique NodeNorm used for a CURIE that the build put in two: readings() gives a service for each.
#   - A CURIE that was not looked for raises NotExtracted. "Not in the extract" is not "not in Babel".
#   - A build whose files are missing, cut short or still being copied is an error, because every CURIE
#     in the missing part would look as if Babel did not have it. A compendium that is absent altogether
#     cannot be told from one that the build never had, so the extract lists those that were read.
#
# Every compendium is read, including any that NodeNorm did not load: it returns nothing for the cell lines
# (CLO) in 2025sep1's CellLine.txt, and BuildNodeNorm would return them.

import copy
import gzip
import itertools
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from babel_validation.services.nodenorm import CONFLATION_FLAGS

BLOCK_BYTES = 1 << 24
# Below this, starting other processes takes longer than reading the files in this one.
PARALLEL_BYTES = 50_000_000
MAX_PROCESSES = 8

# How NodeNorm chooses a label where Babel recorded none, from its config.json.
BOOSTED_TYPE = "biolink:ChemicalEntity"
BOOSTED_PREFIXES = ("DRUGBANK", "DrugCentral", "CHEBI", "MESH", "CHEMBL.COMPOUND", "GTOPDB", "HMDB", "RXCUI", "PUBCHEM.COMPOUND")  # fmt: skip
LONG_LABEL = 15


class NotExtracted(LookupError):
    """Raised for a CURIE that nobody looked for in the build, so that nothing is known about it."""


def _curies_in(record) -> list[str]:
    """The CURIEs in a line of a compendium (a clique) or of a conflation file (a list of cliques' first CURIEs)."""
    return record if isinstance(record, list) else [identifier["i"] for identifier in record["identifiers"]]


def _scan(path: Path, wanted: frozenset[str], block_bytes: int) -> list:
    """The records in a file that hold any of the `wanted` CURIEs, which are in upper case."""
    # A build is tens of gigabytes when decompressed and few lines matter, so look for the quoted CURIE in a
    # whole block at once, and parse only the lines that have one.
    quoted = {curie.encode() for curie in wanted}
    found = []
    with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as file:
        while block := file.read(block_bytes):
            block += file.readline()
            if quoted.isdisjoint(block.upper().split(b'"')):
                continue
            for line in block.splitlines():
                if not quoted.isdisjoint(line.upper().split(b'"')):
                    record = json.loads(line)
                    # The text can also be a label.
                    if any(curie.upper() in wanted for curie in _curies_in(record)):
                        found.append(record)
    return found


def _files(directory: Path, name: str) -> list[Path]:
    """A build's files of one kind, wherever in `directory` the archive put them, in order of name."""
    inside = [path for path in directory.rglob("*") if path.parent.name == name and path.is_file()]
    unfinished = [path.name for path in inside if path.name.startswith(".") and ".txt" in path.name]
    if unfinished:
        sys.exit(f"{directory} is still being copied: it has {unfinished!r}")
    files = [path for path in inside if path.name.endswith((".txt", ".txt.gz"))]
    # Babel also publishes its largest files in numbered parts, beside the whole one.
    parts = {path.name.partition(".txt.")[0] for path in inside if re.search(r"\.txt\.\d+(\.gz)?$", path.name)}
    if in_parts := sorted(parts - {_name(path) for path in files}):
        sys.exit(f"{directory} has only parts of {', '.join(f'{name}.txt' for name in in_parts)}: join them first")
    if not files:
        sys.exit(f"{directory} has no {name}/ directory with .txt or .txt.gz files in it")
    return sorted(files, key=lambda path: path.name)


def _name(path: Path) -> str:
    return path.name.partition(".")[0]


def _scan_all(paths: list[Path], wanted: set[str]) -> list[tuple[str, object]]:
    """Every record that holds a wanted CURIE, with the name of its file."""
    sizes = {path: path.stat().st_size for path in paths}
    # The largest first, so that no process is left with one of them at the end.
    ordered = sorted(paths, key=sizes.get, reverse=True)
    arguments = (ordered, itertools.repeat(frozenset(wanted)), itertools.repeat(BLOCK_BYTES))
    if sum(sizes.values()) < PARALLEL_BYTES:
        results = list(map(_scan, *arguments))
    else:
        with ProcessPoolExecutor(min(MAX_PROCESSES, os.cpu_count() or 1)) as pool:
            results = list(pool.map(_scan, *arguments))
    return [(_name(path), record) for path, records in zip(ordered, results, strict=True) for record in records]


def extract(directory: Path, curies: set[str]) -> dict:
    """What a build holds about these CURIEs: their cliques, and every clique that a conflation joins to one."""
    compendia, conflation_files = _files(directory, "compendia"), _files(directory, "conflation")
    cliques, groups = {}, {}
    wanted, searched = {curie.upper() for curie in curies}, set()
    while wanted - searched:
        # A conflation names a clique by its first CURIE only. So one asked about by another CURIE is not found
        # until its clique is, and the compendia are then read again for the rest of its group.
        for name, group in _scan_all(conflation_files, wanted):
            groups[name, tuple(group)] = group
            wanted |= {curie.upper() for curie in group}
        for name, clique in _scan_all(compendia, wanted - searched):
            kept = [{key: i[key] for key in ("i", "l") if i.get(key)} for i in clique["identifiers"]]
            entry = {"compendium": name, "type": clique["type"], "identifiers": kept}
            if clique.get("preferred_name"):
                entry["preferred_name"] = clique["preferred_name"]
            cliques[name, kept[0]["i"]] = entry
        searched = set(wanted)
        firsts = {first.upper() for _, first in cliques} - searched
        joined = [group for _, group in _scan_all(conflation_files, firsts)] if firsts else []
        wanted |= {curie.upper() for group in joined for curie in group}
    return {
        "looked_for": sorted(curies),
        "compendia": [_name(path) for path in compendia],
        "conflations": {
            _name(path): [group for (name, _), group in sorted(groups.items()) if name == _name(path)]
            for path in conflation_files
        },
        "cliques": [clique for _, clique in sorted(cliques.items())],
    }


def ancestors_in(model: dict, biolink_type: str) -> list[str]:
    """A type and its ancestors in a parsed biolink-model.yaml, as NodeNorm lists them: with mixins, without Entity."""

    def type_of(name: str) -> str:
        return "biolink:" + "".join(word[:1].upper() + word[1:] for word in name.split())

    classes = {type_of(name): body or {} for name, body in model["classes"].items()}
    found = [biolink_type]
    for current in found:
        body = classes.get(current, {})
        parents = [body["is_a"]] if body.get("is_a") else []
        for parent in map(type_of, [*parents, *(body.get("mixins") or [])]):
            if parent not in found:
                found.append(parent)
    return [found_type for found_type in found if found_type != "biolink:Entity"]


class BuildNodeNorm:
    """A NodeNormService that answers from extract()'s record of a build, with its `release` and `ancestors` added."""

    def __init__(self, extracted: dict):
        self.release = extracted["release"]
        self.ancestors = extracted["ancestors"]
        self.looked_for = {curie.upper() for curie in extracted["looked_for"]}
        self.cliques_of = {}
        for clique in extracted["cliques"]:
            for curie in {identifier["i"].upper() for identifier in clique["identifiers"]}:
                self.cliques_of.setdefault(curie, []).append(clique)
        self.clique_of = {curie: cliques[0] for curie, cliques in self.cliques_of.items()}
        self.group_of = {
            name: {curie: group for group in groups for curie in group}
            for name, groups in extracted["conflations"].items()
        }

    def __str__(self):
        return f"the files of Babel {self.release}"

    def readings(self, curies: list[str]) -> list["BuildNodeNorm"]:
        """
        A service for each way of choosing one clique for each of these CURIEs, of which one is self.

        Older builds put some CURIEs in two cliques, and NodeNorm then answered with whichever its loader
        wrote last. The files do not say which that was.
        """
        several = [c for c in dict.fromkeys(curie.upper() for curie in curies) if len(self.cliques_of.get(c, ())) > 1]
        services = []
        for choice in itertools.product(*(self.cliques_of[curie] for curie in several)):
            service = copy.copy(self)
            service.clique_of = self.clique_of | dict(zip(several, choice, strict=True))
            services.append(service)
        return services

    def normalize_curies(self, curies: list[str], **params) -> dict[str, dict | None]:
        return {curie: self.normalize_curie(curie, **params) for curie in curies}

    def normalize_curie(self, curie: str, **params) -> dict | None:
        """The answer, with the conflations whose parameters are true. The build may have no such conflation."""
        if curie.upper() not in self.looked_for:
            raise NotExtracted(curie)
        own = self.clique_of.get(curie.upper())
        if own is None:
            return None
        first = own["identifiers"][0]["i"]
        on = [name for name, flag in CONFLATION_FLAGS.items() if params.get(flag)]
        members = [m for name in on for m in self.group_of.get(name, {}).get(first, ())]
        # A conflation can name a clique that the build then left out.
        cliques = [self.clique_of[m.upper()] for m in dict.fromkeys(members) if m.upper() in self.clique_of] or [own]
        identifiers = [identifier for clique in cliques for identifier in clique["identifiers"]]
        types = [t for clique in cliques for t in self.ancestors.get(clique["type"], [clique["type"]])]
        node = {
            "id": {"identifier": identifiers[0]["i"]},
            "equivalent_identifiers": [
                {"identifier": i["i"]} | ({"label": i["l"]} if i.get("l") else {}) for i in identifiers
            ],
            "type": list(dict.fromkeys(types)),
        }
        label = cliques[0].get("preferred_name") or self._label(cliques, node["type"])
        if label:
            node["id"]["label"] = label
        return node

    @staticmethod
    def _label(cliques: list[dict], types: list[str]) -> str | None:
        """The label NodeNorm chooses, from the first clique that has any, where Babel did not choose one."""
        labelled = next(([i for i in c["identifiers"] if i.get("l")] for c in cliques if any(i.get("l") for i in c["identifiers"])), [])  # fmt: skip
        if BOOSTED_TYPE in types:

            def rank(identifier):
                prefix = identifier["i"].partition(":")[0]
                return BOOSTED_PREFIXES.index(prefix) if prefix in BOOSTED_PREFIXES else len(BOOSTED_PREFIXES)

            labelled = sorted(labelled, key=rank)
        labels = [i["l"] for i in labelled if not i["l"].startswith("CHEMBL")]
        short = [label for label in labels if len(label) <= LONG_LABEL]
        return next(iter(short or labels), None)

    def invalidate_curie(self, curie: str) -> None:
        """Nothing to forget: the answers come from a file."""
