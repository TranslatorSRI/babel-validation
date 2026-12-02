"""Carry reports from an upstream issue tracker into component issues, and back again.

People who use a system built on NodeNorm and NameRes report problems in that system's own
tracker, not in Babel's. Someone then has to work out which reports are Babel's, file or find a
Babel issue with BabelTests for each, tell the reporter where it went, and come back when it is
fixed. docs/feedback-triage.md describes that process; this module is the deterministic part.

It works on a **triage repository**: a private Git repository, cloned to data/babel-triage/ in
the main checkout, that holds

    config.yaml           which tracker to read, which reports are ours, which repositories
                          count as components
    survey.json, .md      every report in scope, with the state computed from its comments and
                          from the component issues it links
    queue/<N>.yaml        one entry per report somebody is working on or has drafted an answer
                          for, from the claim until the answer is posted upstream
    queue/<N>.reply.md    the proposed answer, ready to paste
    README.md             an index of the queue

The upstream tracker is private and this repository is public, which is why none of that is
kept here, and why this module names no tracker: config.yaml does.

Commands (``uv run python -m babel_validation.tools.feedback_triage <command>``):

    survey      read the tracker, recompute every state, drop entries whose answer was posted
    next        claim the next report nobody has claimed and print it
    claim N     claim one report
    release N   give a claim back
    status      what is claimed and what is waiting for review
    sync        check every entry, rebuild the index, commit and push
    check FILE  run the BabelTests in a draft against several targets
    link        print a Babel Explorer link

Several sessions can work at once. Each report has its own files, so two sessions never edit
the same one; a claim is an exclusive create of queue/<N>.yaml; and every Git operation in the
triage clone happens here, under one file lock. A session must not run git there itself.

This is the one tool that reads GitHub through the ``gh`` command and not with
``github_token()``: the token the test suite runs with cannot read a private tracker, and this
never runs in CI.
"""

import argparse
import datetime
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode

import yaml
from filelock import FileLock

from babel_validation.sources.github.github_issues_test_cases import _NoAliasSafeLoader, body_has_tests
from babel_validation.tools.generate_report import read_targets, sanitize

EXPLORER = "https://translatorsri.github.io/babel-explorer/"

# States a report can be in, in the order `next` hands them out: what nobody has answered
# first, then what may be ready to be called fixed, then conversations that moved on.
STATES = ["unanswered", "all-linked-closed", "follow-up", "answered-no-link", "waiting"]

VERDICTS = {"babel", "not-babel", "fixed", "not-reproducible", "needs-you"}
# A verdict whose entry asks the maintainer a question instead of proposing an answer.
VERDICTS_WITHOUT_REPLY = {"needs-you"}

_CLAIM_KEYS = {"feedback", "title", "state", "owner", "claimed_at"}
_DRAFT_KEYS = _CLAIM_KEYS | {"seen", "verdict", "summary"}
_ENTRY_KEYS = _DRAFT_KEYS | {"curies", "evidence", "babel_issues", "check", "notes"}
_CONFIG_KEYS = {"upstream", "labels", "assignee", "me", "components", "aliases", "agent_markers", "drafted_cap"}

_REPO_RE = re.compile(r"[\w.-]{1,39}/[\w.-]{1,100}")
_ISSUE_ID_RE = re.compile(r"[\w.-]{1,39}/[\w.-]{1,100}#\d{1,9}")
_TIMESTAMP_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")

# A reference to an issue or pull request in a named repository: a GitHub URL or owner/repo#N.
# The lookbehind matters. Without it a match attempt starts at every position of a long run of
# word characters and scans the rest of the run, which is quadratic on text a reporter controls.
_REF_RE = re.compile(r"(?<![\w.-])([\w.-]{1,39}/[\w.-]{1,100})(?:/(?:issues|pull)/|#)(\d{1,9})")


def now_utc() -> str:
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- config ---------------------------------------------------------------------------------


