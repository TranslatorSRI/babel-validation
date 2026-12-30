#
# review_drafts.py - which of the assertions that a model drafted are any good? A person decides.
#
# draft_assertions.py compares a model's assertions with the maintainer's, which shows agreement and
# not whether either is right. This tool lists every separate statement (claims.py) that anyone made
# about each report, one row each, for a person to answer one question about: does it follow from the
# report? Both things worth knowing about a model come from those answers:
#   - usable: of the statements it wrote, how many follow from the report
#   - complete: of all the statements that follow from the report, how many it made
#
# `build` writes two files:
#   - --review, a CSV to edit in any spreadsheet application. `follows_from_report` takes yes, no or
#     unsure, and blank means not reviewed yet. That column and `notes` are the reviewer's: no agent
#     fills them in, or a model would be marking its own kind of work. Building again keeps them, and
#     never drops a row that has either, so a new model's drafts add only what nobody has judged.
#     A row can be added by hand for a statement that nobody made.
#   - --reports, a Markdown page with each report as the models saw it, to read beside the CSV.
#
# `extract` saves what an older Babel build, restored from backup, holds about the review's CURIEs, so
# that `build --extract` can add a column for a release that NodeNorm no longer serves (babel_build.py).
#
# `score` prints the two numbers for each writer from an edited CSV.
#
# What the other columns do and do not mean:
#   - A writer's column is `yes` if it made the statement, and `implied` if the statement must hold
#     whenever what it did write holds: implied() has the rules. A statement that is only implied
#     counts towards complete, not towards usable.
#   - `result_<release>` is whether the assertion passes on that Babel release today. It does not say
#     whether the assertion is right: one that describes an unfixed problem should fail. NodeNorm ES
#     answers for each release it holds, and an extract for one it does not; NameRes serves one, so its
#     assertions are `n/a` on the others.
#     `unclear` is one that depends on which of two cliques an old build's NodeNorm used for a CURIE.
#     `invalid` is an assertion that can never pass, such as one with a malformed CURIE.
#   - Nothing is built for a pull request, so a fix shows only from the first release that contains it,
#     which is `fix_in_build`. GitHub is asked whether that release contains the merge, because a
#     release's name is not a cut-off date. Babel records both a tag and a code version for each
#     build, and the answer is `unclear` where they disagree or one is missing.
#
# Reports, assertions and what the services return are untrusted (see AGENTS.md, "Untrusted Input").
# Both files are meant to be committed, so Google links are replaced in them (links.py) and characters
# that do not print are escaped, and a cell that a spreadsheet would run as a formula is quoted.
#
# Needs GITHUB_TOKEN, as assertion_authors.py does. Run as:
#   uv run python -m babel_validation.tools.review_drafts build \
#       --draft opus=docs/draft-assertions/draft-assertions-opus.json \
#       --draft sonnet=docs/draft-assertions/draft-assertions-sonnet.json \
#       --review docs/draft-assertions/review.csv --reports docs/draft-assertions/reports.md
#   uv run python -m babel_validation.tools.review_drafts score docs/draft-assertions/review.csv

import argparse
import csv
import datetime
import json
import re
import statistics
import sys
from pathlib import Path

import requests
import yaml

from babel_validation.assertions import ASSERTION_HANDLERS, CONFLATIONS_KEY, NameResTest
from babel_validation.core.babel_release import babel_release_date
from babel_validation.core.testrow import TestStatus
from babel_validation.services.nameres import CachedNameRes
from babel_validation.services.nodenorm import CONFLATION_FLAGS, CachedNodeNorm, ConflatedNodeNorm, ReleaseNodeNorm
from babel_validation.services.service_checks import (
    biolink_model_version,
    get_status,
    offered_babel_releases,
    parse_babel_version,
)
from babel_validation.sources.github.github_issues_test_cases import _NoAliasSafeLoader
from babel_validation.tools.assertion_authors import GitHub, get_token
from babel_validation.tools.babel_build import BuildNodeNorm, NotExtracted, ancestors_in, extract
from babel_validation.tools.claims import claim_key, claim_text, claims, curie_key, parse
from babel_validation.tools.generate_report import read_targets
from babel_validation.tools.links import link_warnings, without_google_links

