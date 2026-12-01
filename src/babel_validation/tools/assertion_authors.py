#
# assertion_authors.py - who wrote each BabelTest assertion: the reporter, or someone later?
#
# An issue's author is whoever reported the problem. Who turned that report into a test is in
# the issue's edit history, which GitHub's GraphQL API exposes as `userContentEdits`: one entry
# per version of the body, with the editor and the full text at that version. This tool finds
# every issue and pull request in the configured repositories whose body carries an assertion,
# walks each one's history oldest first, and records the first version that contains an
# assertion and who made it.
#
# Where the assertion was added after the report was filed, it also keeps the body as it stood
# just before: a report in the reporter's own words, paired with the assertion a person then
# wrote from it. Those pairs are what an automatic report-to-assertion step would be measured
# against.
#
# What the numbers do and do not mean:
#   - An edit made on someone's behalf (dictated, pasted from a chat) counts as the editor's.
#   - GitHub keeps no history for a body that was never edited, so the author of an unedited
#     issue is taken to have written everything in it.
#   - An edit whose text GitHub no longer returns is unknown; an item with one before its first
#     assertion is flagged `history_incomplete`.
#   - Candidates come from GitHub search, as the harness's own discovery does, so an issue
#     edited in the last minute or so may be missed. Unlike the harness, which searches
#     `is:issue`, this also looks at pull request bodies, and says which is which.
#
# Titles, bodies and logins are untrusted (see AGENTS.md, "Untrusted Input"). None of them is
# formatted into a message: they go only into JSON written with ensure_ascii, which escapes
# everything outside printable ASCII (space to ~), so every control character including DEL,
# both in the output file and in the printed summary. The unit test checks DEL and a C1 control.
#
# Needs a token that can read public repositories: GITHUB_TOKEN (from the environment or .env),
# or a logged-in `gh`. It is sent only to api.github.com and never printed.
#
# Run as:
#   uv run python -m babel_validation.tools.assertion_authors \
#       --targets-ini tests/targets.ini --out data/assertion-authors/assertion-authors.json

import argparse
import collections
import configparser
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

import dotenv
import requests

from babel_validation.sources.github.github_issues_test_cases import GitHubIssuesTestCases

GRAPHQL_URL = "https://api.github.com/graphql"
REQUEST_TIMEOUT_SECONDS = 60
# The harness's own trigger keywords (GitHubIssuesTestCases.get_issues_with_tests).
SEARCH_KEYWORDS = ["{{BabelTest", "babel_tests:"]
# A body's history is fetched 100 edits at a time. Nothing real comes near this many pages;
# the cap is there so a pathological history cannot keep the tool paging forever.
MAX_EDIT_PAGES = 20

# "Carries an assertion" means here what it means to the harness that runs them: the same two
# patterns, already hardened against catastrophic backtracking on untrusted bodies.
_BABELTEST_RE = GitHubIssuesTestCases._BABELTEST_RE
_BABELTEST_YAML_RE = GitHubIssuesTestCases._BABELTEST_YAML_RE

_EDITS = "pageInfo { hasNextPage endCursor } nodes { editedAt deletedAt editor { login } diff }"
_ITEM = f"id number url title state createdAt author {{ login }} body userContentEdits(first: 100) {{ {_EDITS} }}"

SEARCH_QUERY = f"""
query($q: String!, $after: String) {{
  search(query: $q, type: ISSUE, first: 25, after: $after) {{
    pageInfo {{ hasNextPage endCursor }}
    nodes {{ __typename ... on Issue {{ {_ITEM} }} ... on PullRequest {{ {_ITEM} }} }}
  }}
}}
"""

MORE_EDITS_QUERY = f"""
query($id: ID!, $after: String) {{
  node(id: $id) {{
    ... on Issue {{ userContentEdits(first: 100, after: $after) {{ {_EDITS} }} }}
    ... on PullRequest {{ userContentEdits(first: 100, after: $after) {{ {_EDITS} }} }}
  }}
}}
"""


def has_assertion(text) -> bool:
    return bool(text) and bool(_BABELTEST_RE.search(text) or _BABELTEST_YAML_RE.search(text))


def assertions_in(text) -> list[str]:
    """The raw text of each assertion in a body, wiki syntax first, as parse_babel_tests orders them."""
    if not text:
        return []
    return [m.group(0) for m in _BABELTEST_RE.finditer(text)] + [m.group(0) for m in _BABELTEST_YAML_RE.finditer(text)]