def parse_config(text: str) -> dict:
    """Check config.yaml and return it, with ``components`` as {lower-cased name: current name}.

    ``aliases`` maps a repository's old name to its current one, so that a link written before a
    rename still counts. The config is trusted (it is the maintainer's own file), but a typo in it
    would quietly survey the wrong reports, so nothing in it is ignored.
    """
    config = yaml.load(text, Loader=_NoAliasSafeLoader)
    if not isinstance(config, dict):
        raise ValueError("config.yaml must be a mapping")
    unknown = sorted(set(config) - _CONFIG_KEYS)
    if unknown:
        raise ValueError(f"config.yaml has unknown key(s) {unknown!r}")
    if "upstream" not in config:
        raise ValueError("config.yaml must name the upstream tracker: 'upstream: owner/name'")
    repositories = [config["upstream"], *config.get("components", []), *config.get("aliases", {})]
    for repository in repositories:
        if not isinstance(repository, str) or not _REPO_RE.fullmatch(repository):
            raise ValueError(f"config.yaml: {repository!r} is not a repository written as owner/name")
    if not config.get("components"):
        raise ValueError("config.yaml must list at least one component repository under 'components'")
    if not config.get("labels") and not config.get("assignee"):
        raise ValueError("config.yaml must give labels or an assignee, or every open report would be in scope")
    components = {name.lower(): name for name in config["components"]}
    for old, current in config.get("aliases", {}).items():
        if str(current).lower() not in components:
            raise ValueError(f"config.yaml: alias {old!r} points at {current!r}, which is not a component")
        components[old.lower()] = components[str(current).lower()]
    return {
        "upstream": config["upstream"],
        "labels": list(config.get("labels") or []),
        "assignee": config.get("assignee"),
        "me": config.get("me"),
        "components": components,
        "agent_markers": list(config.get("agent_markers") or []),
        "drafted_cap": int(config.get("drafted_cap", 10)),
    }


# ---- reading a report -----------------------------------------------------------------------


def component_refs(text: str | None, components: dict[str, str]) -> list[str]:
    """The component issues and pull requests that *text* links, as sorted 'owner/repo#N'."""
    found = set()
    for match in _REF_RE.finditer(text or ""):
        current = components.get(match.group(1).lower())
        if current:
            found.add((current, int(match.group(2))))
    return [f"{repository}#{number}" for repository, number in sorted(found)]


def _login(comment: dict) -> str:
    return ((comment.get("author") or {}).get("login") or "").lower()


def classify(issue: dict, *, me: str, components: dict[str, str], linked: dict, agent_markers: list[str]) -> dict:
    """Say what one report needs, from its comments and the state of the issues it links.

    :param linked: {'owner/repo#N': {'state': 'open' | 'closed', ...}} for the linked issues
        whose state is known. One that is missing counts as not closed.

    The states, in the order they are decided:

    - ``unanswered``: *me* has never commented.
    - ``all-linked-closed``: every component issue it links is closed, so it may be time to
      say it is fixed.
    - ``follow-up``: somebody else has written since *me* last did.
    - ``waiting``: answered, and at least one linked issue is still open.
    - ``answered-no-link``: answered, but nothing links a component issue.

    A comment carrying one of *agent_markers* was written by a triage agent. It is reported as
    ``agent_triaged`` and never counts as an answer, whoever's account posted it.
    """
    comments = sorted(issue.get("comments") or [], key=lambda c: c.get("createdAt") or "")
    text = "\n".join([issue.get("body") or "", *[c.get("body") or "" for c in comments]])
    refs = component_refs(text, components)
    markers = [marker.lower() for marker in agent_markers]

    def by_agent(comment):
        body = (comment.get("body") or "").lower()
        return any(marker in body for marker in markers)

    mine = [c for c in comments if _login(c) == me.lower() and not by_agent(c)]
    last_mine = mine[-1]["createdAt"] if mine else None
    others_since = [c for c in comments if last_mine and c["createdAt"] > last_mine and _login(c) != me.lower()]

    if not mine:
        state = "unanswered"
    elif refs and all(linked.get(ref, {}).get("state") == "closed" for ref in refs):
        state = "all-linked-closed"
    elif others_since:
        state = "follow-up"
    elif refs:
        state = "waiting"
    else:
        state = "answered-no-link"
    return {
        "state": state,
        "refs": refs,
        "agent_triaged": any(by_agent(c) for c in comments),
        "others_since_me": len(others_since),
        "last_answered": last_mine,
    }


# ---- queue entries --------------------------------------------------------------------------


def _timestamp(value, what: str) -> str:
    # YAML reads an unquoted timestamp as a datetime, which is how a hand-edited entry arrives.
    if isinstance(value, datetime.datetime):
        if value.tzinfo:
            value = value.astimezone(datetime.UTC)
        value = value.strftime("%Y-%m-%dT%H:%M:%SZ")
    if not isinstance(value, str) or not _TIMESTAMP_RE.fullmatch(value):
        raise ValueError(f"{what} must be a UTC time like 2026-01-05T00:00:00Z, not {value!r}")
    return value