VERDICTS = ("yes", "no", "unsure", "")
MAINTAINER = "maintainer"
# In the file, the writers come after `notes` and the results after the writers.
REVIEW_COLUMNS = ("issue", "url", "assertion", "labels", "follows_from_report", "notes")
ISSUE_COLUMNS = ("issue_state", "fix_in_build")
RESULT_PREFIX = "result_"
BIOLINK_MODEL_URL = "https://raw.githubusercontent.com/biolink/biolink-model/{version}/biolink-model.yaml"
BABEL = "NCATSTranslator/Babel"
CURIES_PER_REQUEST = 200


def implied(claim: tuple, written: set[tuple]) -> bool:
    """
    Whether a claim must hold whenever all of the `written` claims do.

    Only what follows whatever Babel says, so a false `implied` cannot hide a statement that a writer
    left out. A type or a label is never implied: a conflation can change either.
    """
    name, conflations, *params = claim_key(claim)
    others = [claim_key(other) for other in written]
    if name == "resolveswith":
        # Whatever shares a clique still does with more conflations on. Groups that have a CURIE in
        # common are one group.
        reached = set()
        groups = [o[2] for o in others if o[0] == name and o[1] <= conflations]
        [wanted] = params
        frontier = {next(iter(wanted))} if wanted else set()
        while frontier - reached:
            reached |= frontier
            frontier = set().union(*(group for group in groups if group & reached))
        return bool(wanted) and wanted <= reached
    if name == "doesnotresolvewith":
        # Whatever is separate still is with fewer conflations on. Only for the same CURIEs, as
        # the assertion says that they are not all the same, not that every two of them differ.
        return any(o[0] == name and o[1] >= conflations and o[2:] == tuple(params) for o in others)
    if name in ("resolves", "doesnotresolve"):
        # Conflations join cliques; they do not decide whether a CURIE is in one.
        if any(o[0] == name and o[2:] == tuple(params) for o in others):
            return True
        [curie] = params
        return name == "resolves" and any(
            (o[0] == "resolveswith" and curie in o[2])
            or (o[0] == "resolveswithtype" and curie == o[3])
            or (o[0] == "haslabel" and curie == o[2])
            for o in others
        )
    return False


def _params(claim: tuple) -> list[str]:
    """A claim's params as a flat list, without its conflations."""
    return [p for param in claim[2:] for p in (sorted(param) if isinstance(param, frozenset) else [param])]


