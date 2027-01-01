#
# babel_names.py - what an identifier is called, for one that Babel's output has no name for.
#
# Babel leaves out identifiers that it does not want in a clique (a CHEBI role, a UMLS concept whose names
# are all obsolete), and lists others without a name. But a person judging an assertion about one needs to
# know what it is. find_names() looks in the babel_downloads/ directory of a Babel checkout that has been
# run, which has what Babel read rather than what it wrote:
#   - */labels, one file of names for each vocabulary, then common/ubergraph/labels
#   - UMLS/MRCONSO.RRF, every name in UMLS, for the UMLS concepts that Babel dropped and for the
#     vocabularies that Babel makes no label file for (UMLS_SOURCES)
# review_drafts.py saves the names it needs, because few people have these files.
#
# UMLS says which names are under a licence (SRL, its "source restriction level"), and what this finds is
# meant to be committed to a public repository. So a name with any restriction is used only if a public
# report already gives it for that identifier.
#

import re
import sys
from pathlib import Path

UBERGRAPH_LABELS = "common/ubergraph/labels"
MRCONSO = "UMLS/MRCONSO.RRF"
# What UMLS calls the vocabularies that identifiers with these prefixes are from.
UMLS_SOURCES = {"RXCUI": "RXNORM", "OMIM": "OMIM", "MEDDRA": "MDR", "DRUGBANK": "DRUGBANK", "SNOMEDCT": "SNOMEDCT_US"}
# Which of a vocabulary's own names to use, by UMLS term type, best first: preferred terms, then
# RxNorm's ingredients, brands and products, whose PSN is the name it prescribes for display.
TERM_TYPES = ("PT", "IN", "BN", "PSN", "SCD", "SBD", "SCDF", "SBDF", "SCDG")


def _add_labels(path: Path, source: str, wanted: dict[str, str], found: dict) -> None:
    with path.open(encoding="utf8") as file:
        for line in file:
            curie, _, name = line.rstrip("\n").partition("\t")
            asked = wanted.get(curie.upper())
            if asked and asked not in found and name and name != curie.partition(":")[2]:
                found[asked] = {"name": name, "source": source}


def _add_umls_names(path: Path, wanted: dict[str, str], reports: list[str], found: dict) -> None:
    concepts, codes = {}, {}
    for key, asked in wanted.items():
        prefix, _, local = key.partition(":")
        if prefix == "UMLS":
            concepts[local] = asked
        elif prefix in UMLS_SOURCES:
            codes[UMLS_SOURCES[prefix], local] = asked
    best = {}
    with path.open(encoding="utf8") as file:
        for line in file:
            fields = line.split("|")
            cui, language, status, form, is_preferred = fields[0], fields[1], fields[2], fields[4], fields[6]
            source, term_type, code, name, restriction, suppress = fields[11:17]
            if language != "ENG":
                continue
            # UMLS's own order of preference, among all of a concept's names or one vocabulary's.
            preference = (status != "P", form != "PF", is_preferred != "Y")
            candidates = []
            if cui in concepts:
                candidates.append((concepts[cui], cui, preference))
            if (source, code) in codes:
                rank = TERM_TYPES.index(term_type) if term_type in TERM_TYPES else len(TERM_TYPES)
                candidates.append((codes[source, code], code, (rank, *preference)))
            for asked, local, order in candidates:
                if restriction != "0" and not _given_in(reports, local, name):
                    continue
                order = (suppress != "N", *order)
                if asked not in best or order < best[asked][0]:
                    best[asked] = (order, {"name": name, "source": f"{MRCONSO} ({source})"})
    found.update({asked: entry for asked, (_, entry) in best.items()})


def _given_in(reports: list[str], local: str, name: str) -> bool:
    """Whether a line of the reports has both an identifier, without its prefix, and this name for it."""
    both = [re.compile(rf"(?<!\w){re.escape(words)}(?!\w)", re.IGNORECASE) for words in (local, name)]
    return any(all(pattern.search(line) for pattern in both) for line in reports)


def find_names(downloads: Path, curies: set[str], reports: str) -> dict[str, dict]:
    """
    For each of these CURIEs that Babel's downloads name, its `name` and the `source` of it.

    :param reports: the text of public reports, and nothing that was written from these names: a name that
        is under a licence is used if this gives it. See the comment at the top of this file.
    """
    needed = [UBERGRAPH_LABELS, MRCONSO]
    missing = [name for name in needed if not (downloads / name).is_file()]
    if missing:
        sys.exit(f"{downloads} is not the babel_downloads/ of a finished Babel run: it has no {', '.join(missing)}")
    wanted, found = {curie.upper(): curie for curie in curies}, {}
    for path in [*sorted(downloads.glob("*/labels")), downloads / UBERGRAPH_LABELS]:
        _add_labels(path, path.relative_to(downloads).as_posix(), wanted, found)
    rest = {key: asked for key, asked in wanted.items() if asked not in found}
    _add_umls_names(downloads / MRCONSO, rest, reports.splitlines(), found)
    return dict(sorted(found.items()))