def _text(entry: dict, key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip() or value.strip().upper() == "TODO":
        raise ValueError(f"{where}: {key} must be filled in, not {value!r}")
    return value


def load_entry(path: Path) -> dict:
    """Read and check queue/<N>.yaml. Anything it cannot vouch for is an error, never skipped.

    An entry decides what gets said to a reporter, so it is held to the standard of
    tests/expectations.yaml: no unknown keys, no placeholder text, and a drafted entry must have
    its reply file unless its verdict is one that asks the maintainer instead.
    """
    path = Path(path)
    where = f"queue/{path.name}"
    entry = yaml.load(path.read_text(encoding="utf8"), Loader=_NoAliasSafeLoader)
    if not isinstance(entry, dict):
        raise ValueError(f"{where} must be a mapping")
    unknown = sorted(set(entry) - _ENTRY_KEYS)
    if unknown:
        raise ValueError(f"{where} has unknown key(s) {unknown!r}")
    if str(entry.get("feedback")) != path.stem:
        raise ValueError(f"{where} names issue {entry.get('feedback')!r}; the file name and 'feedback' must agree")
    if entry.get("state") not in ("claimed", "drafted"):
        raise ValueError(f"{where}: state must be 'claimed' or 'drafted', not {entry.get('state')!r}")
    for key in ("title", "owner"):
        _text(entry, key, where)
    entry["claimed_at"] = _timestamp(entry.get("claimed_at"), f"{where}: claimed_at")
    if entry["state"] == "claimed":
        return entry

    entry["seen"] = _timestamp(entry.get("seen"), f"{where}: seen")
    if entry.get("verdict") not in VERDICTS:
        raise ValueError(f"{where}: verdict must be one of {sorted(VERDICTS)!r}, not {entry.get('verdict')!r}")
    _text(entry, "summary", where)
    for key in ("curies", "check"):
        if not all(isinstance(item, str) for item in entry.get(key, [])):
            raise ValueError(f"{where}: {key} must be a list of strings")
    for evidence in entry.get("evidence", []):
        if not isinstance(evidence, dict) or set(evidence) - {"explorer", "observed"}:
            raise ValueError(f"{where}: each evidence item has 'explorer' and 'observed' only")
        if not str(evidence.get("explorer", EXPLORER)).startswith("https://"):
            raise ValueError(f"{where}: evidence link {evidence.get('explorer')!r} is not an https URL")
    for linked in entry.get("babel_issues", []):
        if not isinstance(linked, dict) or set(linked) - {"issue", "filed_by", "note"}:
            raise ValueError(f"{where}: each babel_issues item has 'issue', 'filed_by' and 'note' only")
        if not _ISSUE_ID_RE.fullmatch(str(linked.get("issue"))):
            raise ValueError(f"{where}: {linked.get('issue')!r} is not an issue written as owner/repo#N")
        if linked.get("filed_by") not in ("agent", "existing"):
            raise ValueError(f"{where}: filed_by must be 'agent' or 'existing' for {linked['issue']}")
    reply = path.with_name(f"{path.stem}.reply.md")
    if entry["verdict"] not in VERDICTS_WITHOUT_REPLY and not (reply.is_file() and reply.read_text().strip()):
        raise ValueError(f"{where} is drafted but queue/{reply.name} has no reply in it")
    return entry


def entry_status(entry: dict, issue: dict | None, me: str) -> str:
    """Where an entry stands against the report as it is now.

    - ``gone``: the report is closed or no longer in scope.
    - ``claimed``: somebody is working on it.
    - ``posted``: *me* has commented since the entry was drafted, so the answer is up and the
      entry can go.
    - ``stale``: the report changed since the entry was drafted. Read it again before posting.
    - ``drafted``: waiting for review.
    """
    if issue is None:
        return "gone"
    if entry["state"] == "claimed":
        return "claimed"
    if any(_login(c) == me.lower() and c["createdAt"] > entry["seen"] for c in issue.get("comments") or []):
        return "posted"
    return "stale" if issue["updatedAt"] > entry["seen"] else "drafted"


def read_queue(triage_dir: Path) -> list[dict]:
    paths = sorted((Path(triage_dir) / "queue").glob("*.yaml"), key=lambda p: int(p.stem) if p.stem.isdigit() else 0)
    return [load_entry(path) for path in paths]


def claim(triage_dir, number: int, title: str, owner: str, now: str) -> str | None:
    """Claim report *number* for *owner*. Returns None on success, or whoever already has it.

    The claim is the exclusive creation of queue/<N>.yaml, which the filesystem makes atomic:
    of any number of sessions asking at once, exactly one creates the file.
    """
    queue = Path(triage_dir) / "queue"
    queue.mkdir(parents=True, exist_ok=True)
    path = queue / f"{int(number)}.yaml"
    entry = {"feedback": int(number), "title": title, "state": "claimed", "owner": owner, "claimed_at": now}
    try:
        with open(path, "x", encoding="utf8") as f:
            yaml.safe_dump(entry, f, sort_keys=False, allow_unicode=True)
    except FileExistsError:
        existing = yaml.load(path.read_text(encoding="utf8") or "{}", Loader=_NoAliasSafeLoader) or {}
        return str(existing.get("owner") or "another session")
    return None


def next_unclaimed(rows: list[dict], triage_dir, state: str | None = None) -> dict | None:
    """The first surveyed report with no queue file: by state as in STATES, then newest first."""
    queue = Path(triage_dir) / "queue"
    wanted = [state] if state else STATES
    candidates = [row for row in rows if row["state"] in wanted and not (queue / f"{row['number']}.yaml").exists()]
    candidates.sort(key=lambda row: (wanted.index(row["state"]), -row["number"]))
    return candidates[0] if candidates else None


# ---- rendering ------------------------------------------------------------------------------


def _cell(text, max_chars: int = 200) -> str:
    """Untrusted text for a Markdown table cell: escaped, on one line, and unable to end the cell."""
    return sanitize(text, max_chars).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("`", "'")


def _issue_link(issue_id: str) -> str:
    repository, number = issue_id.split("#")
    return f"[{issue_id}](https://github.com/{repository}/issues/{number})"


def render_index(entries: list[tuple[dict, str]], *, upstream: str) -> str:
    """README.md for the triage repository: one row per queue entry, with its status."""
    lines = [
        "# Triage queue",
        "",
        "Generated by `babel_validation.tools.feedback_triage`; edit the files under `queue/`, not this one.",
        "An entry leaves the queue when its reply has been posted on the report.",
        "",
        "| Report | Status | Verdict | What is going on | Issues | Evidence | Reply |",
        "|---|---|---|---|---|---|---|",
    ]
    for entry, status in entries:
        number = entry["feedback"]
        report = f"[#{number}](https://github.com/{upstream}/issues/{number}) {_cell(entry['title'], 80)}"
        if entry["state"] == "claimed":
            lines.append(f"| {report} | claimed by {_cell(entry['owner'])} since {entry['claimed_at']} | | | | | |")
            continue
        issues = "<br>".join(
            _issue_link(i["issue"]) + (" (filed by an agent)" if i["filed_by"] == "agent" else "")
            for i in entry.get("babel_issues", [])
        )
        evidence = "<br>".join(
            f"[Explorer]({e['explorer']})" if e.get("explorer") else _cell(e.get("observed", ""))
            for e in entry.get("evidence", [])
        )
        reply = "" if entry["verdict"] in VERDICTS_WITHOUT_REPLY else f"[reply](queue/{number}.reply.md)"
        lines.append(
            f"| {report} | **{status}** | {entry['verdict']} | {_cell(entry['summary'], 400)} | {issues} | {evidence} "
            f"| {reply} ([entry](queue/{number}.yaml)) |"
        )
    if not entries:
        lines.append("| *(empty)* | | | | | | |")
    return "\n".join(lines) + "\n"


def render_survey(rows: list[dict], *, upstream: str, when: str) -> str:
    """survey.md: every report in scope, grouped by state."""
    lines = [f"# Survey of {upstream}", "", f"{len(rows)} open reports in scope, read {when}.", ""]
    for state in STATES:
        group = sorted((row for row in rows if row["state"] == state), key=lambda row: -row["number"])
        lines += [f"## {state} ({len(group)})", ""]
        if not group:
            continue
        lines += ["| Report | Updated | Links | Notes |", "|---|---|---|---|"]
        for row in group:
            links = ", ".join(
                f"{_issue_link(ref)} {row['linked'].get(ref, {}).get('state', '?')}"
                + ("" if row["linked"].get(ref, {}).get("has_tests", True) else ", no tests")
                for ref in row["refs"]
            )
            notes = [
                "triage agent commented" if row["agent_triaged"] else "",
                f"{row['others_since_me']} comment(s) since the last answer" if row["others_since_me"] else "",
                f"queued: {row['queue']}" if row.get("queue") else "",
            ]
            lines.append(
                f"| [#{row['number']}]({row['url']}) {_cell(row['title'], 80)} | {row['updatedAt'][:10]} | {links} "
                f"| {'; '.join(note for note in notes if note)} |"
            )
        lines.append("")
    return "\n".join(lines)


def explorer_link(page: str, queries: list[str], *, targets: list[str], expected=(), preset: str | None = None) -> str:
    """A Babel Explorer link for the NodeNorm, NameRes or autocomplete page.

    Babel Explorer keeps its state in the URL fragment, so the query never reaches a server.

    :param queries: CURIEs for ``nodenorm``; search terms for ``nameres``, each optionally
        ending ``[[CURIE]]`` to say which result is expected; one search string for
        ``autocomplete``.
    """
    queries = [q for q in queries if q]
    if not queries:
        raise ValueError("A Babel Explorer link needs something to look up")
    if page == "nodenorm":
        params = [("curie", q) for q in queries]
    elif page == "nameres":
        params = [("term", q) for q in queries]
    elif page == "autocomplete":
        params = [("q", queries[0])] + ([("preset", preset)] if preset else [])
    else:
        raise ValueError(f"Babel Explorer has no page {page!r}: use nodenorm, nameres or autocomplete")
    params += [("target", target) for target in targets]
    params += [("expected", curie) for curie in expected] if page == "autocomplete" else []
    return f"{EXPLORER}{page}/#{urlencode(params)}"


# ---- the triage clone, git and gh -----------------------------------------------------------


def _run(command: list[str], cwd=None) -> str:
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"{' '.join(command[:3])} failed: {sanitize(result.stderr.strip(), 500)!r}")
    return result.stdout