class Runner:
    """Runs claims against one target's services, remembering what went wrong in `errors`."""

    def __init__(self, nodenorm, nameres, nameres_release: str | None, builds: dict[str, BuildNodeNorm] | None = None):
        """:param builds: the releases to answer from an extract of the build's files, not from NodeNorm."""
        self.nodenorm = nodenorm
        self.nameres = nameres
        self.nameres_release = nameres_release
        self.builds = builds or {}
        self.errors: list[str] = []
        self.not_extracted: set[str] = set()

    def warm(self, all_claims, releases: list[str]) -> None:
        """Ask NodeNorm about every CURIE in a few large requests, so that run() and label() need none."""
        wanted = {frozenset(CONFLATION_FLAGS): set()}
        for claim in all_claims:
            curies = ASSERTION_HANDLERS[claim[0]].curie_params(_params(claim))
            wanted[frozenset(CONFLATION_FLAGS)].update(curies)
            wanted.setdefault(claim[1], set()).update(curies)
        for release in releases:
            if release in self.builds:
                continue
            for conflations, curies in wanted.items():
                nodenorm = ConflatedNodeNorm(ReleaseNodeNorm(self.nodenorm, release), conflations)
                ordered = sorted(curies)
                for start in range(0, len(ordered), CURIES_PER_REQUEST):
                    try:
                        nodenorm.normalize_curies(ordered[start : start + CURIES_PER_REQUEST])
                    except Exception as error:
                        # run() asks again for each claim, and reports what still fails.
                        print(f"Warning: a bulk request failed ({type(error).__name__}).", file=sys.stderr)

    def run(self, claim: tuple, release: str) -> str:
        """
        pass, fail, error, invalid (it can never pass), n/a (nothing to ask on this release) or unclear.

        Only a restored build can be `unclear`: it has a CURIE in two cliques, and the result depends on
        which of them NodeNorm would have used.
        """
        if release not in self.builds:
            return self._run_on(ReleaseNodeNorm(self.nodenorm, release), claim, release)
        curies = ASSERTION_HANDLERS[claim[0]].curie_params(_params(claim))
        results = {self._run_on(nodenorm, claim, release) for nodenorm in self.builds[release].readings(curies)}
        return results.pop() if len(results) == 1 else "unclear"

    def _run_on(self, nodenorm, claim: tuple, release: str) -> str:
        name, conflations = claim[:2]
        handler = ASSERTION_HANDLERS[name]
        params = _params(claim)
        if handler.TAKES_CONFLATIONS:
            params.append(f"{CONFLATIONS_KEY}={'+'.join(sorted(conflations)) or 'none'}")
        if handler.why_rejected(params):
            return "invalid"
        try:
            if isinstance(handler, NameResTest):
                if release != self.nameres_release:
                    return "n/a"
                results = list(handler.test_with_nameres([params], nodenorm, self.nameres))
            else:
                results = list(handler.test_with_nodenorm([params], nodenorm))
        except NotExtracted as error:
            self.not_extracted.add(str(error))
            return "n/a"
        except Exception as error:
            # The type and claim only: the message can hold anything a service returned.
            self.errors.append(f"{claim_text(claim)!r} on {release}: {type(error).__name__}")
            return "error"
        if not results:
            return "n/a"
        return "pass" if all(result.status == TestStatus.Passed for result in results) else "fail"

    def label(self, claim: tuple, releases: list[str]) -> str:
        """What the newest release that has each of the claim's CURIEs calls it."""
        found = []
        for curie in ASSERTION_HANDLERS[claim[0]].curie_params(_params(claim)):
            found.append(f"{curie} = {self._label_of(curie, releases)}")
        return "; ".join(found)

    def _label_of(self, curie: str, releases: list[str]) -> str:
        for release in reversed(releases):
            nodenorm = ConflatedNodeNorm(
                self.builds.get(release) or ReleaseNodeNorm(self.nodenorm, release), CONFLATION_FLAGS
            )
            try:
                node = nodenorm.normalize_curie(curie)
            except NotExtracted:
                self.not_extracted.add(curie)
                continue
            except Exception as error:
                self.errors.append(f"the label of {curie!r} on {release}: {type(error).__name__}")
                return "(error)"
            if not node:
                continue
            for identifier in node.get("equivalent_identifiers") or []:
                if curie_key(identifier.get("identifier", "")) == curie_key(curie) and identifier.get("label"):
                    return identifier["label"]
            return f"(in a clique called {node['id'].get('label') or node['id']['identifier']})"
        return "(not found)"


def _issue_name(item: dict) -> str:
    return f"{item['repository'].rpartition('/')[2]}#{item['number']}"


def _printable(text: str, keep: str = "") -> str:
    return "".join(c if c.isprintable() or c in keep else repr(c)[1:-1] for c in text)


def _cell(text: str) -> str:
    """Text from outside as a cell: a leading apostrophe is what stops a spreadsheet running a formula."""
    text = _printable(text)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@") else text


def _claim_in(text: str) -> tuple | None:
    """The one claim that a row's assertion makes, or None if it is not one the harness could run."""
    parsed = parse(text if "{{" in text else f"{{{{BabelTest|{text}}}}}", "a row of the review")
    found = [] if parsed["unknown"] else list(claims(parsed["assertions"]))
    return found[0] if len(found) == 1 else None


