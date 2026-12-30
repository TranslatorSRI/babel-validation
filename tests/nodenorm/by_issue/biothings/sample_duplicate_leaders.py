"""
Count how two NodeNorm targets answer CURIEs that lead a clique in two Babel compendia
(https://github.com/biothings/NodeNormalizationAPI/issues/62). Not a test: pytest does not
collect it, and it is run by hand when the figure in test_issue_62.py needs measuring again.

    uv run python tests/nodenorm/by_issue/biothings/sample_duplicate_leaders.py \
        https://stars.renci.org/var/babel_outputs/2026jul22/reports/duckdb/duplicate_clique_leaders.tsv

The argument is that report for the Babel release the targets serve, as a URL or a downloaded
copy. The sample is seeded, so a rerun over the same report asks about the same CURIEs. It
prints counts and CURIE prefixes only.
"""

import argparse
import collections
import configparser
import csv
import io
import pathlib
import random

import requests

TARGETS_INI = pathlib.Path(__file__).resolve().parents[3] / "targets.ini"
BATCH = 100


def read_leaders(source: str) -> list[str]:
    if source.startswith(("http://", "https://")):
        response = requests.get(source, timeout=120)
        response.raise_for_status()
        text = response.text
    else:
        text = pathlib.Path(source).read_text()
    return [row["clique_leader"] for row in csv.DictReader(io.StringIO(text), delimiter="\t")]


def null_curies(nodenorm_url: str, curies: list[str], drug_chemical_conflate: bool = False) -> set[str]:
    """The CURIEs this NodeNorm answers with null. POST, which both backends accept."""
    nulls = set()
    for start in range(0, len(curies), BATCH):
        batch = curies[start : start + BATCH]
        response = requests.post(
            nodenorm_url + "get_normalized_nodes",
            json={"curies": batch, "conflate": False, "drug_chemical_conflate": drug_chemical_conflate},
            timeout=120,
        )
        response.raise_for_status()
        answers = response.json()
        nulls.update(curie for curie in batch if answers[curie] is None)
    return nulls


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("report", help="duplicate_clique_leaders.tsv: a URL or a file")
    parser.add_argument("--target", action="append", help="a target in tests/targets.ini (default: ci and dev)")
    parser.add_argument("--sample", type=int, default=400, help="how many leaders to ask about (default: 400)")
    args = parser.parse_args()

    targets = configparser.ConfigParser()
    targets.read(TARGETS_INI)

    leaders = read_leaders(args.report)
    sample = random.Random(0).sample(leaders, min(args.sample, len(leaders)))
    by_prefix = collections.Counter(curie.partition(":")[0] for curie in sample)
    print(f"{len(leaders)} duplicate leaders in the report; sampled {len(sample)}: {dict(by_prefix)!r}")

    for target in args.target or ["ci", "dev"]:
        nulls = null_curies(targets[target]["NodeNormURL"], sample)
        null_prefixes = collections.Counter(curie.partition(":")[0] for curie in nulls)
        print(f"{target}: null for {len(nulls)} of {len(sample)} {dict(null_prefixes)!r}")


if __name__ == "__main__":
    main()