def find_triage_dir(argument: str | None, cwd=None) -> Path:
    """Where the triage repository is cloned: ``--dir``, then ``BABEL_TRIAGE_DIR``, then
    data/babel-triage/ in the main checkout, found through the Git directory every worktree of
    this repository shares, so that a session in any worktree reaches the same clone."""
    if argument:
        return Path(argument)
    if os.environ.get("BABEL_TRIAGE_DIR"):
        return Path(os.environ["BABEL_TRIAGE_DIR"])
    common = _run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=cwd).strip()
    return Path(common).parent / "data" / "babel-triage"


def default_owner(cwd=None) -> str:
    """Who a claim is for: the worktree's directory name and this computer's name."""
    if os.environ.get("BABEL_TRIAGE_OWNER"):
        return os.environ["BABEL_TRIAGE_OWNER"]
    worktree = Path(_run(["git", "rev-parse", "--show-toplevel"], cwd=cwd).strip()).name
    try:
        # What the user calls the computer; a macOS hostname can change with the network.
        computer = _run(["scutil", "--get", "ComputerName"]).strip()
    except (RuntimeError, FileNotFoundError):
        computer = socket.gethostname()
    return f"{worktree}@{computer}"


def lock(triage_dir: Path) -> FileLock:
    """The one lock every write to the triage clone is made under."""
    return FileLock(str(Path(triage_dir) / ".git" / "babel-triage.lock"), timeout=300)