def build_rows(items, drafts, earlier, releases, run, label, states) -> list[dict]:
    """
    The rows of the review: one for each statement that anyone made about each issue.

    :param items: the issues, as draft_assertions.py records them.
    :param drafts: for each model, the text it drafted for each issue's URL.
    :param earlier: read_review()'s rows, whose verdicts, notes and added rows are kept.
    :param run: called with a claim and a release, for its result.
    :param label: called with a claim, for the names of its CURIEs.
    :param states: for each issue's URL, its ISSUE_COLUMNS.
    """
    names = [_issue_name(item) for item in items]
    unknown = sorted({row["issue"] for row in earlier} - set(names))
    if unknown:
        sys.exit(f"The review has rows for issues with no draft: {unknown!r}")
    rows = []
    for item, name in zip(items, names, strict=True):
        texts = {MAINTAINER: "\n".join(item["reference"])} | {
            model: text[item["url"]] for model, text in drafts.items()
        }
        written = {writer: claims(parse(text, name)["assertions"]) for writer, text in texts.items()}
        # One row for each statement, in the spelling of the first to write it.
        statements = {}
        for found in written.values():
            for claim in sorted(found, key=claim_text):
                if claim[0] in ASSERTION_HANDLERS:
                    statements.setdefault(claim_key(claim), claim)
        by_text = {_cell(claim_text(claim)): key for key, claim in statements.items()}

        def row_for(assertion, claim, verdict="", notes="", item=item, name=name, written=written):
            row = {"issue": name, "url": item["url"], "assertion": assertion}
            row["labels"] = _cell(label(claim)) if claim else ""
            row["follows_from_report"], row["notes"] = verdict, notes
            for writer, found in written.items():
                same = claim and claim_key(claim) in set(map(claim_key, found))
                row[writer] = "yes" if same else "implied" if claim and implied(claim, found) else ""
            for release in releases:
                row[f"{RESULT_PREFIX}{release}"] = run(claim, release) if claim else "n/a"
            return row | {column: _cell(states[item["url"]][column]) for column in ISSUE_COLUMNS}

        judged, kept = {}, []
        for row in earlier:
            if row["issue"] != name:
                continue
            claim = _claim_in(row["assertion"])
            key = by_text.get(row["assertion"]) or (claim and claim_key(claim))
            entered = (row["follows_from_report"], row["notes"])
            if key in statements:
                if any(entered) and judged.setdefault(key, entered) != entered:
                    sys.exit(f"The review judges one statement twice, differently: {name}, {row['assertion']!r}")
            elif any(entered) or not any(row[writer] for writer in writers_of(row)):
                kept.append((row["assertion"], claim, *entered))
        for key, claim in sorted(statements.items(), key=lambda entry: claim_text(entry[1])):
            rows.append(row_for(_cell(claim_text(claim)), claim, *judged.get(key, ())))
        rows.extend(row_for(*entry) for entry in kept)
    return rows


def writers_of(row: dict) -> list[str]:
    """The columns that say who wrote a statement, which are all that have no other meaning."""
    return [c for c in row if c not in (*REVIEW_COLUMNS, *ISSUE_COLUMNS) and not c.startswith(RESULT_PREFIX)]


def read_review(path: Path) -> list[dict]:
    """The rows of a review, as a spreadsheet application may have saved it. Exits on a bad verdict."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        missing = set(REVIEW_COLUMNS) - set(reader.fieldnames or ())
        if missing:
            sys.exit(f"{path} is not a review: it has no column {sorted(missing)!r}")
        rows = []
        for row in reader:
            row = {column: value or "" for column, value in row.items() if column}
            if not any(value.strip() for value in row.values()):
                continue
            row["follows_from_report"] = row["follows_from_report"].strip().lower()
            if row["follows_from_report"] not in VERDICTS:
                verdict = row["follows_from_report"][:100]
                sys.exit(f"{path}, line {reader.line_num}: follows_from_report is {verdict!r}, not yes, no or unsure")
            rows.append(row)
    return rows


def write_review(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def report_section(item: dict, filed: str, rows: list[dict]) -> str:
    """One issue's part of the reports page: the report as the models saw it, then its statements."""
    report = _printable(f"{item['title']}\n\n{item['report']}".replace("\r\n", "\n"), keep="\n\t").rstrip("\n")
    statements = "\n".join(f"{row['assertion']}\n    {row['labels']}".rstrip() for row in rows)
    # Longer than any run of backticks in the text, so that nothing in it can end the block.
    longest = max(map(len, re.findall("`+", report + statements)), default=0)
    fence = "`" * max(3, longest + 1)
    return (
        f"## {_issue_name(item)}\n\nFiled {filed}: <{item['url']}>\n\n{fence}text\n{report}\n{fence}\n\n"
        f"Statements to judge:\n\n{fence}text\n{statements}\n{fence}\n"
    )