def _login(actor):
    """A deleted account comes back as null: keep it as None rather than guess."""
    return actor["login"] if actor else None


def versions_of(node: dict, edits: list[dict]) -> list[dict]:
    """
    The versions of an issue or pull request body, oldest first, each with who made it.

    An edited body's history includes the version it was created with. A body that was never
    edited has no history at all, so its one version is the current body, by its author.

    :param node: the item as GitHub returned it (`createdAt`, `author`, `body`).
    :param edits: every `userContentEdits` node for it, in the order GitHub returns them, newest
        first. They are sorted by `editedAt`; two with the same timestamp keep GitHub's order,
        reversed, rather than whatever order a stable sort would leave them in.
    """
    if not edits:
        return [{"at": node["createdAt"], "by": _login(node["author"]), "body": node["body"]}]
    oldest_first = sorted(enumerate(edits), key=lambda pair: (pair[1]["editedAt"], -pair[0]))
    versions = [
        {"at": edit["editedAt"], "by": _login(edit["editor"]), "body": None if edit["deletedAt"] else edit["diff"]}
        for _, edit in oldest_first
    ]
    # The oldest entry is the version the body was created with, so it is the author's by
    # definition, but it can come back with no editor. Its timestamp is not compared with the
    # item's createdAt: GitHub does not promise the two agree to the second.
    if versions[0]["by"] is None:
        versions[0]["by"] = _login(node["author"])
    return versions


def describe(node: dict, edits: list[dict], repository: str) -> dict:
    """One output record: who opened the item, and who first put an assertion in it and when."""
    versions = versions_of(node, edits)
    first = next((index for index, version in enumerate(versions) if has_assertion(version["body"])), None)
    item = {
        "repository": repository,
        "number": node["number"],
        "url": node["url"],
        "kind": "pull_request" if node["__typename"] == "PullRequest" else "issue",
        "state": node["state"].lower(),
        "title": node["title"],
        "opened_by": _login(node["author"]),
        "opened_at": node["createdAt"],
        "versions": len(versions),
        "carries_assertion": has_assertion(node["body"]),
        "assertions": assertions_in(node["body"]),
        "assertion_written_by": None,
        "assertion_written_at": None,
        "assertion_in_first_version": None,
        "first_assertions": [],
        "body_before_assertion": None,
    }
    if first is None:
        # Either the body only mentions the keywords, or it has an assertion that no version
        # GitHub still returns contains.
        item["history_incomplete"] = item["carries_assertion"]
        return item
    item.update(
        assertion_written_by=versions[first]["by"],
        assertion_written_at=versions[first]["at"],
        assertion_in_first_version=first == 0,
        history_incomplete=any(version["body"] is None for version in versions[:first]),
        first_assertions=assertions_in(versions[first]["body"]),
        body_before_assertion=versions[first - 1]["body"] if first > 0 else None,
    )
    return item


def summarise(items: list[dict], maintainer: str | None = None) -> dict:
    """
    Counts over the items that carry an assertion today.

    :param maintainer: the login to count as the maintainer; by default, whoever wrote the most.
        A writer we could not identify is never the default, however many assertions are theirs:
        they are many people, and comparing against the "(unknown)" placeholder would match no item.
    """
    carriers = [item for item in items if item["carries_assertion"]]
    writers = collections.Counter(item["assertion_written_by"] or "(unknown)" for item in carriers)
    openers = collections.Counter(item["opened_by"] or "(unknown)" for item in carriers)
    if maintainer is None:
        known = collections.Counter(item["assertion_written_by"] for item in carriers if item["assertion_written_by"])
        if known:
            maintainer = known.most_common(1)[0][0]
    opened_by_others = [item for item in carriers if item["opened_by"] != maintainer]
    pairs = [
        item
        for item in opened_by_others
        if item["assertion_written_by"] == maintainer
        and item["assertion_in_first_version"] is False
        and item["body_before_assertion"]
    ]
    return {
        "maintainer": maintainer,
        "mention_the_keywords": len(items),
        "carry_an_assertion": len(carriers),
        "carry_an_assertion_issues": sum(item["kind"] == "issue" for item in carriers),
        "carry_an_assertion_pull_requests": sum(item["kind"] == "pull_request" for item in carriers),
        "people_who_opened_one": len(openers),
        "opened_by": dict(openers.most_common()),
        "assertion_written_by": dict(writers.most_common()),
        "opened_by_someone_other_than_maintainer": len(opened_by_others),
        "of_those_assertion_written_by_maintainer_afterwards": len(pairs),
        "people_other_than_maintainer_who_wrote_one": sum(
            1 for writer in writers if writer not in (maintainer, "(unknown)")
        ),
        "history_incomplete": sum(bool(item["history_incomplete"]) for item in carriers),
        "report_and_assertion_pairs": sorted(item["url"] for item in pairs),
    }


