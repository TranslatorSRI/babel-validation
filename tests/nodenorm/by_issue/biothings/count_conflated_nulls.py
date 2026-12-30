"""
Count the CURIEs that a NodeNorm target answers with null only because another clique in their
DrugChemical group leads a clique in two Babel compendia
(https://github.com/biothings/NodeNormalizationAPI/issues/65). Not a test: pytest does not collect
it, and it is run by hand when the figures in that issue and in test_issue_65.py need measuring again.

    uv run python tests/nodenorm/by_issue/biothings/count_conflated_nulls.py \
        https://stars.renci.org/var/babel_outputs/2026jul22

The argument is the published output of the Babel release the targets serve. The duplicate leaders
themselves are left out of the count, since they are null with or without conflation (#62). Only clique
leaders are counted, because Babel's conflation file lists nothing else.
"""

import argparse
import configparser
import json

import requests
from sample_duplicate_leaders import TARGETS_INI, null_curies, read_leaders


def read_groups(url: str) -> list[list[str]]:
    """Babel's DrugChemical groups, each a list of clique leaders with the group's own leader first."""
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("babel_output", help="URL of a Babel release's output directory")
    parser.add_argument("--target", action="append", help="a target in tests/targets.ini (default: ci and dev)")
    args = parser.parse_args()

    targets = configparser.ConfigParser()
    targets.read(TARGETS_INI)

    base = args.babel_output.rstrip("/")
    duplicates = set(read_leaders(f"{base}/reports/duckdb/duplicate_clique_leaders.tsv"))
    groups = read_groups(f"{base}/conflation/DrugChemical.txt")
    affected = [group for group in groups if duplicates.intersection(group)]
    others = sorted({curie for group in affected for curie in group} - duplicates)
    print(f"{len(affected)} of {len(groups)} DrugChemical groups contain a duplicate leader")
    for group in affected:
        print(f"  led by {group[0]}: {len(group)} cliques, with {sorted(duplicates.intersection(group))}")

    for target in args.target or ["ci", "dev"]:
        url = targets[target]["NodeNormURL"]
        alone = null_curies(url, others)
        conflated = null_curies(url, others, drug_chemical_conflate=True)
        print(
            f"{target}: of their {len(others)} other cliques, {len(alone)} are null without conflation and "
            f"{len(conflated)} with it"
        )


if __name__ == "__main__":
    main()