def issue_state(state: str, closer: dict | None) -> str:
    """How an issue stands, and how it was last closed. `closer` is from issue_facts()."""
    if not closer:
        return state.lower()
    pull_request, commit = closer.get("pull_request"), closer.get("commit")
    if pull_request:
        number = f"{pull_request['repository']['name']}#{pull_request['number']}"
        how = f"{number}, merged {(pull_request['mergedAt'] or 'never')[:10]}"
    elif commit:
        how = f"commit {commit[:9]}, {closer['closedAt'][:10]}"
    else:
        how = None
    if state == "OPEN":
        return f"open, reopened after {how}" if how else "open, reopened"
    return f"closed by {how}" if how else f"closed by hand {closer['closedAt'][:10]}"


def fix_in_build(releases: list[str], in_releases: dict[str, bool | None]) -> str:
    """The first of these releases that contains a fix, naming any before it that we cannot tell about."""
    unclear = []
    for release in releases:
        if in_releases[release] is False:
            unclear = []  # If this release lacks it, so does every one before.
        if in_releases[release]:
            return "; ".join([release, *([f"unclear for {', '.join(unclear)}"] if unclear else [])])
        if in_releases[release] is None:
            unclear.append(release)
    return f"unclear for {', '.join(unclear)}" if unclear else "none yet"


ISSUE_FIELDS = """
  createdAt state
  timelineItems(itemTypes: [CLOSED_EVENT], last: 1) { nodes { ... on ClosedEvent {
    createdAt
    closer {
      __typename
      ... on PullRequest { ...fix }
      ... on Commit { oid associatedPullRequests(first: 1) { nodes { ...fix } } }
    }
  } } }
"""
FIX_FRAGMENT = """
fragment fix on PullRequest { number createdAt mergedAt mergeCommit { oid } repository { name nameWithOwner } }
"""
CONTAINS_QUERY = """
query($owner: String!, $name: String!, $tag: String!, $commit: String!) {
  repository(owner: $owner, name: $name) { ref(qualifiedName: $tag) { compare(headRef: $commit) { status } } }
}
"""
MANIFEST_QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    object(expression: "HEAD:releases/releases.yaml") { ... on Blob { text } }
  }
}
"""


class Releases:
    """Which Babel releases contain a commit, asking GitHub once for each pair."""

    def __init__(self, github: GitHub):
        self.github = github
        owner, _, name = BABEL.partition("/")
        self.babel = {"owner": owner, "name": name}
        manifest = github.graphql(MANIFEST_QUERY, self.babel)["repository"]["object"]
        entries = yaml.load(manifest["text"], Loader=_NoAliasSafeLoader)["releases"]
        self.code_versions = {entry["id"]: entry.get("babel") for entry in entries}
        self.answers = {}

    def _tag_contains(self, tag: str, commit: str) -> bool | None:
        if (tag, commit) not in self.answers:
            variables = self.babel | {"tag": f"refs/tags/{tag}", "commit": commit}
            ref = self.github.graphql(CONTAINS_QUERY, variables)["repository"]["ref"]
            # The commit is compared with the tag, so it is behind the tag that contains it.
            self.answers[tag, commit] = ref and ref["compare"]["status"] in ("BEHIND", "IDENTICAL")
        return self.answers[tag, commit]

    def contains(self, release: str, pull_request: dict) -> bool | None:
        """
        Whether a build has a merged pull request. None if its tag and the code version in its release
        notes disagree, or one is missing, unless the build is older than the pull request.
        """
        if babel_release_date(release) < datetime.date.fromisoformat(pull_request["createdAt"][:10]):
            return False
        commit = pull_request["mergeCommit"]["oid"]
        code_version = self.code_versions.get(release)
        if not isinstance(code_version, str):
            return None
        answers = {self._tag_contains(release, commit), self._tag_contains(code_version, commit)}
        return answers.pop() if len(answers) == 1 else None


def issue_facts(items: list[dict], releases: list[str]) -> dict[str, dict]:
    """For each issue's URL, its ISSUE_COLUMNS and the date it was `filed`, from GitHub."""
    github = GitHub(get_token())
    babel = Releases(github)
    facts = {}
    for repository in sorted({item["repository"] for item in items}):
        owner, _, name = repository.partition("/")
        ours = [item for item in items if item["repository"] == repository]
        numbered = " ".join(
            f"i{int(item['number'])}: issueOrPullRequest(number: {int(item['number'])}) {{ "
            f"... on Issue {{ {ISSUE_FIELDS} }} ... on PullRequest {{ createdAt state }} }}"
            for item in ours
        )
        query = f"query($owner: String!, $name: String!) {{ repository(owner: $owner, name: $name) {{ {numbered} }} }}"
        answer = github.graphql(query + FIX_FRAGMENT, {"owner": owner, "name": name})["repository"]
        for item in ours:
            node = answer[f"i{item['number']}"]
            if node is None:
                sys.exit(f"GitHub returned nothing for {item['url']!r}")
            closer, fix = _closer(node), ""
            pull_request = closer and closer["pull_request"]
            if pull_request and pull_request["repository"]["nameWithOwner"] != BABEL:
                fix = "not a Babel change"
            elif pull_request and pull_request["mergeCommit"]:
                fix = fix_in_build(releases, {release: babel.contains(release, pull_request) for release in releases})
            facts[item["url"]] = {
                "issue_state": issue_state(node["state"], closer),
                "fix_in_build": fix,
                "filed": node["createdAt"][:10],
            }
    return facts