def read_repositories(targets_ini_path) -> list[str]:
    """The checked-in `Repositories` list from targets.ini, as tests/github_issues/conftest.py reads it."""
    config = configparser.ConfigParser()
    config.read(targets_ini_path, encoding="utf8")
    return [line.strip() for line in config["DEFAULT"]["Repositories"].splitlines() if line.strip()]


NO_TOKEN = "No GitHub token: set GITHUB_TOKEN (see env.default), or log in with `gh auth login`."


def get_token() -> str:
    """
    GITHUB_TOKEN, or failing that `gh auth token`.

    `GITHUB_TOKEN=` set but empty in the shell is how AGENTS.md says to test the no-token path,
    so it means no token, and `gh` is not asked. An empty line in .env does not count: that is
    how env.default ships it, so it is a placeholder nobody filled in.
    """
    if os.environ.get("GITHUB_TOKEN") == "":
        sys.exit(f"GITHUB_TOKEN is set but empty. {NO_TOKEN}")
    dotenv.load_dotenv()
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    try:
        token = subprocess.run(["gh", "auth", "token"], check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        sys.exit(NO_TOKEN)
    if not token:
        sys.exit(NO_TOKEN)
    return token


def graphql(token: str, query: str, variables: dict) -> dict:
    response = requests.post(
        GRAPHQL_URL,
        json={"query": query, "variables": variables},
        headers={"Authorization": f"bearer {token}"},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("errors"):
        # %r and truncated: the error text can quote what an issue contains.
        sys.exit(f"GitHub GraphQL error: {json.dumps(payload['errors'])[:500]!r}")
    return payload["data"]


def find_candidates(token: str, repositories: list[str]) -> list[tuple[str, dict]]:
    """Every issue and pull request whose body mentions a trigger keyword, as (repository, node)."""
    found = {}
    for repository in repositories:
        for keyword in SEARCH_KEYWORDS:
            after = None
            while True:
                search = graphql(token, SEARCH_QUERY, {"q": f'"{keyword}" in:body repo:{repository}', "after": after})[
                    "search"
                ]
                for node in search["nodes"]:
                    if node.get("url"):
                        found.setdefault(node["url"], (repository, node))
                if not search["pageInfo"]["hasNextPage"]:
                    break
                after = search["pageInfo"]["endCursor"]
    return list(found.values())


def all_edits(token: str, node: dict) -> list[dict]:
    """A node's whole edit history: the first page came with the search, the rest is fetched here."""
    edits = list(node["userContentEdits"]["nodes"])
    page = node["userContentEdits"]["pageInfo"]
    for _ in range(MAX_EDIT_PAGES):
        if not page["hasNextPage"]:
            return edits
        more = graphql(token, MORE_EDITS_QUERY, {"id": node["id"], "after": page["endCursor"]})["node"]
        edits.extend(more["userContentEdits"]["nodes"])
        page = more["userContentEdits"]["pageInfo"]
    sys.exit(f"Edit history of {node['url']!r} runs past {MAX_EDIT_PAGES} pages; refusing to go on.")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Record who wrote each BabelTest assertion, from issue edit histories."
    )
    parser.add_argument("--targets-ini", default="tests/targets.ini", help="where to read the Repositories list from")
    parser.add_argument("--out", required=True, help="path of the JSON file to write")
    parser.add_argument("--maintainer", help="login to count as the maintainer (default: whoever wrote the most)")
    args = parser.parse_args(argv)

    token = get_token()
    repositories = read_repositories(args.targets_ini)
    items = sorted(
        (
            describe(node, all_edits(token, node), repository)
            for repository, node in find_candidates(token, repositories)
        ),
        key=lambda item: (item["repository"], item["number"]),
    )
    summary = summarise(items, args.maintainer)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "repositories": repositories,
        "summary": summary,
        "items": items,
    }
    out.write_text(json.dumps(report, indent=1, ensure_ascii=True) + "\n", encoding="utf8")

    print(json.dumps({key: value for key, value in summary.items() if key != "report_and_assertion_pairs"}, indent=1))
    print(f"Wrote {len(items)} items to {out}")


if __name__ == "__main__":
    main()