def pull(triage_dir: Path) -> None:
    branch = _run(["git", "symbolic-ref", "--short", "HEAD"], cwd=triage_dir).strip()
    if _run(["git", "ls-remote", "--heads", "origin", branch], cwd=triage_dir).strip():
        _run(["git", "pull", "--quiet", "--rebase", "--autostash", "origin", branch], cwd=triage_dir)


def commit_and_push(triage_dir: Path, message: str) -> str:
    """Commit everything in the triage clone and push it. Returns a line saying what happened.

    The push is confirmed against the remote, because a push from a flaky connection can fail
    without saying so, and a claim nobody else can see is not a claim.
    """
    _run(["git", "add", "-A", "."], cwd=triage_dir)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=triage_dir).returncode == 0:
        committed = "nothing to commit"
    else:
        try:
            _run(["git", "commit", "--quiet", "-m", message], cwd=triage_dir)
        except RuntimeError as e:
            # Usually a signing agent that is locked or did not answer. The files are written and
            # staged, so nothing is lost; signing is never bypassed to get past it.
            raise RuntimeError(f"{e}. Nothing was lost: the files are written. Run 'sync' again.") from None
        committed = "committed"
    if not _run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], cwd=triage_dir).strip():
        return committed
    branch = _run(["git", "symbolic-ref", "--short", "HEAD"], cwd=triage_dir).strip()
    pull(triage_dir)
    head = _run(["git", "rev-parse", "HEAD"], cwd=triage_dir).strip()
    for _attempt in range(2):
        try:
            _run(["git", "push", "--quiet", "-u", "origin", branch], cwd=triage_dir)
        except RuntimeError:
            pass
        remote = _run(["git", "ls-remote", "--heads", "origin", branch], cwd=triage_dir).split()
        if remote and remote[0] == head:
            return f"{committed}; pushed {head[:7]}"
    raise RuntimeError(f"Could not confirm that {head[:7]} reached the remote: run 'sync' again")