def _closer(node: dict) -> dict | None:
    """What last closed an issue: the pull request or, failing that, the commit, if it was either."""
    events = [event for event in node.get("timelineItems", {}).get("nodes", []) if event]
    if not events:
        return None
    closer = events[-1]["closer"] or {}
    found = {"closedAt": events[-1]["createdAt"], "pull_request": None, "commit": None}
    if closer.get("__typename") == "PullRequest":
        found["pull_request"] = closer
    elif closer.get("__typename") == "Commit":
        found["pull_request"] = next(iter(closer["associatedPullRequests"]["nodes"]), None)
        found["commit"] = closer["oid"]
    return found


def load_drafts(paths: dict[str, Path]) -> tuple[list[dict], dict[str, dict[str, str]]]:
    """The issues, and each model's text for each. Exits unless every run was about the same assertions."""
    items, drafts = None, {}
    for model, path in paths.items():
        ran = without_google_links(json.loads(path.read_text(encoding="utf8"))["items"])
        about = [(item["url"], item["report"], item["reference"]) for item in ran]
        items = items or ran
        if about != [(item["url"], item["report"], item["reference"]) for item in items]:
            sys.exit(f"{path} is about other reports or assertions than the first --draft: --rescore both first.")
        drafts[model] = {item["url"]: item["draft"]["text"] or "" for item in ran}
        failed = [item["url"] for item in ran if parse(item["draft"]["text"], item["url"])["error"]]
        if failed:
            print(f"Warning: {model}'s drafts for {failed!r} do not parse, so they have no rows.", file=sys.stderr)
    return items, drafts


def _target(targets_ini: str, target: str):
    targets, _, config = read_targets(targets_ini)
    if target not in targets:
        sys.exit(f"No target {target!r} in {targets_ini}: it has {targets!r}")
    return config[target]


def connect(targets_ini: str, target: str) -> tuple[Runner, list[str]]:
    """A Runner for a target, and the Babel releases it can be asked about, oldest first."""
    info = _target(targets_ini, target)
    releases = sorted(offered_babel_releases(info)[1], key=babel_release_date)
    nameres_release = parse_babel_version(*get_status(info, "NameResURL"))
    nodenorm, nameres = CachedNodeNorm.from_url(info["NodeNormURL"]), CachedNameRes.from_url(info["NameResURL"])
    return Runner(nodenorm, nameres, nameres_release), releases


def biolink_model(targets_ini: str, target: str) -> tuple[str, dict]:
    """The Biolink Model that a target's NodeNorm loads: its version, and the parsed model."""
    version = "v" + ".".join(map(str, biolink_model_version(_target(targets_ini, target))))
    response = requests.get(BIOLINK_MODEL_URL.format(version=version), timeout=60)
    response.raise_for_status()
    return version, yaml.load(response.text, Loader=_NoAliasSafeLoader)


