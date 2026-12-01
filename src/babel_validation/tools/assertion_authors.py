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
#     assertion is flagged `history_incomplete`, as is one whose history could not be fetched at
#     all (deleted or transferred between the search and the fetch).
#   - Candidates come from GitHub search, as the harness's own discovery does, so an issue
#     edited in the last minute or so may be missed. Unlike the harness, which searches
#     `is:issue`, this also searches `is:pull-request`, and says which each item is.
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
import itertools
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import dotenv
import requests

from babel_validation.sources.github.github_issues_test_cases import GitHubIssuesTestCases

GRAPHQL_URL = "https://api.github.com/graphql"
REQUEST_TIMEOUT_SECONDS = 60
# A run makes dozens of calls, so one bad answer must not end it. GitHub answers a secondary rate
# limit with 403 or 429, sometimes with Retry-After, a spent primary limit with a RATE_LIMITED
# error and x-ratelimit-reset, and an overloaded query with 502:
# https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api#exceeding-the-rate-limit
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 6
# Longer than this (a primary limit that resets in most of an hour) is better tried again later.
MAX_WAIT_SECONDS = 15 * 60
# The harness's own trigger keywords (GitHubIssuesTestCases.get_issues_with_tests).
SEARCH_KEYWORDS = ["{{BabelTest", "babel_tests:"]
# Every search names one or the other. Some tokens can search issues only with one of these
# in the query: without it, REST answers 422 "Query must include 'is:issue' or
# 'is:pull-request'", and GraphQL answers with no results and no error. Seen on 2026-12-01 with
# a token limited to public repositories, while the token from `gh auth token` needed neither.
SEARCH_KINDS = ["is:issue", "is:pull-request"]
# GitHub search returns at most this many results for one query, however many match.
SEARCH_RESULT_LIMIT = 1000
# Every edit carries a full copy of the body, up to 65536 characters, so edits are not fetched
# with the search: 25 items with 100 edits each could make one response about 100 MB, which
# GitHub's GraphQL timeout turns into a 502. The search brings only each item's edit count, and
# each edited item's history is then fetched on its own, EDITS_PER_PAGE at a time (under 2 MB).
EDITS_PER_PAGE = 25
# Nothing real comes near this many edits; the cap is there so a pathological history cannot
# keep the tool paging forever.
MAX_EDITS = 2000

# "Carries an assertion" means here what it means to the harness that runs them: the same two
# patterns, already hardened against catastrophic backtracking on untrusted bodies.
_BABELTEST_RE = GitHubIssuesTestCases._BABELTEST_RE
_BABELTEST_YAML_RE = GitHubIssuesTestCases._BABELTEST_YAML_RE

_EDITS = "pageInfo { hasNextPage endCursor } nodes { editedAt deletedAt editor { login } diff }"
_ITEM = "id number url title state createdAt author { login } body userContentEdits { totalCount }"

SEARCH_QUERY = f"""
query($q: String!, $after: String) {{
  search(query: $q, type: ISSUE, first: 25, after: $after) {{
    issueCount
    pageInfo {{ hasNextPage endCursor }}
    nodes {{ __typename ... on Issue {{ {_ITEM} }} ... on PullRequest {{ {_ITEM} }} }}
  }}
}}
"""

