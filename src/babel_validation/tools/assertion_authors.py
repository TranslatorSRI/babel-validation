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
# That body is the reporter's own only if nobody else edited it first. `report_edited_by_others` lists who
# did, whatever they changed, and `pairs_edited_by_others` in the summary lists the pairs it happened to,
# with a warning for each: read those reports before giving them to a model as the reporter's words.
#
# `assertion_history` follows the assertions from there to today, with one entry for each version of
# the body whose assertions are not those of the version before, so that how often tests change, and
# how, can be measured:
#   - `at`, `by` and `assertions` are when, who, and the text of every assertion at that point
#     ([] once they have all been removed). The first entry is the assertions as first written, and
#     the last is the item's `assertions`.
#   - `runs` is whether today's harness can parse them and knows every assertion name. Some were
#     written before the syntax was settled, and an assertion that runs can still fail on its params.
#   - `added` and `removed` are the claims (claims.py) that differ from the last entry that ran, or
#     null, as `respelled` is, if this one does not run. They are claims rather than text because a YAML block is a
#     single text, so a one-line edit to it would show as the whole block replaced. Both are empty
#     when only the form changed: another syntax, order or comment.
#   - `respelled` holds [before, after] pairs of claims that differ only in the case or the
#     percent-encoding of a CURIE, which are in neither `added` nor `removed`: such an edit corrects
#     a test rather than changing what it checks (claims.py says why).
#   - These are kept for each entry, not once for each item, because a claim can be removed and later
#     put back. Applied in order, they give the claims of the latest entry that ran.
#   - `versions_missing` counts the versions whose text GitHub no longer returns. A change made in
#     one of those is credited to whoever made the next version.
#
# A title has no edit history of its own, but GitHub records each renaming, so `original_title`
# is what the reporter called it: a maintainer's new title often states the conclusion.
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
# This tool's output gets committed, and an issue can link to the Babel Validation Google Sheet, whose
# ID no commit may contain (see AGENTS.md), so main() replaces every Google link, and warns once of
# each other domain the output links to: links.py says how, and what it cannot recognise. Read those
# warnings (`link_warnings` in the output) before committing it.
#
# Needs a token that can read public repositories in GITHUB_TOKEN (from the environment or .env),
# found by github_token(), as the harness finds it. It is sent only to api.github.com and never
# printed.
#
# Run as:
#   uv run python -m babel_validation.tools.assertion_authors \
#       --targets-ini tests/targets.ini --out data/assertion-authors/assertion-authors.json

import argparse
import collections
import datetime
import itertools
import json
import sys
import time
from pathlib import Path

import requests

# "Carries an assertion" and what to search for mean here what they mean to the harness that runs
# the assertions: the same keywords, query rule and patterns, the last hardened against
# catastrophic backtracking on untrusted bodies.
from babel_validation.sources.github.github_issues_test_cases import (
    SEARCH_KEYWORDS,
    SEARCH_KINDS,
    assertion_texts_in,
    body_has_tests,
    github_token,
    read_repositories,
    search_query,
)
from babel_validation.tools.claims import claim_text, claims, compare_claims, parse
from babel_validation.tools.links import link_warnings, without_google_links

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

_EDITS = "pageInfo { hasNextPage endCursor } nodes { editedAt deletedAt editor { login } diff }"
# Timeline items come oldest first, so the first renaming's previous title is the original one.
_FIRST_RENAME = (
    "timelineItems(first: 1, itemTypes: [RENAMED_TITLE_EVENT]) { nodes { ... on RenamedTitleEvent { previousTitle } } }"
)
_ITEM = "id number url title state createdAt author { login } body userContentEdits { totalCount } " + _FIRST_RENAME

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