def gh_json(*arguments: str):
    return json.loads(_run(["gh", *arguments]))


def fetch_reports(config: dict) -> list[dict]:
    """Every open report in scope: carrying one of the labels, or assigned to the assignee."""
    limit = 2000
    fields = "number,title,body,labels,assignees,author,createdAt,updatedAt,comments,url"
    issues = gh_json(
        "issue", "list", "--repo", config["upstream"], "--state", "open", "--limit", str(limit), "--json", fields
    )
    if len(issues) >= limit:
        raise RuntimeError(f"{config['upstream']} has {limit} or more open issues: the survey would be incomplete")
    labels = {label.lower() for label in config["labels"]}
    assignee = (config["assignee"] or "").lower()

    def in_scope(issue):
        return bool(labels & {label["name"].lower() for label in issue["labels"]}) or (
            assignee and assignee in {a["login"].lower() for a in issue["assignees"]}
        )

    return [issue for issue in issues if in_scope(issue)]


def fetch_linked(refs: list[str], upstream: str) -> dict:
    """The state of each linked component issue. One that cannot be read is left out, and so
    counts as not closed."""
    linked = {}
    for ref in refs:
        repository, number = ref.split("#")
        try:
            issue = gh_json("api", f"repos/{repository}/issues/{number}")
        except RuntimeError:
            continue
        body = issue.get("body") or ""
        linked[ref] = {
            "state": issue["state"],
            "title": issue["title"],
            "is_pr": "pull_request" in issue,
            "has_tests": body_has_tests(body),
            "links_back": upstream.lower() in body.lower(),
            "milestone": (issue.get("milestone") or {}).get("title"),
        }
    return linked


def survey(triage_dir: Path, config: dict) -> tuple[list[dict], list[str]]:
    """Recompute every report's state, write the survey and the index, and drop posted entries.

    Returns the survey rows and the messages about what happened to queue entries.
    """
    me = config["me"] or gh_json("api", "user")["login"]
    reports = fetch_reports(config)
    by_number = {report["number"]: report for report in reports}
    refs = sorted(
        {
            ref
            for r in reports
            for ref in classify(r, me=me, components=config["components"], linked={}, agent_markers=[])["refs"]
        }
    )
    linked = fetch_linked(refs, config["upstream"])

    messages, pairs = [], []
    for entry in read_queue(triage_dir):
        status = entry_status(entry, by_number.get(entry["feedback"]), me)
        if status == "posted":
            for path in (triage_dir / "queue").glob(f"{entry['feedback']}.*"):
                path.unlink()
            messages.append(f"#{entry['feedback']}: reply posted, entry removed")
            continue
        if status in ("stale", "gone"):
            messages.append(f"#{entry['feedback']}: {status}; read the report again before using this entry")
        pairs.append((entry, status))
    queued = {entry["feedback"]: status for entry, status in pairs}

    rows = []
    for report in reports:
        result = classify(
            report, me=me, components=config["components"], linked=linked, agent_markers=config["agent_markers"]
        )
        rows.append(
            {
                "number": report["number"],
                "title": report["title"],
                "url": report["url"],
                "createdAt": report["createdAt"],
                "updatedAt": report["updatedAt"],
                "labels": [label["name"] for label in report["labels"]],
                "comments": len(report["comments"]),
                **result,
                "linked": {ref: linked[ref] for ref in result["refs"] if ref in linked},
                "queue": queued.get(report["number"]),
            }
        )
    when = now_utc()
    (triage_dir / "survey.json").write_text(json.dumps({"read": when, "reports": rows}, indent=1) + "\n")
    (triage_dir / "survey.md").write_text(render_survey(rows, upstream=config["upstream"], when=when))
    (triage_dir / "README.md").write_text(render_index(pairs, upstream=config["upstream"]))
    return rows, messages