EDITS_QUERY = f"""
query($id: ID!, $after: String) {{
  node(id: $id) {{
    ... on Issue {{ userContentEdits(first: {EDITS_PER_PAGE}, after: $after) {{ {_EDITS} }} }}
    ... on PullRequest {{ userContentEdits(first: {EDITS_PER_PAGE}, after: $after) {{ {_EDITS} }} }}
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


def describe(node: dict, edits: list[dict], repository: str, history_complete: bool = True) -> dict:
    """
    One output record: who opened the item, and who first put an assertion in it and when.

    :param history_complete: False if `edits` may be missing some of the item's history.
    """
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
        item["history_incomplete"] = item["carries_assertion"] or not history_complete
        return item
    item.update(
        assertion_written_by=versions[first]["by"],
        assertion_written_at=versions[first]["at"],
        assertion_in_first_version=first == 0,
        # Without the whole history, the first version found to carry one may not be the first.
        history_incomplete=not history_complete or any(version["body"] is None for version in versions[:first]),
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


def _backoff(attempt: int) -> float:
    return 5 * 2**attempt


def _rate_limit_wait(response, attempt: int) -> float:
    """How long GitHub asks us to wait, or, if it does not say, at least a minute, doubling."""
    retry_after = response.headers.get("retry-after", "")
    if retry_after.isdigit():
        return int(retry_after)
    reset = response.headers.get("x-ratelimit-reset", "")
    if response.headers.get("x-ratelimit-remaining") == "0" and reset.isdigit():
        return max(int(reset) - time.time(), 0) + 1
    return 60 * 2**attempt


def _retry_wait(response, payload, attempt: int) -> tuple[str | None, float]:
    """(what went wrong, how long to wait) if this response is worth retrying, else (None, 0)."""
    status = response.status_code
    errors = payload.get("errors") if isinstance(payload, dict) else None
    rate_limited = (
        status == 429
        or (
            status == 403
            and (
                "retry-after" in response.headers
                or response.headers.get("x-ratelimit-remaining") == "0"
                or "rate limit" in response.text.lower()
            )
        )
        or (isinstance(errors, list) and any(isinstance(e, dict) and e.get("type") == "RATE_LIMITED" for e in errors))
    )
    if rate_limited:
        return f"rate limited (HTTP {status})", _rate_limit_wait(response, attempt)
    if status in RETRY_STATUSES:
        return f"HTTP {status}", _backoff(attempt)
    return None, 0


class GitHub:
    """
    GraphQL calls with one token, retried on rate limits and transient errors.

    Errors GitHub reports alongside usable data (an item deleted since the search, say) are kept
    in `warnings`, which go into the output, rather than ending the run; callers must cope with
    the null that stands in for whatever failed.
    """

    def __init__(self, token: str):
        self.token = token
        self.warnings: list[str] = []

    def graphql(self, query: str, variables: dict) -> dict:
        for attempt in range(MAX_ATTEMPTS):
            try:
                response = requests.post(
                    GRAPHQL_URL,
                    json={"query": query, "variables": variables},
                    headers={"Authorization": f"bearer {self.token}"},
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
            except (requests.ConnectionError, requests.Timeout) as error:
                # Only the exception's name: its message is not ours to vouch for.
                problem, wait = type(error).__name__, _backoff(attempt)
            else:
                try:
                    payload = response.json()
                except ValueError:
                    payload = None
                problem, wait = _retry_wait(response, payload, attempt)
                if problem is None:
                    return self._data(response, payload)
            if attempt == MAX_ATTEMPTS - 1:
                sys.exit(f"GitHub GraphQL request failed {MAX_ATTEMPTS} times; the last was {problem}.")
            if wait > MAX_WAIT_SECONDS:
                sys.exit(f"GitHub asks us to wait {wait:.0f}s after {problem}; try again later.")
            print(f"GitHub GraphQL: {problem}; retrying in {wait:.0f}s.", file=sys.stderr)
            time.sleep(wait)
        raise AssertionError("unreachable")

    def _data(self, response, payload) -> dict:
        if response.status_code != 200 or not isinstance(payload, dict):
            sys.exit(f"GitHub GraphQL request failed: HTTP {response.status_code} {response.reason!r}.")
        data, errors = payload.get("data"), payload.get("errors")
        if errors:
            # %r and truncated: the error text can quote what an issue contains.
            message = json.dumps(errors)[:500]
            if not data:
                sys.exit(f"GitHub GraphQL error: {message!r}")
            self.warnings.append(f"GitHub GraphQL error alongside data: {message}")
            print(f"GitHub GraphQL error alongside data; carrying on: {message!r}", file=sys.stderr)
        return data


def find_candidates(github: GitHub, repositories: list[str]) -> list[tuple[str, dict]]:
    """
    Every issue and pull request whose body mentions a trigger keyword, as (repository, node).

    A search that returned fewer items than it said match (GitHub returns at most 1000 for one
    query, and its index can lag) is recorded in `github.warnings`, so short counts are visible.
    """
    found = {}
    for repository in repositories:
        for keyword, kind in itertools.product(SEARCH_KEYWORDS, SEARCH_KINDS):
            query = f'"{keyword}" {kind} in:body repo:{repository}'
            after, returned = None, 0
            while True:
                search = github.graphql(SEARCH_QUERY, {"q": query, "after": after})["search"]
                if search is None:
                    sys.exit(f"GitHub returned no search results for {repository!r}; see the error above.")
                returned += len(search["nodes"])
                for node in search["nodes"]:
                    # A null stands for an item GitHub reported an error for; that is in warnings.
                    if node and node.get("url"):
                        found.setdefault(node["url"], (repository, node))
                if not search["pageInfo"]["hasNextPage"]:
                    break
                after = search["pageInfo"]["endCursor"]
            if returned < search["issueCount"]:
                capped = " (GitHub search returns at most 1000)" if search["issueCount"] > SEARCH_RESULT_LIMIT else ""
                github.warnings.append(
                    f"Search {query!r} matched {search['issueCount']} items but returned {returned}{capped}."
                )
                print(f"Warning: {github.warnings[-1]!r}", file=sys.stderr)
    return list(found.values())


def all_edits(github: GitHub, node: dict) -> tuple[list[dict], bool]:
    """
    A node's whole edit history, newest first as GitHub returns it, and whether it is complete.

    It is incomplete if the item could not be fetched (deleted or transferred since the search)
    or GitHub left out an edit, either way with an error recorded in `github.warnings`.
    """
    if node["userContentEdits"]["totalCount"] == 0:
        return [], True
    edits, after = [], None
    while True:
        fetched = github.graphql(EDITS_QUERY, {"id": node["id"], "after": after})["node"]
        if fetched is None:
            return edits, False
        page = fetched["userContentEdits"]
        edits.extend(edit for edit in page["nodes"] if edit)
        if not all(page["nodes"]):
            return edits, False
        if not page["pageInfo"]["hasNextPage"]:
            return edits, True
        if len(edits) >= MAX_EDITS:
            sys.exit(f"Edit history of {node['url']!r} runs past {MAX_EDITS} edits; refusing to go on.")
        after = page["pageInfo"]["endCursor"]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Record who wrote each BabelTest assertion, from issue edit histories."
    )
    parser.add_argument("--targets-ini", default="tests/targets.ini", help="where to read the Repositories list from")
    parser.add_argument("--out", required=True, help="path of the JSON file to write")
    parser.add_argument("--maintainer", help="login to count as the maintainer (default: whoever wrote the most)")
    args = parser.parse_args(argv)

    github = GitHub(get_token())
    repositories = read_repositories(args.targets_ini)
    candidates = find_candidates(github, repositories)
    if not candidates:
        # The configured repositories always hold some, so GitHub has answered a query it did not
        # accept with an empty result rather than an error, as it did before SEARCH_KINDS.
        sys.exit(
            "GitHub search found no issue or pull request mentioning the keywords in any repository. "
            "It answers some queries it does not accept with no results rather than an error; "
            "see SEARCH_KINDS in assertion_authors.py."
        )
    items = []
    for repository, node in candidates:
        edits, history_complete = all_edits(github, node)
        items.append(describe(node, edits, repository, history_complete=history_complete))
    items.sort(key=lambda item: (item["repository"], item["number"]))
    summary = summarise(items, args.maintainer)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "repositories": repositories,
        "summary": summary,
        # Errors GitHub reported alongside data it did return: the counts may be short by these.
        "warnings": github.warnings,
        "items": items,
    }
    out.write_text(json.dumps(report, indent=1, ensure_ascii=True) + "\n", encoding="utf8")

    print(json.dumps({key: value for key, value in summary.items() if key != "report_and_assertion_pairs"}, indent=1))
    print(f"Wrote {len(items)} items to {out}")
    if github.warnings:
        print(f"{len(github.warnings)} warnings, listed under 'warnings' in {out}: the counts may be short.")


if __name__ == "__main__":
    main()