def extract_build(args) -> int:
    """Save what a build restored from backup holds about every CURIE in a review."""
    if not babel_release_date(args.release):
        sys.exit(f"{args.release!r} is not a Babel release name such as '2022dec2'")
    made = [claim for row in read_review(args.review) if (claim := _claim_in(row["assertion"]))]
    curies = {curie for claim in made for curie in ASSERTION_HANDLERS[claim[0]].curie_params(_params(claim))}
    version, model = biolink_model(args.targets_ini, args.target)
    found = extract(args.build, curies)
    types = sorted({clique["type"] for clique in found["cliques"]})
    ancestors = {biolink_type: ancestors_in(model, biolink_type) for biolink_type in types}
    record = {"release": args.release, "biolink_model": version, "ancestors": ancestors} | found
    record = without_google_links(record)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=1) + "\n", encoding="utf8")

    holding = {}
    for clique in record["cliques"]:
        for identifier in clique["identifiers"]:
            holding.setdefault(identifier["i"].upper(), []).append(clique["compendium"])
    absent = [curie for curie in record["looked_for"] if curie.upper() not in holding]
    for warning in link_warnings([record]):
        print(f"Warning, check before committing: {warning}", file=sys.stderr)
    for curie, compendia in holding.items():
        if len(compendia) > 1:
            print(f"{curie!a} is in {len(compendia)} cliques, in {', '.join(compendia)}: results may be unclear")
    print(f"Read {', '.join(record['compendia'])}")
    print(f"Conflations: {', '.join(record['conflations'])}")
    print(f"Wrote {len(record['cliques'])} cliques to {args.out}. {len(absent)} of {len(curies)} CURIEs are in none:")
    print(f"  {', '.join(map(ascii, absent))}")
    return 0


def load_builds(paths: list[Path], offered: list[str]) -> dict[str, BuildNodeNorm]:
    """For each release that extract_build() saved, what answers for it."""
    builds = {}
    for path in paths:
        build = BuildNodeNorm(json.loads(path.read_text(encoding="utf8")))
        if build.release in (*offered, *builds):
            sys.exit(f"{path} is a second source of answers for Babel {build.release}")
        builds[build.release] = build
    return builds


REPORTS_HEADER = """\
# The reports behind the drafted assertions

Each report as the models were given it: the title it was filed under and its text before any assertion was
added. Read it beside the rows for the same issue in [`{review}`](./{review}), where the verdicts go. The
[README](./README.md) says how.

This page is written by `review_drafts build` (`src/babel_validation/tools/review_drafts.py`), so edits to it
are lost.
"""


def build(args) -> int:
    paths = {}
    for draft in args.draft:
        model, separator, path = draft.partition("=")
        if not separator or not re.fullmatch(r"[a-z0-9.-]+", model) or model in (*paths, MAINTAINER):
            sys.exit(f"--draft takes a new lower-case name for the model and a file, as opus=FILE, not {draft!r}")
        paths[model] = Path(path)
    items, drafts = load_drafts(paths)
    earlier = without_google_links(read_review(args.review)) if args.review.exists() else []
    runner, releases = connect(args.targets_ini, args.target)
    runner.builds = load_builds(args.extract, releases)
    releases = sorted([*releases, *runner.builds], key=babel_release_date)
    facts = issue_facts(items, releases)

    texts = [
        text for item in items for text in ("\n".join(item["reference"]), *(d[item["url"]] for d in drafts.values()))
    ]
    known = {c for text in texts for c in claims(parse(text, "x")["assertions"]) if c[0] in ASSERTION_HANDLERS}
    runner.warm(known, releases)
    rows = build_rows(
        items,
        drafts,
        earlier,
        releases,
        run=runner.run,
        label=lambda claim: runner.label(claim, releases),
        states=facts,
    )
    rows = without_google_links(rows)
    sections = [
        report_section(item, facts[item["url"]]["filed"], [r for r in rows if r["url"] == item["url"]])
        for item in items
    ]
    page = without_google_links("\n".join([REPORTS_HEADER.format(review=args.review.name), *sections]))

    write_review(args.review, rows)
    args.reports.parent.mkdir(parents=True, exist_ok=True)
    args.reports.write_text(page, encoding="utf8")
    for warning in link_warnings([rows, page]):
        print(f"Warning, check before committing: {warning}", file=sys.stderr)
    for error in runner.errors:
        print(f"Error: could not run {error}", file=sys.stderr)
    if runner.not_extracted:
        print(
            f"Warning: n/a on a restored build, which was not searched for {sorted(runner.not_extracted)!r}: "
            "extract it again",
            file=sys.stderr,
        )
    print(f"Wrote {len(rows)} rows about {len(items)} issues to {args.review}, on Babel {', '.join(releases)}")
    return 1 if runner.errors else 0