def rebuild_index(triage_dir: Path, config: dict) -> None:
    """Check every entry and rewrite README.md, without reading GitHub: an entry's status is
    whatever the last survey recorded for it."""
    recorded = {}
    if (triage_dir / "survey.json").is_file():
        recorded = {
            r["number"]: r.get("queue") for r in json.loads((triage_dir / "survey.json").read_text())["reports"]
        }
    pairs = [(entry, recorded.get(entry["feedback"]) or entry["state"]) for entry in read_queue(triage_dir)]
    (triage_dir / "README.md").write_text(render_index(pairs, upstream=config["upstream"]))


def target_services(targets: list[str], targets_ini: Path) -> dict:
    """{target: (NodeNorm, NameRes)} for the named targets in tests/targets.ini."""
    # Imported here so that surveying and claiming do not need the services' modules.
    from babel_validation import CachedNameRes, CachedNodeNorm

    _names, _allowlist, config = read_targets(targets_ini)
    unknown = [target for target in targets if target not in config]
    if unknown:
        raise ValueError(f"No target {unknown!r} in {targets_ini}")
    return {
        target: (
            CachedNodeNorm.from_url(config[target]["NodeNormURL"]),
            CachedNameRes.from_url(config[target]["NameResURL"]),
        )
        for target in targets
    }


def check_tests(text: str, services: dict) -> list[tuple[str, str, str, str]]:
    """Run the BabelTests in *text* on each target: (target, test, status, message) rows.

    Each params list is run on its own, so that a row can name the test it came from, as
    ``ResolvesWith('CHEBI:1', 'UMLS:C1')``: one assertion with ten params lists is otherwise ten
    indistinguishable rows. A params list that checks several CURIEs still gives a row for each.
    """
    from babel_validation import Assertion, parse_babel_tests, run_assertions

    rows = []
    for target, (nodenorm, nameres) in services.items():
        for assertion in parse_babel_tests(text, source_id="draft"):
            # An assertion without params (the Needed placeholder) is run as it is.
            for param_set in assertion.param_sets or [None]:
                one, label = assertion, assertion.assertion
                if param_set is not None:
                    one = Assertion(assertion.assertion, [param_set], issue_id="draft")
                if param_set:
                    label += "(" + ", ".join(sanitize(repr(param), 80) for param in param_set) + ")"
                report = run_assertions("draft", "", "open", [one], nodenorm=nodenorm, nameres=nameres)
                rows += [(target, label, "unknown assertion", "") for _name in report.unknown_assertions]
                rows += [(target, label, r.status.value, sanitize(r.message, 300)) for r in report.results]
                if report.error:
                    rows.append((target, label, "error", sanitize(repr(report.error), 300)))
    return rows


def check_summary(rows: list[tuple[str, str, str, str]]) -> dict[str, dict[str, int]]:
    """{target: {status: count}} for the rows check_tests() returned."""
    summary: dict[str, dict[str, int]] = {}
    for target, _label, status, _message in rows:
        summary.setdefault(target, {}).setdefault(status, 0)
        summary[target][status] += 1
    return summary