UNKNOWN = "(unknown)"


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
        first. Two with the same `editedAt` keep that order, reversed.
    """
    if not edits:
        return [{"at": node["createdAt"], "by": _login(node["author"]), "body": node["body"]}]
    versions = [
        {"at": edit["editedAt"], "by": _login(edit["editor"]), "body": None if edit["deletedAt"] else edit["diff"]}
        for edit in sorted(reversed(edits), key=lambda edit: edit["editedAt"])
    ]
    # The oldest entry is the version the body was created with, so it is the author's by
    # definition, but it can come back with no editor. Its timestamp is not compared with the
    # item's createdAt: GitHub does not promise the two agree to the second.
    if versions[0]["by"] is None:
        versions[0]["by"] = _login(node["author"])
    return versions


def assertion_history(versions: list[dict], source_id: str) -> list[dict]:
    """
    How the assertions in a body changed: one entry for each version that changed them.

    The comment at the top of this file says what each field means.

    :param versions: from versions_of(), oldest first. One with no text is skipped, as nothing can
        be said about it.
    """
    history = []
    texts, last_run = [], set()
    for version in versions:
        if version["body"] is None:
            continue
        previous, texts = texts, assertion_texts_in(version["body"])
        if texts == previous:
            continue
        parsed = parse("\n".join(texts), source_id)
        runs = not (parsed["error"] or parsed["unknown"])
        entry = {
            "at": version["at"],
            "by": version["by"],
            "assertions": texts,
            "runs": runs,
            "added": None,
            "removed": None,
            "respelled": None,
        }
        if runs:
            current = claims(parsed["assertions"])
            respelled, removed, added = compare_claims(last_run, current)
            entry["added"] = sorted(map(claim_text, added))
            entry["removed"] = sorted(map(claim_text, removed))
            entry["respelled"] = [[claim_text(old), claim_text(new)] for old, new in respelled]
            last_run = current
        history.append(entry)
    return history


def describe(node: dict, edits: list[dict], repository: str, history_complete: bool = True) -> dict:
    """
    One output record: who opened the item, and who first put an assertion in it and when.

    :param history_complete: False if `edits` may be missing some of the item's history.
    """
    versions = versions_of(node, edits)
    assertions = assertion_texts_in(node["body"])
    first = next((index for index, version in enumerate(versions) if body_has_tests(version["body"])), None)
    # A null stands for an event GitHub reported an error for; that is in the warnings.
    renames = [event for event in node["timelineItems"]["nodes"] if event]
    item = {
        "repository": repository,
        "number": node["number"],
        "url": node["url"],
        "kind": "pull_request" if node["__typename"] == "PullRequest" else "issue",
        "state": node["state"].lower(),
        "title": node["title"],
        "original_title": renames[0]["previousTitle"] if renames else node["title"],
        "opened_by": _login(node["author"]),
        "opened_at": node["createdAt"],
        "versions": len(versions),
        "versions_missing": sum(version["body"] is None for version in versions),
        "carries_assertion": bool(assertions),
        "assertions": assertions,
        "assertion_written_by": None,
        "assertion_written_at": None,
        "assertion_in_first_version": None,
        "body_before_assertion": None,
        "report_edited_by_others": [],
        "assertion_history": assertion_history(versions, f"{repository}#{node['number']}"),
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
        body_before_assertion=versions[first - 1]["body"] if first > 0 else None,
        # Someone whose account was deleted cannot be told from the reporter, even if theirs was too.
        report_edited_by_others=sorted(
            {version["by"] or UNKNOWN for version in versions[1:first]} - {_login(node["author"])}
        ),
    )
    return item


def summarise(items: list[dict], maintainer: str | None = None) -> dict:
    """
    Counts over the items that carry an assertion today.

    :param maintainer: the login to count as the maintainer; by default, whoever wrote the most.
        A writer we could not identify is never the default, however many assertions are theirs:
        they are many people, and comparing against the UNKNOWN placeholder would match no item.
    """
    carriers = [item for item in items if item["carries_assertion"]]
    writers = collections.Counter(item["assertion_written_by"] or UNKNOWN for item in carriers)
    openers = collections.Counter(item["opened_by"] or UNKNOWN for item in carriers)
    kinds = collections.Counter(item["kind"] for item in carriers)
    if maintainer is None:
        maintainer = next((writer for writer, _ in writers.most_common() if writer != UNKNOWN), None)
    opened_by_others = [item for item in carriers if item["opened_by"] != maintainer]
    # A body before the assertion exists only if the assertion was not in the first version.
    pairs = [
        item
        for item in opened_by_others
        if item["assertion_written_by"] == maintainer and item["body_before_assertion"]
    ]
    return {
        "maintainer": maintainer,
        "mention_the_keywords": len(items),
        "carry_an_assertion": len(carriers),
        "carry_an_assertion_issues": kinds["issue"],
        "carry_an_assertion_pull_requests": kinds["pull_request"],
        "people_who_opened_one": len(openers),
        "opened_by": dict(openers.most_common()),
        "assertion_written_by": dict(writers.most_common()),
        "opened_by_someone_other_than_maintainer": len(opened_by_others),
        "of_those_assertion_written_by_maintainer_afterwards": len(pairs),
        "people_other_than_maintainer_who_wrote_one": sum(
            1 for writer in writers if writer not in (maintainer, UNKNOWN)
        ),
        "history_incomplete": sum(item["history_incomplete"] for item in carriers),
        "report_and_assertion_pairs": sorted(item["url"] for item in pairs),
        # draft_assertions.py also passes items from files saved before this was recorded.
        "pairs_edited_by_others": sorted(item["url"] for item in pairs if item.get("report_edited_by_others")),
    }


def get_token() -> str:
    """The token the harness would use (github_token()), or exit: this tool can do nothing without one."""
    token = github_token()
    if not token:
        sys.exit("No GitHub token: set GITHUB_TOKEN in the environment or .env (see env.default).")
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
        # One session, so the couple of hundred calls in a run share a connection.
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"bearer {token}"
        self.warnings: list[str] = []

    def warn(self, message: str) -> None:
        """Record something that may make the counts short; printed %r, as it can quote an issue."""
        self.warnings.append(message)
        print(f"Warning: {message!r}", file=sys.stderr)

    def graphql(self, query: str, variables: dict) -> dict:
        problem, wait = None, 0
        for attempt in range(MAX_ATTEMPTS):
            if problem:
                if wait > MAX_WAIT_SECONDS:
                    sys.exit(f"GitHub asks us to wait {wait:.0f}s after {problem}; try again later.")
                print(f"GitHub GraphQL: {problem}; retrying in {wait:.0f}s.", file=sys.stderr)
                time.sleep(wait)
            try:
                response = self.session.post(
                    GRAPHQL_URL, json={"query": query, "variables": variables}, timeout=REQUEST_TIMEOUT_SECONDS
                )
            except (requests.ConnectionError, requests.Timeout) as error:
                # Only the exception's name: its message is not ours to vouch for.
                problem, wait = type(error).__name__, _backoff(attempt)
                continue
            try:
                payload = response.json()
            except ValueError:
                payload = None
            problem, wait = _retry_wait(response, payload, attempt)
            if problem is None:
                return self._data(response, payload)
        sys.exit(f"GitHub GraphQL request failed {MAX_ATTEMPTS} times; the last was {problem}.")

    def _data(self, response, payload) -> dict:
        if response.status_code != 200 or not isinstance(payload, dict):
            sys.exit(f"GitHub GraphQL request failed: HTTP {response.status_code} {response.reason!r}.")
        data, errors = payload.get("data"), payload.get("errors")
        if errors:
            # %r and truncated: the error text can quote what an issue contains.
            message = json.dumps(errors)[:500]
            if not data:
                sys.exit(f"GitHub GraphQL error: {message!r}")
            self.warn(f"GitHub GraphQL error alongside data: {message}")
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
            query = search_query(keyword, kind, repository)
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
                capped = (
                    f" (GitHub search returns at most {SEARCH_RESULT_LIMIT})"
                    if search["issueCount"] > SEARCH_RESULT_LIMIT
                    else ""
                )
                github.warn(f"Search {query!r} matched {search['issueCount']} items but returned {returned}{capped}.")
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


def check_can_write(path: Path, option: str = "--out") -> None:
    """
    Exit unless a file can be written at this path, which `option` gave. Creates its directory, and leaves
    any file there as it is.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        existed = path.exists()
        path.open("a").close()
        if not existed:
            path.unlink()
    except OSError as error:
        sys.exit(f"Cannot write {option}: {error}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Record who wrote each BabelTest assertion, from issue edit histories."
    )
    parser.add_argument("--targets-ini", default="tests/targets.ini", help="where to read the Repositories list from")
    parser.add_argument("--out", required=True, help="path of the JSON file to write")
    parser.add_argument("--maintainer", help="login to count as the maintainer (default: whoever wrote the most)")
    args = parser.parse_args(argv)

    out = Path(args.out)
    # Both now, because finding out only once GitHub has answered hundreds of requests would lose them
    # all. The first raises if a sheet ID in .env is malformed.
    without_google_links("")
    check_can_write(out)
    github = GitHub(get_token())
    repositories = read_repositories(args.targets_ini)
    candidates = find_candidates(github, repositories)
    if not candidates:
        # The configured repositories always hold some, so GitHub has answered a query it did not
        # accept with an empty result rather than an error, as it did before SEARCH_KINDS.
        sys.exit(
            "GitHub search found no issue or pull request mentioning the keywords in any repository. "
            "It answers some queries it does not accept with no results rather than an error; "
            "see SEARCH_KINDS in github_issues_test_cases.py."
        )
    items = []
    for repository, node in candidates:
        edits, history_complete = all_edits(github, node)
        items.append(describe(node, edits, repository, history_complete=history_complete))
    items.sort(key=lambda item: (item["repository"], item["number"]))
    summary = summarise(items, args.maintainer)

    report = without_google_links(
        {
            "generated_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
            "repositories": repositories,
            "summary": summary,
            # Errors GitHub reported alongside data it did return: the counts may be short by these.
            "warnings": github.warnings,
            "items": items,
        }
    )
    links = link_warnings(report)
    report["link_warnings"] = links
    out.write_text(json.dumps(report, indent=1, ensure_ascii=True) + "\n", encoding="utf8")

    print(json.dumps({key: value for key, value in summary.items() if key != "report_and_assertion_pairs"}, indent=1))
    print(f"Wrote {len(items)} items to {out}")
    for url in summary["pairs_edited_by_others"]:
        print(
            f"Warning: {url!r} was edited by someone other than its reporter before its first assertion, "
            "so its report may not be only the reporter's",
            file=sys.stderr,
        )
    for warning in links:
        print(f"Warning, check before committing: {warning}", file=sys.stderr)
    if github.warnings:
        print(f"{len(github.warnings)} warnings, listed under 'warnings' in {out}: the counts may be short.")


if __name__ == "__main__":
    main()