def _share(rows: list[dict], counted) -> tuple[int, int]:
    return sum(1 for row in rows if counted(row)), len(rows)


def _mean_by_issue(rows: list[dict], counted) -> float | None:
    issues = dict.fromkeys(row["issue"] for row in rows)
    shares = [_share([row for row in rows if row["issue"] == issue], counted) for issue in issues]
    return statistics.mean(some / total for some, total in shares) if shares else None


def score(rows: list[dict]) -> dict:
    """
    How usable and how complete each writer's statements are, by the reviewer's verdicts.

    Each is counted over all the rows, as (how many, of how many), and as the mean of each issue's
    share, because an issue that lists 25 identifiers has 25 rows. `unsure` and blank count for nothing.
    """
    verdicts = [row["follows_from_report"] for row in rows]
    result = {
        "rows": len(rows),
        "judged": verdicts.count("yes") + verdicts.count("no"),
        "unsure": verdicts.count("unsure"),
        "blank": verdicts.count(""),
        "writers": {},
    }
    supported = [row for row in rows if row["follows_from_report"] == "yes"]
    for writer in writers_of(rows[0]) if rows else []:
        wrote = [row for row in rows if row[writer] == "yes" and row["follows_from_report"] in ("yes", "no")]

        def follows(row):
            return row["follows_from_report"] == "yes"

        def made(row, writer=writer):
            return row[writer] in ("yes", "implied")

        result["writers"][writer] = {
            "usable": _share(wrote, follows),
            "usable_by_issue": _mean_by_issue(wrote, follows),
            "complete": _share(supported, made),
            "complete_by_issue": _mean_by_issue(supported, made),
        }
    return result


def print_score(args) -> int:
    result = score(read_review(args.review))
    print(
        f"{result['judged']} of {result['rows']} rows judged, {result['unsure']} unsure, {result['blank']} not reviewed"
    )

    def shown(share, by_issue):
        some, total = share
        return "nothing judged" if not total else f"{some}/{total} = {some / total:.0%}, by issue {by_issue:.0%}"

    for writer, measured in result["writers"].items():
        print(f"{writer}:")
        for measure in ("usable", "complete"):
            print(f"  {measure}: {shown(measured[measure], measured[f'{measure}_by_issue'])}")
    if result["unsure"] or result["blank"]:
        print("These will change as the remaining rows are judged.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="List drafted assertions for a person to judge, and score them.")
    commands = parser.add_subparsers(required=True)
    builder = commands.add_parser("build", help="write the review, keeping the verdicts already in it, and the reports")
    builder.add_argument("--draft", required=True, action="append", metavar="MODEL=FILE", help="from draft_assertions")
    builder.add_argument("--review", required=True, type=Path, help="the CSV to write, or to bring up to date")
    builder.add_argument("--reports", required=True, type=Path, help="the Markdown page of reports to write")
    builder.add_argument(
        "--extract", default=[], action="append", type=Path, metavar="FILE", help="an older release, from extract"
    )
    builder.set_defaults(command=build)
    extractor = commands.add_parser("extract", help="save what an old Babel build holds about a review's CURIEs")
    extractor.add_argument("--build", required=True, type=Path, help="a directory with its compendia/ and conflation/")
    extractor.add_argument("--release", required=True, help="the Babel release it is, such as 2022dec2")
    extractor.add_argument("--review", required=True, type=Path, help="the CSV whose CURIEs to look for")
    extractor.add_argument("--out", required=True, type=Path, help="the JSON file to write, for build --extract")
    extractor.set_defaults(command=extract_build)
    for command in (builder, extractor):
        command.add_argument("--target", default="prod", help="whose services, or whose Biolink Model, to use")
        command.add_argument("--targets-ini", default="tests/targets.ini")
    scorer = commands.add_parser("score", help="print how usable and how complete each writer's assertions are")
    scorer.add_argument("review", type=Path)
    scorer.set_defaults(command=print_score)
    args = parser.parse_args(argv)
    return args.command(args)


if __name__ == "__main__":
    sys.exit(main())