# ---- command line ---------------------------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dir", help="The triage repository's clone (default: see find_triage_dir)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("survey", help="Read the tracker and recompute every report's state")
    commands.add_parser("status", help="Show what is claimed and what is waiting for review")
    next_parser = commands.add_parser("next", help="Claim the next report nobody has claimed")
    next_parser.add_argument("--state", choices=STATES, help="Only reports in this state")
    next_parser.add_argument("--owner")
    claim_parser = commands.add_parser("claim", help="Claim one report")
    claim_parser.add_argument("number", type=int)
    claim_parser.add_argument("--owner")
    release_parser = commands.add_parser("release", help="Give a claim back")
    release_parser.add_argument("number", type=int)
    sync_parser = commands.add_parser("sync", help="Check every entry, rebuild the index, commit and push")
    sync_parser.add_argument("-m", "--message", default="Update the queue")
    check_parser = commands.add_parser("check", help="Run the BabelTests in a draft against several targets")
    check_parser.add_argument("file", type=Path)
    check_parser.add_argument("--target", action="append", help="A target in tests/targets.ini; may repeat")
    check_parser.add_argument("--targets-ini", type=Path, default=Path("tests/targets.ini"))
    link_parser = commands.add_parser("link", help="Print a Babel Explorer link")
    link_parser.add_argument("page", choices=["nodenorm", "nameres", "autocomplete"])
    link_parser.add_argument("queries", nargs="+")
    link_parser.add_argument("--target", action="append")
    link_parser.add_argument("--expected", action="append", default=[])
    link_parser.add_argument("--preset")
    args = parser.parse_args(argv)

    if args.command == "link":
        targets = args.target or ["dev", "ci", "test", "prod"]
        print(explorer_link(args.page, args.queries, targets=targets, expected=args.expected, preset=args.preset))
        return 0
    if args.command == "check":
        services = target_services(args.target or ["ci"], args.targets_ini)
        rows = check_tests(args.file.read_text(encoding="utf8"), services)
        for target, test, status, message in rows:
            print(f"{target:6} {status:8} {test}\n{'':16}{message}")
        for target, counts in check_summary(rows).items():
            print(f"{target}: " + ", ".join(f"{count} {status}" for status, count in sorted(counts.items())))
        if not rows:
            print("No BabelTests found in the draft.")
        return 0

    triage_dir = find_triage_dir(args.dir)
    if not (triage_dir / ".git").exists():
        sys.exit(f"No triage repository at {triage_dir}: clone it there, or pass --dir (docs/feedback-triage.md)")
    config = parse_config((triage_dir / "config.yaml").read_text(encoding="utf8"))

    if args.command == "status":
        entries = read_queue(triage_dir)
        for entry in entries:
            print(
                f"#{entry['feedback']:<6} {entry['state']:8} {entry['owner']}  since {entry['claimed_at']}  {entry['title']!r}"
            )
        drafted = sum(entry["state"] == "drafted" for entry in entries)
        print(f"{len(entries)} in the queue, {drafted} drafted and waiting for review (cap {config['drafted_cap']}).")
        return 0

    with lock(triage_dir):
        pull(triage_dir)
        if args.command == "survey":
            rows, messages = survey(triage_dir, config)
            for message in messages:
                print(message)
            for state in STATES:
                print(f"{sum(row['state'] == state for row in rows):4}  {state}")
            print(commit_and_push(triage_dir, f"Survey {config['upstream']}: {len(rows)} reports in scope"))
        elif args.command == "sync":
            rebuild_index(triage_dir, config)
            print(commit_and_push(triage_dir, args.message))
        elif args.command == "release":
            path = triage_dir / "queue" / f"{args.number}.yaml"
            if not path.is_file() or load_entry(path)["state"] != "claimed":
                sys.exit(f"#{args.number} is not a claim: a drafted entry leaves the queue when its reply is posted")
            path.unlink()
            rebuild_index(triage_dir, config)
            print(commit_and_push(triage_dir, f"Release #{args.number}"))
        else:  # next, claim
            rows = json.loads((triage_dir / "survey.json").read_text())["reports"]
            if args.command == "next":
                drafted = sum(entry["state"] == "drafted" for entry in read_queue(triage_dir))
                if drafted >= config["drafted_cap"]:
                    sys.exit(f"{drafted} entries are drafted and waiting for review: review some before taking more")
                row = next_unclaimed(rows, triage_dir, args.state)
                if row is None:
                    sys.exit("Nothing unclaimed" + (f" in state {args.state}" if args.state else "") + ".")
            else:
                row = next((row for row in rows if row["number"] == args.number), None)
                if row is None:
                    sys.exit(
                        f"#{args.number} is not in the last survey: run 'survey', or check it is open and in scope"
                    )
            owner = args.owner or default_owner()
            holder = claim(triage_dir, row["number"], row["title"], owner, now_utc())
            if holder:
                sys.exit(f"#{row['number']} is already claimed by {holder}")
            rebuild_index(triage_dir, config)
            pushed = commit_and_push(triage_dir, f"Claim #{row['number']} for {owner}")
            print(f"Claimed #{row['number']} for {owner} ({pushed})")
            print(
                json.dumps({k: row[k] for k in ("number", "title", "url", "state", "refs", "agent_triaged")}, indent=1)
            )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError) as e:
        # A failed command or an entry that cannot be vouched for: the message is the whole story.
        sys.exit(f"feedback_triage: {e}")
