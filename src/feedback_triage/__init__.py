"""Carry reports from an upstream issue tracker into component issues, and back again.

People who use a system built on NodeNorm and NameRes report problems in that system's own
tracker, not in Babel's. Someone then has to work out which reports are Babel's, file or find a
Babel issue with BabelTests for each, tell the reporter where it went, and come back when it is
fixed. docs/feedback-triage.md describes that process; this module is the deterministic part.

It works on a **triage repository**: a private Git repository, cloned to data/babel-triage/ in
this repository's main checkout, that holds

    config.yaml           which tracker to read, which reports are ours, which repositories
                          count as components
    survey.json, .md      every report in scope, with the state computed from its comments and
                          from the component issues it links
    queue/<N>.yaml        one entry per report somebody is working on or has drafted an answer
                          for, from the claim until the answer is posted upstream
    queue/<N>.reply.md    the proposed answer, ready to paste
    queue/released/       work handed back with `release --keep`, for the next claim
    queue/waiting/<N>.yaml  the entry of a report that has been answered, kept so that the work
                          is there when the report comes back, and saying what it waits for
    README.md             an index of the queue

The upstream tracker is private and this repository is public, which is why none of that is
kept here, and why this module names no tracker: config.yaml does.

Commands (``uv run python -m feedback_triage <command>``):

    survey      read the tracker, recompute every state, move entries whose answer was posted
                to queue/waiting/
    next        claim the next report nobody has claimed, with the rest of its group, leaving
                alone those that are answered and waiting
    claim N     claim one report
    file-issue  file a component issue for a claimed report, after checking the draft
    release N   give a claim back
    wait N      say an answered report's comments need no answer (the maintainer's call)
    status      what is claimed and what is waiting for review
    sync        check every entry, rebuild the index, commit and push
    check FILE  run the BabelTests in a draft against several targets
    link        print a Babel Explorer link
    graphs      print the Babel releases each target's knowledge graphs were built on, which say
                whether a reporter can see a fix yet

Several sessions can work at once. Each report has its own files, so two sessions never edit
the same one; a claim is an exclusive create of queue/<N>.yaml; and every Git operation in the
triage clone happens here, under one file lock. A session must not run git there itself.

This is the one tool that reads GitHub through the ``gh`` command and not with
``github_token()``: the token the test suite runs with cannot read a private tracker, and this
never runs in CI.
"""

import argparse
import copy
import datetime
import json
import os
import re
import socket
import subprocess
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlencode

import yaml
from filelock import FileLock

from babel_validation.sources.github.github_issues_test_cases import _NoAliasSafeLoader, body_has_tests
from babel_validation.tools.generate_report import fetch_graph_tiers, read_targets, sanitize, summarize_graph_tier

EXPLORER = "https://translatorsri.github.io/babel-explorer/"

# States a report can be in, in the order `next` hands them out: what nobody has answered
# first, then what may be ready to be called fixed, then conversations that moved on.
STATES = ["unanswered", "all-linked-closed", "follow-up", "answered-no-link", "waiting"]

VERDICTS = {"babel", "not-babel", "fixed", "not-reproducible", "needs-you"}
# A verdict whose entry asks the maintainer a question instead of proposing an answer.
VERDICTS_WITHOUT_REPLY = {"needs-you"}

# What an answered report waits for, which decides what brings it back (classify()):
# - fix: a component issue to be fixed. Only a comment that is more than an acknowledgement, or
#   every linked issue closing, brings it back, because most comments while a fix is pending are
#   "thanks, let me know when I can retest".
# - detail: somebody on the report to say more (a reporter's example, a confirmation that it is
#   fixed, another team's answer). Any comment from someone else brings it back.
WAITING_FOR = ("fix", "detail")

_CLAIM_KEYS = {"feedback", "url", "title", "state", "owner", "claimed_at"}
_DRAFT_KEYS = _CLAIM_KEYS | {"seen", "verdict", "summary"}
# In a waiting entry and, under 'answered', in a claim on an answered report: what the answer was and
# waits for, so that a survey still knows (answered_context()) and giving the claim back can put the
# entry back (release()).
_WAITING_KEYS = {"waiting_for", "posted", "posted_at", "seen_through"}
_ENTRY_KEYS = (
    _DRAFT_KEYS
    | _WAITING_KEYS
    | {"answered", "curies", "evidence", "babel_issues", "check", "notes", "actions", "next"}
)
# 'date', not 'on': YAML 1.1, which PyYAML reads, takes a bare `on:` key for the boolean true.
_ACTION_KEYS = {"date", "did", "links"}
_CONFIG_KEYS = {
    "upstream",
    "labels",
    "assignee",
    "me",
    "components",
    "aliases",
    "agent_markers",
    "drafted_cap",
    "file_unasked",
    "forbidden_in_issues",
    "reference_target",
}

_REPO_RE = re.compile(r"[\w.-]{1,39}/[\w.-]{1,100}")
_ISSUE_ID_RE = re.compile(r"[\w.-]{1,39}/[\w.-]{1,100}#\d{1,9}")
_TIMESTAMP_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")

# A reference to an issue or pull request in a named repository: a GitHub URL or owner/repo#N.
# The lookbehind matters. Without it a match attempt starts at every position of a long run of
# word characters and scans the rest of the run, which is quadratic on text a reporter controls.
_REF_RE = re.compile(r"(?<![\w.-])([\w.-]{1,39}/[\w.-]{1,100})(?:/(?:issues|pull)/|#)(\d{1,9})")


# A CURIE written in running text. The lookbehind keeps a match from starting inside a word or a
# URL, which also keeps it linear on a long run of letters; report_curies() then keeps only the
# ones whose prefix has two capitals and whose local part has a digit, which is what separates
# CHEBI:15365 from NOTE:this, biolink:Disease and width:100.
_CURIE_RE = re.compile(r"(?<![\w.:/])([A-Za-z][A-Za-z0-9_.]{1,30}):([A-Za-z0-9_.\-]{1,40})")
_OBO_PURL_RE = re.compile(r"obo/([A-Za-z]{2,12})_(\d{1,12})")
_TEST_CURIE_RE = re.compile(r"[A-Za-z][\w.]{0,30}:\S{1,100}")

# The last thing in every issue the tool files. `file-issue` adds it, so that it cannot be left out.
# Written for a reporter or a reader in Slack rather than a developer: unlike most agent-written
# issues, these are linked from the reply on the report, so users read them before a maintainer
# has checked them (docs/feedback-triage.md).
AGENT_NOTICE = (
    "*Filed by {agent} from the report linked above, without human review. "
    "Delete this notice once a maintainer has checked the issue.*"
)
_NOTICE_MARK = "without human review"


def now_utc() -> str:
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- config ---------------------------------------------------------------------------------


def load_yaml(text: str, where: str):
    """Parse one of the triage repository's files, hand-written YAML, with a syntax error as a
    ValueError that says which file and line: every command reads every entry, so the person who
    sees the error is often not the one who wrote the file."""
    try:
        return yaml.load(text, Loader=_NoAliasSafeLoader)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        line = f" line {mark.line + 1}" if mark else ""
        raise ValueError(f"{where}{line} is not valid YAML: {getattr(e, 'problem', None) or e}") from e


def parse_config(text: str) -> dict:
    """Check config.yaml and return it, with ``components`` as {lower-cased name: current name}.

    ``aliases`` maps a repository's old name to its current one, so that a link written before a
    rename still counts. The config is trusted (it is the maintainer's own file), but a typo in it
    would quietly survey the wrong reports, so nothing in it is ignored.
    """
    config = load_yaml(text, "config.yaml")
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
    file_unasked = []
    for repository in config.get("file_unasked") or []:
        if str(repository).lower() not in components:
            raise ValueError(f"config.yaml: file_unasked names {repository!r}, which is not a component")
        file_unasked.append(components[str(repository).lower()])
    forbidden = [str(pattern) for pattern in config.get("forbidden_in_issues") or []]
    for pattern in forbidden:
        try:
            re.compile(pattern)
        except re.error as e:
            raise ValueError(f"config.yaml: forbidden_in_issues pattern {pattern!r} is not a regular expression: {e}")
    if file_unasked and not forbidden:
        # Required rather than empty by default: without it a draft carrying a private report's
        # screenshot or result link is filed in public, and nothing says the check did not run.
        raise ValueError(
            "config.yaml lets issues be filed (file_unasked), so it must also list under forbidden_in_issues what "
            "must never appear in one: patterns for the tracker's screenshots and the UI's result links"
        )
    return {
        "upstream": config["upstream"],
        "file_unasked": file_unasked,
        "forbidden_in_issues": forbidden,
        "reference_target": str(config.get("reference_target", "ci")),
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


def _by_agent(comment: dict, agent_markers: list[str]) -> bool:
    """Whether a triage agent wrote the comment, whoever's account posted it: then it is never an
    answer, to classify() or to posted_answer()."""
    body = (comment.get("body") or "").lower()
    return any(marker.lower() in body for marker in agent_markers)


# Everything an acknowledgement may say, one pattern per clause: thanks, agreement, "I'll retest when
# it's out" and "let me know when it's out". In lower case, with straight apostrophes.
_WHEN = (
    r"(?:(?:after|for|until) the (?:next )?(?:fix|release)"
    r"|(?:when|once|if|when/if|if/when|after|until|as soon as) (?:"
    r"(?:it|this|that|the (?:next )?(?:fix|release))(?: is|'s| has been) "
    r"(?:out|ready|available|deployed|released|fixed|live|done)(?: to (?:re)?test)?"
    r"|(?:i|we) can (?:re)?test(?: it| this)?"
    r"|you need (?:a retest|me to retest|anything)(?: on (?:it|this|that))?))"
)
_ACKNOWLEDGEMENTS_RE = re.compile(
    r"(?:many )?(?:thanks|thank you|thx)(?: so much| very much| a lot| again)?"
    r"(?: for (?:(?:the|your) (?:quick |prompt )?(?:update|reply|response|help|explanation)"
    r"|bringing this up|looking into (?:it|this)|letting (?:me|us) know))?"
    r"|ok|okay|sounds (?:good|great)|great|perfect|got it|will do|noted|understood|(?:much )?appreciated"
    rf"|(?:(?:i|we)(?:'ll| will)|will) (?:wait|(?:re)?test)(?: it| this)?(?: {_WHEN})?"
    rf"|(?:please )?(?:keep (?:me|us) (?:posted|updated)|let (?:me|us) know)(?: {_WHEN})?"
)
_THUMBS_UP_RE = re.compile("\U0001f44d[\U0001f3fb-\U0001f3ff]?")


def is_acknowledgement(body: str | None) -> bool:
    """Whether a comment says nothing more than an acknowledgement ("thanks, let me know when I
    can retest"): every clause of it is one of _ACKNOWLEDGEMENTS_RE or a thumbs up, mentions aside.

    It lists what an acknowledgement may say and not what an objection would, because no list of
    objections is complete: "Thanks, unfortunately it never returns the gene" has no word that is
    obviously one. A comment it wrongly calls an acknowledgement goes unanswered, while one it
    wrongly refuses only brings the report back to be read, so "thanks, no rush" is not one.
    """
    text = re.sub(r"(?<![\w@])@[\w/-]+", " ", (body or "").lower().replace("\u2019", "'"))
    text, thumbs = _THUMBS_UP_RE.subn(".", text)
    clauses = [" ".join(clause.split()) for clause in re.split(r"[.,;!\n]", text)]
    clauses = [clause for clause in clauses if clause]
    return bool(clauses or thumbs) and all(_ACKNOWLEDGEMENTS_RE.fullmatch(clause) for clause in clauses)


def classify(
    issue: dict,
    *,
    me: str,
    components: dict[str, str],
    linked: dict,
    agent_markers: list[str],
    seen_through: str | None = None,
    waiting_for: str | None = None,
    entry_refs: list[str] = (),
) -> dict:
    """Say what one report needs, from its comments and the state of the issues it links.

    :param linked: {'owner/repo#N': {'state': 'open' | 'closed', 'closed_at': ..., ...}} for the
        linked issues whose state is known. One that is missing counts as not closed.
    :param seen_through: from the report's waiting entry, if it has one: comments up to this time
        have been read, so only later ones can make it a follow-up.
    :param waiting_for: from the same entry (WAITING_FOR). While it waits for a ``fix``, a
        comment that is_acknowledgement() does not make it a follow-up either; it is counted in
        ``acknowledgements`` so that survey.md still shows it. Once every linked issue has closed
        and the reporter has been told, no fix is pending, and "thanks, works now" is a follow-up.
    :param entry_refs: the issues the report's entry records (issue_refs()), used only if nothing
        on the report links a component issue. An entry also records the broad parent of a narrow
        issue, which can stay open for years: counted beside the report's own links, it would keep
        the report waiting after its problem is fixed.

    The states, in the order they are decided:

    - ``unanswered``: *me* has never commented.
    - ``all-linked-closed``: every component issue it links is closed, so it may be time to
      say it is fixed. Not if that has been said: a report with a waiting entry is past this if
      it waits for a ``detail``, or if *me* has commented, or read the comments, since every
      closure. Otherwise `next` would hand the report out again after every answer.
    - ``follow-up``: somebody else has written since *me* last did (or since *seen_through*).
    - ``waiting``: answered, and at least one linked issue is still open, or a waiting entry says
      what it waits for.
    - ``answered-no-link``: answered, but nothing links a component issue.

    A comment carrying one of *agent_markers* was written by a triage agent. It is reported as
    ``agent_triaged`` and never counts as an answer, whoever's account posted it.
    """
    comments = sorted(issue.get("comments") or [], key=lambda c: c.get("createdAt") or "")
    text = "\n".join([issue.get("body") or "", *[c.get("body") or "" for c in comments]])
    refs = component_refs(text, components) or list(entry_refs)
    mine = [c for c in comments if _login(c) == me.lower() and not _by_agent(c, agent_markers)]
    last_mine = mine[-1]["createdAt"] if mine else None
    since = max(last_mine, seen_through) if last_mine and seen_through else last_mine
    others_since = [c for c in comments if since and c["createdAt"] > since and _login(c) != me.lower()]

    all_closed = bool(refs) and all(linked.get(ref, {}).get("state") == "closed" for ref in refs)
    closures = [linked.get(ref, {}).get("closed_at") for ref in refs]
    closures_seen = bool(since and seen_through) and all(closed_at and closed_at <= since for closed_at in closures)

    acknowledgements = []
    if waiting_for == "fix" and not (all_closed and closures_seen):
        acknowledgements = [c for c in others_since if is_acknowledgement(c.get("body"))]
        others_since = [c for c in others_since if not is_acknowledgement(c.get("body"))]

    if not mine:
        state = "unanswered"
    elif all_closed and waiting_for != "detail" and not closures_seen:
        state = "all-linked-closed"
    elif others_since:
        state = "follow-up"
    elif refs or waiting_for:
        state = "waiting"
    else:
        state = "answered-no-link"
    return {
        "state": state,
        "refs": refs,
        "agent_triaged": any(_by_agent(c, agent_markers) for c in comments),
        "others_since_me": len(others_since),
        "acknowledgements": len(acknowledgements),
        "last_answered": last_mine,
    }


def issue_refs(entry: dict, components: dict[str, str]) -> list[str]:
    """The issues *entry* records under ``babel_issues``, as component_refs() writes them. One in a
    repository that is not a component is kept: it was recorded because the report waits for it."""
    refs = []
    for linked in entry.get("babel_issues") or []:
        repository, number = linked["issue"].split("#")
        refs.append(f"{components.get(repository.lower(), repository)}#{int(number)}")
    return refs


def answered_context(entry: dict, components: dict[str, str]) -> dict:
    """What classify() takes from a report's entry, wherever that is ({} for none). A claim on an
    answered report keeps its answer under ``answered``, so a survey made meanwhile finds the state
    the report will be in if the claim is given back."""
    answer = entry if entry.get("state") == "waiting" else entry.get("answered", {})
    return {
        "seen_through": answer.get("seen_through"),
        "waiting_for": answer.get("waiting_for"),
        "entry_refs": issue_refs(entry, components),
    }


def report_curies(text: str | None, limit: int = 200) -> list[str]:
    """The CURIEs a report mentions, written as CURIEs or as OBO PURLs: sorted, at most *limit*.

    Used only to notice that two reports are about the same thing, so it errs towards leaving
    out anything that might not be an identifier.
    """
    found = set()
    for match in _CURIE_RE.finditer(text or ""):
        prefix, local = match.group(1), match.group(2).rstrip(".-")
        if sum(c.isupper() for c in prefix) >= 2 and any(c.isdigit() for c in local):
            found.add(f"{prefix}:{local}")
    for match in _OBO_PURL_RE.finditer(text or ""):
        found.add(f"{match.group(1).upper()}:{match.group(2)}")
    return sorted(found)[:limit]


def group_reports(rows: list[dict]) -> None:
    """Give each row a ``group`` and the ``group_shares`` that put it there.

    Two reports are in one group when they mention the same CURIE or link the same component
    issue, directly or through a third report. Such reports usually have one cause, and two
    sessions working them at the same moment would each file an issue for it, so `next` hands
    out a group whole. ``group`` is the smallest report number in the group, or None for a
    report on its own.
    """
    holders: dict[str, list[int]] = {}
    for row in rows:
        for key in [*row.get("curies", []), *row.get("refs", [])]:
            holders.setdefault(key, []).append(row["number"])
    parent = {row["number"]: row["number"] for row in rows}

    def find(number):
        while parent[number] != number:
            parent[number] = parent[parent[number]]
            number = parent[number]
        return number

    for numbers in holders.values():
        for number in numbers[1:]:
            a, b = find(numbers[0]), find(number)
            parent[max(a, b)] = min(a, b)
    sizes: dict[int, int] = {}
    for row in rows:
        sizes[find(row["number"])] = sizes.get(find(row["number"]), 0) + 1
    for row in rows:
        root = find(row["number"])
        row["group"] = root if sizes[root] > 1 else None
        keys = [*row.get("curies", []), *row.get("refs", [])]
        row["group_shares"] = sorted(key for key in keys if len(holders[key]) > 1)


def group_mates(rows: list[dict], row: dict, triage_dir) -> list[tuple[dict, str | None]]:
    """The other reports in *row*'s group, each with whoever has claimed it (None if nobody)."""
    if row.get("group") is None:
        return []
    mates = []
    for other in sorted(rows, key=lambda r: r["number"]):
        if other.get("group") == row["group"] and other["number"] != row["number"]:
            path = Path(triage_dir) / "queue" / f"{other['number']}.yaml"
            holder = None
            if path.exists():
                existing = load_yaml(path.read_text(encoding="utf8"), f"queue/{path.name}") or {}
                holder = str(existing.get("owner") or "another session")
            mates.append((other, holder))
    return mates


# ---- an issue about to be filed -------------------------------------------------------------


def draft_curies(text: str) -> list[str]:
    """The CURIEs the BabelTests in a draft are about: what a duplicate would also be about.

    The Needed placeholder names none, so a draft with one is about every CURIE in its text.
    """
    from babel_validation import parse_babel_tests

    found, placeholder = set(), False
    for assertion in parse_babel_tests(text, source_id="draft"):
        placeholder = placeholder or assertion.assertion.lower() == "needed"
        for param_set in assertion.param_sets:
            # Stripped, as the assertion handlers do before they run the test.
            params = [param.strip() for param in param_set]
            found.update(p for p in params if _TEST_CURIE_RE.fullmatch(p) and not p.lower().startswith("biolink:"))
    if placeholder or not found:
        found.update(report_curies(text))
    return sorted(found)


# How much of a report a draft may repeat (quoted_from()): a whole sentence of QUOTED_SENTENCE words,
# or this many words in a row of a longer one. Shorter, and the stock phrases of the subject
# ("is not in the same clique as") would be refused.
QUOTED_SENTENCE = 6
QUOTED_RUN = 8


def _words(text: str) -> list[str]:
    """*text* as words to compare: case, spacing, emphasis and quotation marks do not count, and
    links and CURIEs are left out, because a report and an issue about it share those rightly.

    Split at spaces only, so that a chemical name full of hyphens and brackets is one word.
    """
    text = re.sub(r"https?://\S+", " ", unicodedata.normalize("NFKC", text))
    words = []
    for word in text.replace("\u2019", "'").casefold().split():
        # From the first letter or digit to the last.
        inside = [i for i, character in enumerate(word) if character.isalnum()]
        word = word[inside[0] : inside[-1] + 1] if inside else ""
        if word and not _TEST_CURIE_RE.fullmatch(word):
            words.append(word)
    return words


def quoted_from(report: dict, text: str, me: str) -> str | None:
    """The first words of *report* (its title, body and comments) that *text* repeats, or None.

    *me*'s comments are left out: the maintainer's reply restates the issue it links, so the next
    issue about the same report would be refused for the maintainer's own words.

    Compared by sentence and by runs of words, not by line: GitHub keeps a paragraph on one line,
    so a line comparison misses one sentence taken from it. It cannot catch a close paraphrase.
    """
    draft = _words(text)

    def runs(words, length):
        return {tuple(words[i : i + length]) for i in range(len(words) - length + 1)}

    of_length = {length: runs(draft, length) for length in range(QUOTED_SENTENCE, QUOTED_RUN + 1)}
    comments = [c.get("body") for c in report.get("comments") or [] if _login(c) != me.lower()]
    for part in (report.get("title"), report.get("body"), *comments):
        words = _words(part or "")
        for i in range(len(words) - QUOTED_RUN + 1):
            if tuple(words[i : i + QUOTED_RUN]) in of_length[QUOTED_RUN]:
                return " ".join(words[i : i + QUOTED_RUN])
        for sentence in re.split(r"(?<=[.!?])\s|\n", part or ""):
            words = _words(sentence)
            if tuple(words) in of_length.get(len(words), ()):
                return " ".join(words)
    return None


def name_parts_in(name: str, text: str) -> list[str]:
    """The parts of a person's *name* (a first name, a surname, half of a hyphenated one) that
    *text* uses on their own, as it would write them.

    Only with a capital, so that a reporter called Will does not forbid the word "will", and only
    parts of three letters or more: "Li" and "Al" are also elements. A capitalised word that is
    somebody's name by coincidence is refused too, because a name once filed in public stays there.
    """
    found = []
    for part in re.findall(r"[^\W\d_]{3,}", name):
        for written in dict.fromkeys((part[0].upper() + part[1:], part.capitalize())):
            if written not in found and re.search(rf"(?<!\w){re.escape(written)}(?!\w)", text):
                found.append(written)
    return found


def issue_problems(title: str, body: str, *, report: dict, upstream: str, me: str, forbidden: list[str]) -> list[str]:
    """Why a draft may not be filed as it stands: an empty list means it may.

    The component repositories are public and the tracker is not, so most of this is about what
    must not cross over: who reported it, their words, and links only they could have. The rest
    is what every filed issue must carry.
    """
    problems = []
    text = f"{title}\n{body}"
    report_url = f"https://github.com/{upstream}/issues/{report['number']}"
    if not re.search(re.escape(report_url) + r"(?!\d)", body):
        problems.append(f"It has no link to the report ({report_url}).")
    if EXPLORER not in body:
        problems.append("It has no Babel Explorer link.")
    if not body_has_tests(body):
        problems.append("It has no BabelTests. Use the Needed placeholder if the expected value is undecided.")
    if _NOTICE_MARK in body:
        problems.append("It already carries a notice: leave it out, file-issue adds it.")
    comments = report.get("comments") or []
    logins = {_login(report), *(_login(c) for c in comments)} - {"", me.lower()}
    for login in sorted(logins):
        if re.search(rf"(?<![\w-]){re.escape(login)}(?![\w-])", text, re.IGNORECASE):
            problems.append(f"It names {login!r}, who wrote on the report. Nobody from the report is named in public.")
    # GitHub gives the display name of a report's author, but only the login of a commenter.
    author = report.get("author") or {}
    name = (author.get("name") or "").split()
    if name and _login(report) != me.lower():
        pattern = r"(?<![\w-])" + r"\s+".join(re.escape(part) for part in name) + r"(?![\w-])"
        if re.search(pattern, text, re.IGNORECASE):
            problems.append(f"It names {' '.join(name)!r}, who reported it. Nobody from the report is named in public.")
        elif parts := name_parts_in(" ".join(name), text):
            problems.append(
                f"It has {', '.join(map(repr, parts))}, part of the reporter's name. Nobody from the report is named "
                "in public. If it means something else here, ask the maintainer how to write it."
            )
    for pattern in forbidden:
        if re.search(pattern, text):
            problems.append(f"It matches {pattern}, which config.yaml forbids in a public issue.")
    quoted = quoted_from(report, text, me)
    if quoted:
        problems.append(f"It quotes the report: {sanitize(quoted, 80)!r}. Restate it from what the services return.")
    return problems


def overlapping_entries(curies: list[str], entries: list[dict], number: int, folder: str = "queue") -> list[str]:
    """Other queue entries that involve any of *curies*: each may be the same problem."""
    overlaps = []
    for entry in entries:
        shared = sorted(set(curies) & set(entry.get("curies") or []))
        if shared and entry.get("feedback") != number:
            issues = ", ".join(i["issue"] for i in entry.get("babel_issues") or []) or "no issue yet"
            overlaps.append(f"{folder}/{entry['feedback']}.yaml also involves {', '.join(shared)} ({issues})")
    return overlaps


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


def _check_actions(entry: dict, where: str) -> dict:
    """The entry's log of what was done for the report besides the reply, and what is left.

    Each action needs a date and at least one link, because the log is for following up: for
    picking the report up later, and for the retrospective counting what triage led to (#226).
    The queue's Git history dates each change as well; ``date`` is the day the action was taken,
    which may be earlier than the commit that recorded it.
    """
    actions = entry.get("actions", [])
    if not isinstance(actions, list):
        raise ValueError(f"{where}: actions must be a list")
    for number, action in enumerate(actions, 1):
        what = f"{where}: action {number}"
        if not isinstance(action, dict) or set(action) != _ACTION_KEYS:
            raise ValueError(f"{what} needs 'date', 'did' and 'links', and nothing else")
        date = action["date"]
        # YAML reads an unquoted date as a date; a time of day says nothing the history doesn't.
        if isinstance(date, datetime.date) and not isinstance(date, datetime.datetime):
            date = action["date"] = date.isoformat()
        if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise ValueError(f"{what}: date must be a day like 2026-01-05, not {date!r}")
        _text(action, "did", what)
        links = action["links"]
        if not isinstance(links, list) or not links or not all(str(link).startswith("https://") for link in links):
            raise ValueError(f"{what}: links must be a list of https URLs, at least one, not {links!r}")
    if "next" in entry:
        _text(entry, "next", where)
    return entry


def load_entry(path: Path, upstream: str | None = None) -> dict:
    """Read and check queue/<N>.yaml. Anything it cannot vouch for is an error, never skipped.

    An entry decides what gets said to a reporter, so it is held to the standard of
    tests/expectations.yaml: no unknown keys, no placeholder text, and a drafted entry must have
    its reply file unless its verdict is one that asks the maintainer instead.

    *upstream* (the config's tracker) pins the report's ``url`` exactly; without it the url need
    only be a GitHub issue link with the report's number.

    An entry in WAITING has state ``waiting`` and says what it waits for and when its answer was
    posted. It needs no reply file (the reply is on the report) and, if it was made by `wait`
    for a report answered before the queue existed, no verdict either.

    A claimed entry is still being written, so only what every command reads from it is checked:
    its follow-ups, its identifiers and its issues. In RELEASED, where it is for somebody else,
    whatever else it has must be right too, though it need not be complete.
    """
    path = Path(path)
    return check_entry(load_yaml(path.read_text(encoding="utf8"), f"{path.parent.name}/{path.name}"), path, upstream)


def check_entry(entry, path: Path, upstream: str | None = None) -> dict:
    """What load_entry() checks, for the contents of *path*, which need not be written yet."""
    folder = path.parent.name
    where = f"queue/{path.name}" if folder == "queue" else f"queue/{folder}/{path.name}"
    if not isinstance(entry, dict):
        raise ValueError(f"{where} must be a mapping")
    unknown = sorted(set(entry) - _ENTRY_KEYS)
    if unknown:
        raise ValueError(f"{where} has unknown key(s) {unknown!r}")
    if str(entry.get("feedback")) != path.stem:
        raise ValueError(f"{where} names issue {entry.get('feedback')!r}; the file name and 'feedback' must agree")
    # A link to the report, for the maintainer who would rather answer it directly than review the
    # draft. Checked, because a link to the wrong report would be followed and answered.
    if upstream:
        if entry.get("url") != issue_url(f"{upstream}#{path.stem}"):
            raise ValueError(f"{where} needs 'url: {issue_url(f'{upstream}#{path.stem}')}'")
    elif not re.fullmatch(rf"https://github\.com/{_REPO_RE.pattern}/issues/{path.stem}", str(entry.get("url"))):
        raise ValueError(f"{where} needs 'url:', the report's link on GitHub")
    _check_actions(entry, where)
    if folder == Path(WAITING).name:
        if entry.get("state") != "waiting":
            raise ValueError(f"{where}: state must be 'waiting', not {entry.get('state')!r}")
        return _check_waiting(entry, where)
    if entry.get("state") not in ("claimed", "drafted"):
        raise ValueError(f"{where}: state must be 'claimed' or 'drafted', not {entry.get('state')!r}")
    for key in ("title", "owner"):
        _text(entry, key, where)
    entry["claimed_at"] = _timestamp(entry.get("claimed_at"), f"{where}: claimed_at")
    if entry.get("waiting_for") is not None and entry["waiting_for"] not in WAITING_FOR:
        raise ValueError(f"{where}: waiting_for must be one of {list(WAITING_FOR)!r}, not {entry['waiting_for']!r}")
    if set(entry) & (_WAITING_KEYS - {"waiting_for"}):
        raise ValueError(f"{where}: only an entry in {WAITING}/ has {sorted(_WAITING_KEYS - {'waiting_for'})!r}")
    if "answered" in entry:
        answered = entry["answered"]
        if not isinstance(answered, dict) or set(answered) != _WAITING_KEYS:
            raise ValueError(f"{where}: answered must have {sorted(_WAITING_KEYS)!r}, as `claim` wrote it")
        _check_answer(answered, f"{where}: answered", entry["url"])
    if entry["state"] == "drafted":
        return _check_draft(entry, where, path)
    _check_issues(entry, where)
    return _check_work(entry, where, complete=False) if folder == Path(RELEASED).name else entry


def _check_answer(answer: dict, where: str, report_url: str) -> None:
    """What the answer waits for, a link to it, and the times it and the comments read go up to."""
    if answer.get("waiting_for") not in WAITING_FOR:
        raise ValueError(
            f"{where}: waiting_for must be one of {list(WAITING_FOR)!r}, not {answer.get('waiting_for')!r}"
        )
    # For whoever picks the report up again. Checked, like 'url', because a link to another
    # report's comment would be read as this one's answer.
    if not re.fullmatch(rf"{re.escape(report_url)}#issuecomment-\d+", str(answer.get("posted"))):
        raise ValueError(f"{where}: posted must link the answer on the report, like {report_url}#issuecomment-123")
    for key in ("posted_at", "seen_through"):
        answer[key] = _timestamp(answer.get(key), f"{where}: {key}")


def _check_waiting(entry: dict, where: str) -> dict:
    _text(entry, "title", where)
    _check_answer(entry, where, entry["url"])
    if "claimed_at" in entry:
        entry["claimed_at"] = _timestamp(entry["claimed_at"], f"{where}: claimed_at")
    if "verdict" in entry:
        entry["seen"] = _timestamp(entry.get("seen"), f"{where}: seen")
    # Work released half-finished and then answered waits as it is: it need not be complete. An
    # entry `wait` made has no verdict, but what else it has must be right, as every command reads it.
    return _check_work(entry, where, complete=False)


def _check_draft(entry: dict, where: str, path: Path) -> dict:
    entry["seen"] = _timestamp(entry.get("seen"), f"{where}: seen")
    _check_work(entry, where)
    reply = path.with_name(f"{path.stem}.reply.md")
    if entry["verdict"] not in VERDICTS_WITHOUT_REPLY and not (reply.is_file() and reply.read_text().strip()):
        raise ValueError(f"{where} is drafted but {reply.name} beside it has no reply in it")
    return entry


def _check_work(entry: dict, where: str, complete: bool = True) -> dict:
    """The verdict, summary, evidence and issues of a drafted (or since answered) entry. Without
    *complete*, a verdict, summary or 'seen' may be missing, but not wrong."""
    if (complete or "verdict" in entry) and entry.get("verdict") not in VERDICTS:
        raise ValueError(f"{where}: verdict must be one of {sorted(VERDICTS)!r}, not {entry.get('verdict')!r}")
    if complete or "summary" in entry:
        _text(entry, "summary", where)
    if "seen" in entry:
        entry["seen"] = _timestamp(entry["seen"], f"{where}: seen")
    _check_strings(entry, "check", where)
    for evidence in entry.get("evidence", []):
        if not isinstance(evidence, dict) or set(evidence) - {"explorer", "observed"}:
            raise ValueError(f"{where}: each evidence item has 'explorer' and 'observed' only")
        if not str(evidence.get("explorer", EXPLORER)).startswith("https://"):
            raise ValueError(f"{where}: evidence link {evidence.get('explorer')!r} is not an https URL")
    return _check_issues(entry, where)


def _check_strings(entry: dict, key: str, where: str) -> None:
    value = entry.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{where}: {key} must be a list of strings")


def _check_issues(entry: dict, where: str) -> dict:
    """The identifiers and component issues an entry records, which the index and
    overlapping_entries() read from every entry, whatever its state."""
    _check_strings(entry, "curies", where)
    if not isinstance(entry.get("babel_issues", []), list):
        raise ValueError(f"{where}: babel_issues must be a list")
    for linked in entry.get("babel_issues", []):
        if not isinstance(linked, dict) or set(linked) - {"issue", "url", "filed_by", "note"}:
            raise ValueError(f"{where}: each babel_issues item has 'issue', 'url', 'filed_by' and 'note' only")
        if not _ISSUE_ID_RE.fullmatch(str(linked.get("issue"))):
            raise ValueError(f"{where}: {linked.get('issue')!r} is not an issue written as owner/repo#N")
        # The maintainer reads entries in an editor or on GitHub, where a bare owner/repo#N is not
        # a link. Checked against the issue, because a url that leads elsewhere is worse than none.
        if linked.get("url") != issue_url(linked["issue"]):
            raise ValueError(f"{where}: {linked['issue']} needs 'url: {issue_url(linked['issue'])}'")
        if linked.get("filed_by") not in ("agent", "existing"):
            raise ValueError(f"{where}: filed_by must be 'agent' or 'existing' for {linked['issue']}")
    return entry


def entry_status(entry: dict, issue: dict | None, me: str, agent_markers: list[str]) -> str:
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
    if posted_answer(entry, issue, me, agent_markers):
        return "posted"
    return "stale" if issue["updatedAt"] > entry["seen"] else "drafted"


def posted_answer(entry: dict, issue: dict, me: str, agent_markers: list[str]) -> dict | None:
    """*me*'s last comment on the report since *entry* was drafted: the answer it proposed, as
    posted (perhaps edited). None if there is none, or only a triage agent's from *me*'s account."""
    mine = [
        c
        for c in issue.get("comments") or []
        if _login(c) == me.lower()
        and not _by_agent(c, agent_markers)
        and c["createdAt"] > entry.get("seen", entry.get("claimed_at", ""))
    ]
    return max(mine, key=lambda c: c["createdAt"]) if mine else None


# Where an entry goes once its answer is posted, so that its work (the verdict, the evidence, the
# issues filed) is still there when the report comes back: when what it waits for arrives, the
# next claim starts from it, as from a released entry. A subdirectory for the same reasons as
# RELEASED.
WAITING = "queue/waiting"


def default_waiting_for(entry: dict, refs: list[str]) -> str:
    """'fix' if the entry or the report links a component issue, else 'detail'.

    Always 'detail' for a ``fixed`` verdict: its reply asks the reporter to confirm, and their
    "thanks, works now" must bring the report back to be closed, not pass for an acknowledgement.
    """
    if entry.get("verdict") == "fixed":
        return "detail"
    return "fix" if entry.get("babel_issues") or refs else "detail"


def posted_url(entry: dict, answer: dict) -> str:
    """The link to *answer*, a comment on *entry*'s report, under the tracker's name in
    config.yaml. GitHub gives its own spelling of the name, or a renamed tracker's new one, and
    load_entry() accepts only the configured one, which GitHub redirects."""
    comment = re.search(r"#issuecomment-\d+$", str(answer["url"]))
    if not comment:
        raise ValueError(f"#{entry['feedback']}: {answer['url']!r} is not a link to a comment")
    return entry["url"] + comment.group()


def to_waiting(triage_dir: Path, path: Path, entry: dict, answer: dict, *, seen_through: str, refs: list[str]) -> Path:
    """Move the entry at *path* to WAITING, recording *answer* (the comment that answered the
    report). Returns the new path.

    The new entry is checked before anything is written or deleted: every command reads
    queue/waiting/, so one it rejects would stop them all until somebody edited the file.

    It waits for what the entry says or, if *answer* is the one it was already waiting on (a claim
    given back), for what it did before. A new answer waits for default_waiting_for(): the last
    round's ``fix`` would make a "works now" after this round's "it is fixed" pass for thanks.

    The drafted reply moves with it, unchanged. Set beside the answer as posted, it shows what the
    maintainer changed, which is what a retrospective learns from (#226).
    """
    waiting = {key: value for key, value in entry.items() if key not in _WAITING_KEYS | {"answered"}}
    posted, before = posted_url(entry, answer), entry.get("answered", {})
    as_before = before.get("waiting_for") if before.get("posted") == posted else None
    waiting.update(
        {
            "state": "waiting",
            "waiting_for": entry.get("waiting_for") or as_before or default_waiting_for(entry, refs),
            "posted": posted,
            "posted_at": answer["createdAt"],
            "seen_through": seen_through,
        }
    )
    if "verdict" in waiting:
        # A claim restored from here has none until its new draft sets it.
        waiting.setdefault("seen", seen_through)
    folder = Path(triage_dir) / WAITING
    destination = folder / f"{entry['feedback']}.yaml"
    check_entry(copy.deepcopy(waiting), destination)
    folder.mkdir(parents=True, exist_ok=True)
    destination.write_text(yaml.safe_dump(waiting, sort_keys=False, allow_unicode=True, width=110), encoding="utf8")
    reply = Path(path).with_name(f"{entry['feedback']}.reply.md")
    if reply.is_file() and reply.parent.resolve() != folder.resolve():
        reply.replace(folder / reply.name)
    for other in Path(path).parent.glob(f"{entry['feedback']}.*"):
        if other.parent.resolve() != folder.resolve():
            other.unlink()
    return destination


def read_queue(triage_dir: Path, folder: str = "queue") -> list[dict]:
    config = Path(triage_dir) / "config.yaml"
    upstream = parse_config(config.read_text(encoding="utf8"))["upstream"] if config.is_file() else None
    paths = sorted((Path(triage_dir) / folder).glob("*.yaml"), key=lambda p: int(p.stem) if p.stem.isdigit() else 0)
    return [load_entry(path, upstream) for path in paths]


# Where `release --keep` puts an entry's work: unclaimed again, so `next` hands the report out,
# and restored by whichever claim takes it next. A subdirectory, so the claim on queue/<N>.yaml
# stays an exclusive create, and it is no longer counted against the review cap.
RELEASED = "queue/released"


def read_released(triage_dir: Path) -> list[dict]:
    return read_queue(triage_dir, RELEASED)


def read_waiting(triage_dir: Path) -> list[dict]:
    return read_queue(triage_dir, WAITING)


def check_queue(triage_dir: Path) -> None:
    """Raise ValueError if any entry, in any folder, cannot be read.

    A command that changes the queue calls this before its first change. rebuild_index() reads every
    entry too, but only afterwards, when a failure would leave the change made, unreported and not
    pushed: a claim no other computer can see, and one more of them each time `next` is tried again.
    """
    for folder in ("queue", RELEASED, WAITING):
        read_queue(triage_dir, folder)


def waiting_replies(triage_dir: Path) -> set[int]:
    """The waiting entries that kept their drafted reply."""
    return {int(p.name.split(".")[0]) for p in (Path(triage_dir) / WAITING).glob("*.reply.md") if p.name[0].isdigit()}


def release_problem(triage_dir: Path, number: int, keep: bool) -> str | None:
    """Why *number* cannot be released, or None. Without *keep*, an entry with work in it is
    refused, because deleting it would lose that work: anything but what `claim` wrote is work.
    A claim on an answered report is not deleted but put back, so only a new draft is refused."""
    queue = Path(triage_dir) / "queue"
    path = queue / f"{int(number)}.yaml"
    if not path.is_file():
        return f"#{number} is not in the queue"
    try:
        entry = load_entry(path)
        if keep or "answered" in entry:
            _check_work(entry, f"queue/{path.name}", complete=entry["state"] == "drafted")
    except ValueError as e:
        return f"{e}. Correct it, or take it out, before releasing the entry"
    has_work = entry["state"] != "claimed" or (queue / f"{number}.reply.md").is_file()
    if "answered" not in entry:
        has_work = has_work or bool(set(entry) - _CLAIM_KEYS)
    if has_work and not keep:
        return f"#{number} has drafted work or filed issues: 'release --keep' sets them aside for the next claim"
    return None


def release(triage_dir: Path, number: int, keep: bool) -> str:
    """Give a claim back, and say where its entry went. With *keep*, set the entry and its reply
    aside in RELEASED. Otherwise delete it, or, if the report was answered before, put it back in
    WAITING as it stood: which comments have been read is recorded only there."""
    problem = release_problem(triage_dir, number, keep)
    if problem:
        raise ValueError(problem)
    queue = Path(triage_dir) / "queue"
    path = queue / f"{int(number)}.yaml"
    reply = queue / f"{int(number)}.reply.md"
    if keep:
        released = Path(triage_dir) / RELEASED
        released.mkdir(parents=True, exist_ok=True)
        if reply.is_file():
            reply.replace(released / reply.name)
        path.replace(released / path.name)
        return f"work kept in {RELEASED}/"
    entry = load_entry(path)
    if "answered" in entry:
        answered = entry["answered"]
        answer = {"url": answered["posted"], "createdAt": answered["posted_at"]}
        to_waiting(triage_dir, path, entry, answer, seen_through=answered["seen_through"], refs=[])
        return f"answered before, so put back in {WAITING}/"
    path.unlink()
    return "claim dropped"


def claim(triage_dir, number: int, title: str, owner: str, now: str, upstream: str) -> str | None:
    """Claim report *number* for *owner*. Returns None on success, or whoever already has it.

    The claim is the exclusive creation of queue/<N>.yaml, which the filesystem makes atomic:
    of any number of sessions asking at once, exactly one creates the file.
    """
    queue = Path(triage_dir) / "queue"
    queue.mkdir(parents=True, exist_ok=True)
    path = queue / f"{int(number)}.yaml"
    entry = {
        "feedback": int(number),
        "url": issue_url(f"{upstream}#{int(number)}"),
        "title": title,
        "state": "claimed",
        "owner": owner,
        "claimed_at": now,
    }
    try:
        with open(path, "x", encoding="utf8") as f:
            yaml.safe_dump(entry, f, sort_keys=False, allow_unicode=True)
    except FileExistsError:
        existing = load_yaml(path.read_text(encoding="utf8"), f"queue/{path.name}") or {}
        return str(existing.get("owner") or "another session")
    # Only the session that won the create above gets here, so restoring earlier work is safe:
    # work released on purpose, or the entry of a report answered before and now back.
    earlier = next(
        (p for p in (Path(triage_dir) / folder / path.name for folder in (RELEASED, WAITING)) if p.is_file()), None
    )
    if earlier:
        kept = load_yaml(earlier.read_text(encoding="utf8"), f"{earlier.parent.name}/{earlier.name}") or {}
        # Its last answer, and what that waited for, are set aside under 'answered', for release()
        # and survey(). 'seen' goes: left in, the answer already posted would count as the new
        # draft's (posted_answer()), and the entry would leave the queue at once.
        if earlier.parent.name == Path(WAITING).name:
            answered = {key: kept[key] for key in ("waiting_for", "posted", "posted_at", "seen_through") if key in kept}
            kept = {key: value for key, value in kept.items() if key not in _WAITING_KEYS | {"seen"}}
            kept["answered"] = answered
        kept.update({key: entry[key] for key in ("url", "title", "state", "owner", "claimed_at")})
        path.write_text(yaml.safe_dump(kept, sort_keys=False, allow_unicode=True, width=110), encoding="utf8")
        reply = earlier.with_name(f"{int(number)}.reply.md")
        if reply.is_file() and earlier.parent.name == Path(WAITING).name:
            # A waiting entry's reply was the last round's, and it has been posted: restored, it
            # would pass as this round's draft unchanged. It stays in the triage repository's history.
            reply.unlink()
        elif reply.is_file():
            reply.replace(queue / reply.name)
        earlier.unlink()
    return None


def needs_nothing(row: dict, triage_dir) -> bool:
    """Whether a report is answered and waiting, and nobody released work on it for another session.
    `next` leaves it alone, because a claim would take its entry out of WAITING and drop its reply."""
    return row["state"] == "waiting" and not (Path(triage_dir) / RELEASED / f"{row['number']}.yaml").exists()


def next_unclaimed(rows: list[dict], triage_dir, state: str | None = None) -> dict | None:
    """The first surveyed report with no queue file: released ones first, because somebody handed
    them over on purpose and their earlier work is waiting, then by state as in STATES, then
    newest first. One that needs nothing (needs_nothing()) only if *state* asks for it."""
    queue = Path(triage_dir) / "queue"
    released = Path(triage_dir) / RELEASED
    candidates = [
        row
        for row in rows
        if (row["state"] == state if state else not needs_nothing(row, triage_dir))
        and not (queue / f"{row['number']}.yaml").exists()
    ]
    candidates.sort(
        key=lambda row: (
            not (released / f"{row['number']}.yaml").exists(),
            STATES.index(row["state"]),
            -row["number"],
        )
    )
    return candidates[0] if candidates else None


# ---- rendering ------------------------------------------------------------------------------


def _cell(text, max_chars: int = 200) -> str:
    """Untrusted text for a Markdown table cell: escaped, on one line, and unable to end the cell."""
    return sanitize(text, max_chars).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("`", "'")


def issue_url(issue_id: str) -> str:
    """https://github.com/owner/repo/issues/N for 'owner/repo#N'. GitHub redirects it to /pull/N
    for a pull request, so one form serves both."""
    repository, number = issue_id.split("#")
    return f"https://github.com/{repository}/issues/{number}"


def _issue_link(issue_id: str) -> str:
    return f"[{issue_id}]({issue_url(issue_id)})"


def render_index(
    entries: list[tuple[dict, str]],
    *,
    upstream: str,
    waiting: list[tuple[dict, str]] = (),
    waiting_replies: set[int] | None = None,
) -> str:
    """README.md for the triage repository: one row per queue entry, with its status, then the
    answered reports in WAITING, each with the state the last survey found it in."""
    lines = [
        "# Triage queue",
        "",
        "Generated by `feedback_triage`; edit the files under `queue/`, not this one.",
        f"An entry moves to `{WAITING}/` when its reply has been posted on the report.",
        "",
        "| Report | Status | Verdict | What is going on | Issues | Evidence | Reply |",
        "|---|---|---|---|---|---|---|",
    ]
    for entry, status in entries:
        number = entry["feedback"]
        report = f"[#{number}](https://github.com/{upstream}/issues/{number}) {_cell(entry['title'], 80)}"
        issues = "<br>".join(
            _issue_link(i["issue"]) + (" (filed by an agent)" if i["filed_by"] == "agent" else "")
            for i in entry.get("babel_issues", [])
        )
        if status == "released":
            lines.append(
                f"| {report} | released; earlier work by {_cell(entry['owner'])} | {entry.get('verdict', '')} "
                f"| {_cell(entry.get('summary', ''), 400)} | {issues} | | ([entry]({RELEASED}/{number}.yaml)) |"
            )
            continue
        if entry["state"] == "claimed":
            lines.append(f"| {report} | claimed by {_cell(entry['owner'])} since {entry['claimed_at']} | | | | | |")
            continue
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
    if waiting:
        lines += [
            "",
            "## Answered, and waiting",
            "",
            "Nothing to do here until a report's state changes: `next` hands it out again then, with this work.",
            "",
            "| Report | Waiting for | State | Answered | Issues |",
            "|---|---|---|---|---|",
        ]
        for entry, state in sorted(waiting, key=lambda pair: -pair[0]["feedback"]):
            number = entry["feedback"]
            report = f"[#{number}](https://github.com/{upstream}/issues/{number}) {_cell(entry['title'], 80)}"
            issues = "<br>".join(_issue_link(i["issue"]) for i in entry.get("babel_issues", []))
            state = state if state == "waiting" else f"**{state}**"
            files = [f"[entry]({WAITING}/{number}.yaml)"]
            if waiting_replies and number in waiting_replies:
                files.append(f"[draft]({WAITING}/{number}.reply.md)")
            lines.append(
                f"| {report} | {entry['waiting_for']} | {state} | [{entry['posted_at'][:10]}]({entry['posted']}) "
                f"({', '.join(files)}) | {issues} |"
            )
    return "\n".join(lines) + "\n"


def render_survey(rows: list[dict], *, upstream: str, when: str) -> str:
    """survey.md: every report in scope, grouped by state."""
    lines = [f"# Survey of {upstream}", "", f"{len(rows)} open reports in scope, read {when}.", ""]
    groups: dict[int, list[dict]] = {}
    for row in rows:
        if row.get("group") is not None:
            groups.setdefault(row["group"], []).append(row)
    if groups:
        lines += [
            "## Groups",
            "",
            "Reports that share an identifier or a linked issue. Work a group in one session.",
            "",
        ]
        for members in sorted(groups.values(), key=lambda members: -len(members)):
            shares = sorted({key for row in members for key in row.get("group_shares", [])})
            numbers = ", ".join(
                f"[#{row['number']}]({row['url']})" for row in sorted(members, key=lambda r: r["number"])
            )
            lines.append(f"- {numbers}: {_cell(', '.join(shares[:8]), 300)}{' and more' if len(shares) > 8 else ''}")
        lines.append("")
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
                f"{row['acknowledgements']} acknowledgement(s) since, not counted"
                if row.get("acknowledgements")
                else "",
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


def find_triage_dir(argument: str | None) -> Path:
    """Where the triage repository is cloned: ``--dir``, then ``BABEL_TRIAGE_DIR``, then
    data/babel-triage/ in the main checkout of the repository this file is in, found through the
    Git directory its worktrees share.

    It starts from this file and not from the working directory, so that a session in another
    repository (Babel, say) or in any worktree reaches the same clone. The lock is a file in the
    clone, so two clones on one computer would let two sessions claim the same report."""
    if argument:
        return Path(argument)
    if os.environ.get("BABEL_TRIAGE_DIR"):
        return Path(os.environ["BABEL_TRIAGE_DIR"])
    common = _run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=Path(__file__).parent).strip()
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


# What the tool writes from the entries and from GitHub. Every command that changes the queue
# rewrites README.md, so two clones nearly always both change it, even for different reports.
GENERATED = ("README.md", "survey.json", "survey.md")


# What refresh_row() recomputes in a row of survey.json. ``read`` is when; a row without one was
# read when the survey was.
_REFRESHED_KEYS = ("state", "refs", "others_since_me", "acknowledgements", "last_answered", "linked", "queue", "read")


def merge_surveys(ours: dict, theirs: dict) -> dict:
    """The survey.json to keep of two clones': the one that read the tracker later, whole, with any
    row that `wait` has recomputed since then in the other. *theirs* if both read it at once.

    Taking one clone's copy whatever its age would bring back old states, and `next` would hand out
    a report answered since, dropping its saved reply."""
    later, earlier = (ours, theirs) if ours["read"] > theirs["read"] else (theirs, ours)
    refreshed = {row["number"]: row for row in earlier["reports"] if row.get("read", "") > later["read"]}
    rows = []
    for row in later["reports"]:
        other = refreshed.get(row["number"])
        if other and other["read"] > row.get("read", ""):
            row = row | {key: other[key] for key in _REFRESHED_KEYS if key in other}
        rows.append(row)
    return {**later, "reports": rows}


def read_survey(triage_dir: Path) -> dict | None:
    path = Path(triage_dir) / "survey.json"
    return json.loads(path.read_text()) if path.is_file() else None


def write_survey(triage_dir: Path, data: dict, upstream: str) -> None:
    (Path(triage_dir) / "survey.json").write_text(json.dumps(data, indent=1) + "\n")
    (Path(triage_dir) / "survey.md").write_text(render_survey(data["reports"], upstream=upstream, when=data["read"]))


def pull(triage_dir: Path) -> None:
    """Rebase this clone's unpushed commits onto the remote.

    A GENERATED file that both sides changed takes the remote's copy and is never a conflict.
    Then the survey is put right here (merge_surveys()), left for the caller to commit, and
    commit_and_push() rebuilds the index from the merged entries.

    A rebase that stops, on a conflict or on a commit it cannot sign, is aborted before raising,
    never left in progress. Sessions may not run git here, so a clone left mid-rebase could not be
    repaired by the session that found it, and every later command would fail at this pull. The lock
    covers one clone only, so two clones (two computers, or two on one) that claim the same report
    at once conflict here.
    """
    branch = _run(["git", "symbolic-ref", "--short", "HEAD"], cwd=triage_dir).strip()
    if not _run(["git", "ls-remote", "--heads", "origin", branch], cwd=triage_dir).strip():
        return
    # A merge driver that does nothing leaves the side rebased onto, which is the remote's.
    _run(["git", "config", "merge.generated.driver", "true"], cwd=triage_dir)
    attributes = Path(
        _run(["git", "rev-parse", "--path-format=absolute", "--git-path", "info/attributes"], cwd=triage_dir).strip()
    )
    attributes.parent.mkdir(exist_ok=True)
    attributes.write_text("".join(f"/{name} merge=generated\n" for name in GENERATED))
    ours = read_survey(triage_dir)
    try:
        _run(["git", "pull", "--quiet", "--rebase", "--autostash", "origin", branch], cwd=triage_dir)
    except RuntimeError as e:
        rebasing = [
            Path(_run(["git", "rev-parse", "--path-format=absolute", "--git-path", state], cwd=triage_dir).strip())
            for state in ("rebase-merge", "rebase-apply")
        ]
        if not any(path.exists() for path in rebasing):
            raise
        conflicts = _run(["git", "diff", "--name-only", "--diff-filter=U"], cwd=triage_dir).split()
        _run(["git", "rebase", "--abort"], cwd=triage_dir)
        if not conflicts:
            # A rebase signs the commits it moves, so this is usually a signing agent that is locked
            # or did not answer. Called a conflict, it would send the maintainer to drop good commits.
            raise RuntimeError(
                f"{e}. No files conflict and nothing was lost: the rebase was aborted, so this clone is as it was. "
                "Run 'sync' again."
            ) from None
        unpushed = _run(["git", "log", "--format=%s", f"origin/{branch}..HEAD"], cwd=triage_dir).splitlines()
        raise RuntimeError(
            f"another clone pushed changes to {', '.join(conflicts)} that conflict with "
            f"this clone's commits {[sanitize(s, 200) for s in unpushed]!r}, which are not pushed. The rebase "
            "was aborted, so this clone is as it was. Do not run git here: tell the maintainer "
            "(docs/feedback-triage.md, 'When it goes wrong')"
        ) from None
    theirs = read_survey(triage_dir)
    if ours and theirs and (merged := merge_surveys(ours, theirs)) != theirs:
        config = parse_config((Path(triage_dir) / "config.yaml").read_text(encoding="utf8"))
        write_survey(triage_dir, merged, config["upstream"])


def _commit(triage_dir: Path, message: str) -> bool:
    """Commit everything in the triage clone, and say whether there was anything to commit."""
    _run(["git", "add", "-A", "."], cwd=triage_dir)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=triage_dir).returncode == 0:
        return False
    try:
        _run(["git", "commit", "--quiet", "-m", message], cwd=triage_dir)
    except RuntimeError as e:
        # Usually a signing agent that is locked or did not answer. The files are written and
        # staged, so nothing is lost; signing is never bypassed to get past it.
        raise RuntimeError(f"{e}. Nothing was lost: the files are written. Run 'sync' again.") from None
    return True


def commit_and_push(triage_dir: Path, message: str) -> str:
    """Commit everything in the triage clone and push it. Returns a line saying what happened.

    The push is confirmed against the remote, because a push from a flaky connection can fail
    without saying so, and a claim nobody else can see is not a claim.
    """
    committed = "committed" if _commit(triage_dir, message) else "nothing to commit"
    if not _run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], cwd=triage_dir).strip():
        return committed
    branch = _run(["git", "symbolic-ref", "--short", "HEAD"], cwd=triage_dir).strip()
    for _attempt in range(3):
        # Pulled before every attempt: a push usually fails because another computer pushed since
        # the last pull, and then repeating the push alone can only fail again.
        before = _run(["git", "rev-parse", "HEAD"], cwd=triage_dir).strip()
        pull(triage_dir)
        if _run(["git", "rev-parse", "HEAD"], cwd=triage_dir).strip() != before:
            config = parse_config((Path(triage_dir) / "config.yaml").read_text(encoding="utf8"))
            rebuild_index(Path(triage_dir), config)
            _commit(triage_dir, "Rebuild the index after merging another clone's changes")
        head = _run(["git", "rev-parse", "HEAD"], cwd=triage_dir).strip()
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
            "closed_at": issue.get("closed_at"),
            "title": issue["title"],
            "is_pr": "pull_request" in issue,
            "has_tests": body_has_tests(body),
            "links_back": upstream.lower() in body.lower(),
            "milestone": (issue.get("milestone") or {}).get("title"),
        }
    return linked


def fetch_report(upstream: str, number: int) -> dict:
    fields = "number,title,body,author,comments,updatedAt,state"
    return gh_json("issue", "view", str(number), "--repo", upstream, "--json", fields)


# GitHub refuses a search with more than five operators, or whose terms pass 256 characters, and
# allows 30 searches a minute, so CURIEs are searched for several at a time.
SEARCH_TERMS = 6
SEARCH_CHARS = 240


def existing_issues(repository: str, curies: list[str]) -> list[str]:
    """Open issues in *repository* that mention any of *curies*, as 'repo#N title (mentions ...)'."""
    batches: list[list[str]] = []
    for curie in curies:
        # Two more characters each, for the quotation marks.
        if (
            not batches
            or len(batches[-1]) >= SEARCH_TERMS
            or sum(len(c) + 2 for c in [*batches[-1], curie]) > SEARCH_CHARS
        ):
            batches.append([])
        batches[-1].append(curie)
    found = {}
    for batch in batches:
        query = f"repo:{repository} is:issue is:open " + " OR ".join(f'"{curie}"' for curie in batch)
        answer = gh_json("api", "-X", "GET", "search/issues", "-f", f"q={query}", "-f", "per_page=100")
        if answer.get("incomplete_results"):
            # A search that timed out is answered with a 200 and whatever it had found, often nothing.
            raise RuntimeError(f"GitHub did not finish searching {repository} for duplicates: try again")
        for item in answer["items"]:
            text = f"{item['title']}\n{item.get('body') or ''}"
            title, mentions, searched = found.setdefault(item["number"], (item["title"], [], []))
            searched += batch
            mentions += [c for c in batch if re.search(re.escape(c) + r"(?!\w)", text, re.IGNORECASE)]
    return [
        f"{repository}#{number} {sanitize(title, 80)} "
        # GitHub searches comments too, and its answer does not say where it found a term.
        + (f"(mentions {', '.join(mentions)})" if mentions else f"(found by searching for {', '.join(searched)})")
        for number, (title, mentions, searched) in sorted(found.items())
    ]


def create_issue(repository: str, title: str, body: str, labels: list[str]) -> dict:
    """File the issue and return GitHub's record of it (``number`` and ``id`` are what is used)."""
    payload = json.dumps({"title": title, "body": body, "labels": list(labels)})
    command = ["gh", "api", "-X", "POST", f"repos/{repository}/issues", "--input", "-"]
    result = subprocess.run(command, input=payload, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Filing in {repository} failed: {sanitize(result.stderr.strip(), 500)!r}")
    return json.loads(result.stdout)


def add_sub_issue(repository: str, parent: int, issue_id: int) -> None:
    _run(
        ["gh", "api", "-X", "POST", f"repos/{repository}/issues/{parent}/sub_issues", "-F", f"sub_issue_id={issue_id}"]
    )


def file_issue(
    triage_dir: Path,
    config: dict,
    *,
    number: int,
    repository: str,
    title: str,
    body: str,
    agent: str,
    services: dict,
    labels=(),
    parent: int | None = None,
    note: str | None = None,
    allow_overlap: bool = False,
) -> str:
    """File a component issue for report *number* and record it in the report's queue entry.

    Everything the runbook asks of a filed issue is checked first, and a draft that fails any of
    it raises ValueError and files nothing:

    - the report is claimed (it has a queue entry), and *repository* is one config.yaml lets an
      agent file in without asking;
    - the draft links the report and Babel Explorer, has BabelTests, and carries nothing from
      the report that must stay private (issue_problems());
    - its BabelTests were run on the reference target and at least one fails there. If all
      pass, the problem is fixed there as the draft asks about it, and an open issue would be an
      unexpected pass. A draft that leaves out conflations=none has not asked about the cliques
      that a conflation joins, which the refusal says;
    - no other queue entry (released and waiting ones included), and no open issue in
      *repository*, involves the same CURIEs, unless
      *allow_overlap* says that was looked at. This is the check that stops two sessions
      filing for one cause, and it works only because the caller holds the lock. The lock covers
      one clone, so the queue is pulled again just before this check, after the slow ones: an
      entry another computer pushed meanwhile counts. Nor may this
      report's own entry already record an issue filed for them, so that a rerun after a failed
      push does not file a second one. A draft with no CURIE to compare is refused in the same way.

    The notice that an agent filed it without review is appended here. Returns 'owner/repo#N'.
    """
    path = Path(triage_dir) / "queue" / f"{int(number)}.yaml"
    if not path.is_file():
        raise ValueError(f"#{number} has no queue entry: claim it first")
    allowed = {name.lower(): name for name in config["file_unasked"]}
    if repository.lower() not in allowed:
        raise ValueError(
            f"config.yaml does not list {repository} under file_unasked: put the draft in the entry and ask first"
        )
    repository = allowed[repository.lower()]
    me = config["me"] or gh_json("api", "user")["login"]
    report = fetch_report(config["upstream"], number)
    problems = issue_problems(
        title, body, report=report, upstream=config["upstream"], me=me, forbidden=config["forbidden_in_issues"]
    )
    if problems:
        raise ValueError("The draft cannot be filed. " + " ".join(problems))

    reference = config["reference_target"]
    counts = check_summary(check_tests(body, services)).get(reference)
    if not counts:
        raise ValueError(f"The draft's BabelTests were not run on {reference}, the reference target")
    # A mistyped test ("rejected") fails whatever is true, so it must not pass for the problem.
    if set(counts) - {"pass", "fail"}:
        raise ValueError(f"The draft's BabelTests did not run cleanly on {reference}: {counts}. Run 'check' on it.")
    if not counts.get("fail"):
        raise ValueError(
            f"The draft's BabelTests all pass on {reference}, so this is normally a 'fixed' reply and not a new "
            "issue. But a test runs with GeneProtein and DrugChemical conflation both on unless it says otherwise: if "
            "the problem is with the cliques themselves, add conflations=none to the test and file it if it then fails"
        )

    curies = draft_curies(body)
    if not curies and not allow_overlap:
        raise ValueError(
            "The draft names no CURIE, so nothing could be compared with it. Name the identifiers it is about or, "
            "if there are none, search by name and then file with --allow-overlap"
        )
    found = existing_issues(repository, curies)
    # Nothing slow comes after this, so that little time is left for another computer to file in.
    pull(triage_dir)
    if not path.is_file():
        raise ValueError(f"#{number} no longer has a queue entry, released from another computer: claim it first")
    own = load_entry(path)
    filed_before = [i["issue"] for i in own.get("babel_issues", []) if i["filed_by"] == "agent"]
    shared = sorted(set(curies) & set(own.get("curies", [])))
    overlaps = (
        [f"queue/{path.name} already records {', '.join(filed_before)}, filed for this report ({', '.join(shared)})"]
        if filed_before and shared
        else []
    )
    overlaps += (
        overlapping_entries(curies, read_queue(triage_dir), number)
        + overlapping_entries(curies, read_released(triage_dir), number, RELEASED)
        + overlapping_entries(curies, read_waiting(triage_dir), number, WAITING)
        + found
    )
    if overlaps and not allow_overlap:
        raise ValueError(
            "Something else may already cover this. Read each of these, then file with --allow-overlap "
            "if this is still a separate issue: " + "; ".join(overlaps)
        )

    created = create_issue(
        repository, title, body.rstrip() + "\n\n---\n\n" + AGENT_NOTICE.format(agent=agent) + "\n", labels
    )
    issue_id = f"{repository}#{created['number']}"
    notes = [note] if note else []
    if parent is not None:
        try:
            add_sub_issue(repository, parent, created["id"])
            notes.insert(0, f"Sub-issue of {repository}#{parent}.")
        except RuntimeError as e:
            notes.insert(0, f"Could not be made a sub-issue of {repository}#{parent}: {e}")

    # Recorded before anything else can fail, so that a filed issue is never missing from its entry.
    entry = load_yaml(path.read_text(encoding="utf8"), f"queue/{path.name}")
    filed = {"issue": issue_id, "url": issue_url(issue_id), "filed_by": "agent"}
    if notes:
        filed["note"] = " ".join(notes)
    entry["babel_issues"] = [*(entry.get("babel_issues") or []), filed]
    entry["curies"] = sorted({*(entry.get("curies") or []), *curies})
    path.write_text(yaml.safe_dump(entry, sort_keys=False, allow_unicode=True, width=110), encoding="utf8")
    return issue_id


def survey(triage_dir: Path, config: dict) -> tuple[list[dict], list[str]]:
    """Recompute every report's state, write the survey and the index, and move the entries whose
    answer was posted to WAITING.

    Returns the survey rows and the messages about what happened to queue entries.
    """
    me = config["me"] or gh_json("api", "user")["login"]
    # From before the tracker is read, which takes a while: merge_surveys() must not take this survey
    # for later than a `wait` on another computer that it did not see.
    when = now_utc()
    reports = fetch_reports(config)
    by_number = {report["number"]: report for report in reports}
    refs_of = {
        r["number"]: classify(r, me=me, components=config["components"], linked={}, agent_markers=[])["refs"]
        for r in reports
    }
    recorded = {
        ref
        for folder in ("queue", RELEASED, WAITING)
        for entry in read_queue(triage_dir, folder)
        if entry["feedback"] in by_number
        for ref in issue_refs(entry, config["components"])
    }
    linked = fetch_linked(sorted(recorded.union(*refs_of.values())), config["upstream"])

    messages, pairs, markers = [], [], config["agent_markers"]
    for folder, what in (("queue", "entry"), (RELEASED, "released entry")):
        for entry in read_queue(triage_dir, folder):
            report = by_number.get(entry["feedback"])
            if folder == RELEASED:
                # Answered, it waits like any other, even if it was released before it was drafted
                # (state 'claimed'): left here, `next` would hand it out before any new report.
                status = "posted" if report and posted_answer(entry, report, me, markers) else "released"
            else:
                status = entry_status(entry, report, me, markers)
            if status == "posted":
                answer = posted_answer(entry, report, me, markers)
                to_waiting(
                    triage_dir,
                    triage_dir / folder / f"{entry['feedback']}.yaml",
                    entry,
                    answer,
                    seen_through=answer["createdAt"],
                    refs=refs_of[entry["feedback"]],
                )
                messages.append(f"#{entry['feedback']}: reply posted, {what} moved to {WAITING}/")
                continue
            if status in ("stale", "gone"):
                messages.append(f"#{entry['feedback']}: {status}; read the report again before using this entry")
            pairs.append((entry, status))
    queued = {entry["feedback"]: status for entry, status in pairs}
    waiting = {entry["feedback"]: entry for entry in read_waiting(triage_dir)}
    entries = {entry["feedback"]: entry for entry, _status in pairs} | waiting

    rows = []
    for report in reports:
        result = classify(
            report,
            me=me,
            components=config["components"],
            linked=linked,
            agent_markers=config["agent_markers"],
            **answered_context(entries.get(report["number"], {}), config["components"]),
        )
        if report["number"] in waiting and report["number"] not in queued:
            queued[report["number"]] = f"waiting for a {waiting[report['number']]['waiting_for']}"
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
                "curies": report_curies(
                    "\n".join([report["title"], report["body"] or "", *[c["body"] or "" for c in report["comments"]]])
                ),
            }
        )
    group_reports(rows)
    write_survey(triage_dir, {"read": when, "reports": rows}, config["upstream"])
    states = {row["number"]: row["state"] for row in rows}
    # A claim moves a waiting entry back into the queue, so these are reports nobody has claimed.
    waiting_pairs = [(entry, states.get(number, "gone")) for number, entry in waiting.items()]
    messages += [
        f"#{entry['feedback']}: answered, and now {state}" for entry, state in waiting_pairs if state != "waiting"
    ]
    (triage_dir / "README.md").write_text(
        render_index(
            pairs, upstream=config["upstream"], waiting=waiting_pairs, waiting_replies=waiting_replies(triage_dir)
        )
    )
    return rows, messages


def rebuild_index(triage_dir: Path, config: dict) -> None:
    """Check every entry and rewrite README.md, without reading GitHub: an entry's status is
    whatever the last survey recorded for it."""
    recorded, states = {}, {}
    if surveyed := read_survey(triage_dir):
        recorded = {r["number"]: r.get("queue") for r in surveyed["reports"]}
        states = {r["number"]: r["state"] for r in surveyed["reports"]}
    # A report released or answered since the last survey and claimed again is in neither now.
    pairs = [
        (entry, status if status in ("drafted", "stale", "gone") else None)
        for entry in read_queue(triage_dir)
        for status in [recorded.get(entry["feedback"])]
    ]
    pairs = [(entry, status or entry["state"]) for entry, status in pairs]
    pairs += [(entry, "released") for entry in read_released(triage_dir)]
    waiting = [(entry, states.get(entry["feedback"], "gone")) for entry in read_waiting(triage_dir)]
    (triage_dir / "README.md").write_text(
        render_index(pairs, upstream=config["upstream"], waiting=waiting, waiting_replies=waiting_replies(triage_dir))
    )


def wait_problem(triage_dir: Path, report: dict, config: dict, *, me: str) -> str | None:
    """Why *report* cannot be put in WAITING, or None."""
    number = int(report["number"])
    result = classify(report, me=me, components=config["components"], linked={}, agent_markers=config["agent_markers"])
    if not result["last_answered"]:
        return f"#{number} has no answer from {me}: there is nothing for it to wait on"
    path = Path(triage_dir) / "queue" / f"{number}.yaml"
    if path.is_file():
        entry = load_entry(path)
        if entry["state"] == "claimed":
            return f"#{number} is claimed by {entry['owner']}: they release it, or finish it, first"
    return None


def unread_problem(survey: dict | None, report: dict, me: str) -> str | None:
    """Why *report*'s comments cannot all be marked read, or None: somebody else has commented since
    the survey that the maintainer decided from, so that comment would go unanswered unseen.

    Compared with the report's ``updatedAt`` in the survey and not with when the survey was made,
    because both times are then GitHub's and this computer's clock does not matter."""
    number = report["number"]
    row = next((row for row in (survey or {}).get("reports", []) if row["number"] == number), None)
    if row is None:
        return f"#{number} is not in the last survey: run 'survey', or check it is open and in scope"
    unread = [c for c in report["comments"] if c["createdAt"] > row["updatedAt"] and _login(c) != me.lower()]
    if not unread:
        return None
    links = ", ".join(f"{c['url']} ({c['createdAt']})" for c in unread)
    return (
        f"#{number} has {len(unread)} comment(s) since the last survey: read {links}, run 'survey', then 'wait' again"
    )


def refresh_row(triage_dir: Path, config: dict, report: dict, me: str) -> None:
    """Recompute one report's row in survey.json and survey.md from *report* and its waiting
    entry, so that the index shows what `wait` did before the next survey."""
    data = read_survey(triage_dir)
    entry_path = Path(triage_dir) / WAITING / f"{int(report['number'])}.yaml"
    if not data or not entry_path.is_file():
        return
    row = next((r for r in data["reports"] if r["number"] == report["number"]), None)
    if row is None:
        return
    entry = load_entry(entry_path)
    linked = row.get("linked", {})
    # An issue recorded since the last survey is in no row yet.
    missing = [ref for ref in issue_refs(entry, config["components"]) if ref not in linked]
    linked.update(fetch_linked(missing, config["upstream"]))
    result = classify(
        report,
        me=me,
        components=config["components"],
        linked=linked,
        agent_markers=config["agent_markers"],
        **answered_context(entry, config["components"]),
    )
    row.update({key: result[key] for key in _REFRESHED_KEYS if key in result})
    row["linked"] = {ref: linked[ref] for ref in result["refs"] if ref in linked}
    row["queue"] = f"waiting for a {entry['waiting_for']}"
    row["read"] = now_utc()
    write_survey(triage_dir, data, config["upstream"])


def wait(triage_dir: Path, report: dict, config: dict, *, me: str, waiting_for: str | None) -> str:
    """Put *report* in WAITING as it stands: every comment on it has been read, and the next one
    that is more than an acknowledgement (or any, while it waits for a ``detail``) brings it back.

    This is the maintainer's way to say "nothing to answer here". It works on a report with a
    drafted entry (the work is kept, unposted), a released or waiting entry, or none at all, as
    for a report answered before the queue existed. A report somebody has claimed is refused, and
    so is one *me* has never answered. Returns what was done.
    """
    problem = wait_problem(triage_dir, report, config, me=me)
    if problem:
        raise ValueError(problem)
    number = int(report["number"])
    queue = Path(triage_dir) / "queue"
    result = classify(report, me=me, components=config["components"], linked={}, agent_markers=config["agent_markers"])
    answer = next(
        c for c in report["comments"] if _login(c) == me.lower() and c["createdAt"] == result["last_answered"]
    )
    seen_through = max(c["createdAt"] for c in report["comments"])
    refs = result["refs"]

    for path in (queue / f"{number}.yaml", Path(triage_dir) / RELEASED / f"{number}.yaml"):
        if path.is_file():
            entry = load_entry(path)
            if waiting_for:
                entry["waiting_for"] = waiting_for
            moved = to_waiting(triage_dir, path, entry, answer, seen_through=seen_through, refs=refs)
            what = load_entry(moved)["waiting_for"]
            return f"moved queue/{path.relative_to(queue)} to {WAITING}/, waiting for a {what}"

    path = Path(triage_dir) / WAITING / f"{number}.yaml"
    if path.is_file():
        entry = load_entry(path)
        entry.update(
            {"posted": posted_url(entry, answer), "posted_at": answer["createdAt"], "seen_through": seen_through}
        )
        if waiting_for:
            entry["waiting_for"] = waiting_for
        path.write_text(yaml.safe_dump(entry, sort_keys=False, allow_unicode=True, width=110), encoding="utf8")
        return f"read through {seen_through}, waiting for a {entry['waiting_for']}"
    entry = {
        "feedback": number,
        "url": issue_url(f"{config['upstream']}#{number}"),
        "title": report["title"],
        "waiting_for": waiting_for,
    }
    to_waiting(triage_dir, path, entry, answer, seen_through=seen_through, refs=refs)
    return f"added to {WAITING}/, waiting for a {waiting_for or default_waiting_for(entry, refs)}"


# This checkout's targets, found beside the package rather than in the working directory, because
# a session in another repository (Babel) runs the tool from its own directory with
# `uv run --project <this checkout>`.
CHECKOUT_TARGETS_INI = Path(__file__).resolve().parents[2] / "tests" / "targets.ini"


def targets_ini_path(argument: Path | None) -> Path:
    """``--targets-ini`` if given, else this checkout's. A copy of the package outside a checkout
    has no tests/ beside it, and then the flag is required rather than a guess at the working directory."""
    if argument:
        return Path(argument)
    if CHECKOUT_TARGETS_INI.is_file():
        return CHECKOUT_TARGETS_INI
    raise ValueError(f"No targets.ini at {str(CHECKOUT_TARGETS_INI)!r}: pass --targets-ini")


def check_targets(targets: list[str], config, targets_ini: Path) -> None:
    """Raise ValueError if targets.ini, read into *config*, lacks any of the named targets."""
    unknown = [target for target in targets if target not in config]
    if unknown:
        raise ValueError(f"No target {unknown!r} in {targets_ini}")


def target_services(targets: list[str], targets_ini: Path) -> dict:
    """{target: (NodeNorm, NameRes)} for the named targets in tests/targets.ini."""
    # Imported here so that surveying and claiming do not need the services' modules.
    from babel_validation import CachedNameRes, CachedNodeNorm

    _names, _allowlist, config = read_targets(targets_ini)
    check_targets(targets, config, targets_ini)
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
    One that is mistyped (too few parameters, not a CURIE) is ``rejected``, not a ``fail``: it
    would fail whether or not the problem is there.
    """
    from babel_validation import Assertion, parse_babel_tests, run_assertions
    from babel_validation.assertions import ASSERTION_HANDLERS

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
                if assertion.is_known:
                    rejected = ASSERTION_HANDLERS[assertion.assertion.lower()].why_rejected(
                        param_set or [], "the draft"
                    )
                    if rejected:
                        rows.append((target, label, "rejected", sanitize(rejected, 300)))
                        continue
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


def target_graphs(targets: list[str] | None, targets_ini: Path) -> dict[str, dict | None]:
    """{target: its Retriever's tiers}, as fetch_graph_tiers() gives them: None for a target without
    a Retriever. With no targets named, every one that has a Retriever."""
    names, _allowlist, config = read_targets(targets_ini)
    if not targets:
        targets = [name for name in names if config[name].get("RetrieverURL")]
    check_targets(targets, config, targets_ini)
    return {target: fetch_graph_tiers(config[target].get("RetrieverURL")) for target in targets}


def render_graphs(target: str, tiers: dict | None) -> list[str]:
    """
    The lines that say which Babel releases a target's knowledge graphs were built on.

    A tier on more than one release also gets a line per release naming its graphs, because a fix
    shows only in results from the graphs that have it.
    """
    if tiers is None:
        return [f"{target}: no Retriever"]
    lines = []
    for key, tier in tiers.items():
        label = f"{target} {key.replace('_', ' ')}"
        if "error" in tier:
            lines.append(f"{label}: could not be read ({tier['error']})")
            continue
        lines.append(f"{label}: {summarize_graph_tier(tiers, key)}")
        releases = [*tier["releases"], *([None] if tier["unreadable"] else [])]
        if len(releases) > 1:
            for release in releases:
                # sanitize() keeps newlines, and a graph's name must not be able to start a line.
                names = sorted(" ".join(g["name"].split()) for g in tier["graphs"] if g["babel_version"] == release)
                lines.append(f"    {release or 'unreadable'}: {', '.join(names)}")
    return lines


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
    release_parser.add_argument("number", type=int, nargs="+")
    release_parser.add_argument(
        "--keep", action="store_true", help="Set drafted work aside for the next claim instead of deleting it"
    )
    wait_parser = commands.add_parser(
        "wait", help="Mark an answered report's comments read, and keep it in queue/waiting/ (the maintainer's call)"
    )
    wait_parser.add_argument("number", type=int, nargs="+")
    wait_parser.add_argument(
        "--for",
        dest="waiting_for",
        choices=WAITING_FOR,
        help="What it waits for: a component issue's fix, or more detail from someone on the report "
        "(default: as before, else 'detail' for a 'fixed' verdict, else 'fix' if it links a component issue)",
    )
    sync_parser = commands.add_parser("sync", help="Check every entry, rebuild the index, commit and push")
    sync_parser.add_argument("-m", "--message", default="Update the queue")
    file_parser = commands.add_parser("file-issue", help="File a component issue for a claimed report")
    file_parser.add_argument("number", type=int, help="The report the issue is for")
    file_parser.add_argument("--repo", required=True, help="Where to file it, as owner/name")
    file_parser.add_argument("--title", required=True)
    file_parser.add_argument("--body-file", type=Path, required=True)
    file_parser.add_argument(
        "--agent", required=True, help="Who is filing, for the notice: 'Claude ... (an AI coding agent)'"
    )
    file_parser.add_argument("--label", action="append", default=[])
    file_parser.add_argument("--parent", type=int, help="Make it a sub-issue of this issue in the same repository")
    file_parser.add_argument("--note", help="A note for the queue entry")
    file_parser.add_argument(
        "--allow-overlap", action="store_true", help="File although something else involves the same CURIEs"
    )
    file_parser.add_argument("--targets-ini", type=Path, help="Default: tests/targets.ini in this checkout")
    check_parser = commands.add_parser("check", help="Run the BabelTests in a draft against several targets")
    check_parser.add_argument("file", type=Path)
    check_parser.add_argument("--target", action="append", help="A target in tests/targets.ini; may repeat")
    check_parser.add_argument("--targets-ini", type=Path, help="Default: tests/targets.ini in this checkout")
    link_parser = commands.add_parser("link", help="Print a Babel Explorer link")
    link_parser.add_argument("page", choices=["nodenorm", "nameres", "autocomplete"])
    link_parser.add_argument("queries", nargs="+")
    link_parser.add_argument("--target", action="append")
    link_parser.add_argument("--expected", action="append", default=[])
    link_parser.add_argument("--preset")
    graphs_parser = commands.add_parser(
        "graphs", help="Print the Babel releases each target's knowledge graphs were built on"
    )
    graphs_parser.add_argument(
        "--target", action="append", help="A target in tests/targets.ini; may repeat (default: all with a Retriever)"
    )
    graphs_parser.add_argument("--targets-ini", type=Path, help="Default: tests/targets.ini in this checkout")
    args = parser.parse_args(argv)

    if args.command == "link":
        targets = args.target or ["dev", "ci", "test", "prod"]
        print(explorer_link(args.page, args.queries, targets=targets, expected=args.expected, preset=args.preset))
        return 0
    if args.command == "check":
        services = target_services(args.target or ["ci"], targets_ini_path(args.targets_ini))
        rows = check_tests(args.file.read_text(encoding="utf8"), services)
        for target, test, status, message in rows:
            print(f"{target:6} {status:8} {test}\n{'':16}{message}")
        for target, counts in check_summary(rows).items():
            print(f"{target}: " + ", ".join(f"{count} {status}" for status, count in sorted(counts.items())))
        if not rows:
            print("No BabelTests found in the draft.")
        return 0
    if args.command == "graphs":
        graphs = target_graphs(args.target, targets_ini_path(args.targets_ini))
        for target, tiers in graphs.items():
            print("\n".join(render_graphs(target, tiers)))
        # An unread tier says nothing about whether a fix is visible, so it is not a success.
        return int(any("error" in tier for tiers in graphs.values() for tier in (tiers or {}).values()))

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
        released = read_released(triage_dir)
        if released:
            numbers = ", ".join(f"#{entry['feedback']}" for entry in released)
            print(f"Released, with earlier work for the next claim: {numbers}")
        waiting = read_waiting(triage_dir)
        if waiting:
            counts = {what: sum(entry["waiting_for"] == what for entry in waiting) for what in WAITING_FOR}
            print(
                f"Answered and waiting: {len(waiting)} ({', '.join(f'{n} for a {what}' for what, n in counts.items())})"
            )
        return 0

    with lock(triage_dir):
        pull(triage_dir)
        if args.command == "survey":
            rows, messages = survey(triage_dir, config)
            for message in messages:
                print(message)
            for state in STATES:
                print(f"{sum(row['state'] == state for row in rows):4}  {state}")
            when = read_survey(triage_dir)["read"]
            print(commit_and_push(triage_dir, f"Survey {config['upstream']}: {len(rows)} reports in scope"))
            if read_survey(triage_dir)["read"] != when:
                print("Another computer pushed a later survey meanwhile. That one was kept: see survey.md, not this.")
        elif args.command == "sync":
            rebuild_index(triage_dir, config)
            print(commit_and_push(triage_dir, args.message))
        elif args.command == "release":
            # Every report is checked before any is released, so a refusal changes nothing.
            problems = [p for p in (release_problem(triage_dir, n, args.keep) for n in args.number) if p]
            if problems:
                sys.exit("\n".join(problems))
            check_queue(triage_dir)
            for number in args.number:
                print(f"#{number}: {release(triage_dir, number, args.keep)}")
            rebuild_index(triage_dir, config)
            numbers = ", ".join(f"#{n}" for n in args.number)
            print(commit_and_push(triage_dir, f"Release {numbers}" + (", keeping their work" if args.keep else "")))
        elif args.command == "wait":
            me = config["me"] or gh_json("api", "user")["login"]
            # Every report is checked before any is moved, so a refusal changes nothing.
            reports = [fetch_report(config["upstream"], number) for number in args.number]
            surveyed = read_survey(triage_dir)
            problems = [
                p
                for r in reports
                for p in [wait_problem(triage_dir, r, config, me=me) or unread_problem(surveyed, r, me)]
                if p
            ]
            if problems:
                sys.exit("\n".join(problems))
            check_queue(triage_dir)
            for report in reports:
                print(f"#{report['number']}: " + wait(triage_dir, report, config, me=me, waiting_for=args.waiting_for))
                refresh_row(triage_dir, config, report, me)
            rebuild_index(triage_dir, config)
            numbers = ", ".join(f"#{n}" for n in args.number)
            print(commit_and_push(triage_dir, f"Wait on {numbers}, every comment read"))
        elif args.command == "file-issue":
            issue_id = file_issue(
                triage_dir,
                config,
                number=args.number,
                repository=args.repo,
                title=args.title,
                body=args.body_file.read_text(encoding="utf8"),
                agent=args.agent,
                services=target_services([config["reference_target"]], targets_ini_path(args.targets_ini)),
                labels=args.label,
                parent=args.parent,
                note=args.note,
                allow_overlap=args.allow_overlap,
            )
            # Said before anything else can fail: a failed push must not read as a failed filing.
            print(f"Filed {issue_url(issue_id)}", flush=True)
            rebuild_index(triage_dir, config)
            print(commit_and_push(triage_dir, f"File {issue_id} for #{args.number}"))
            print("Nobody has reviewed it. Tell the maintainer, and check the harness sees it:")
            print(f"  uv run pytest tests/github_issues/test_github_issues.py --target ci --issue {issue_id}")
        else:  # next, claim
            check_queue(triage_dir)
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
            had_work = {
                r["number"]
                for r in rows
                for folder in (RELEASED, WAITING)
                if (triage_dir / folder / f"{r['number']}.yaml").is_file()
            }
            holder = claim(triage_dir, row["number"], row["title"], owner, now_utc(), config["upstream"])
            if holder:
                sys.exit(f"#{row['number']} is already claimed by {holder}")
            # `next` hands out a group whole, because its reports probably share a cause; `claim N`
            # takes the one report asked for and says who has the rest. A mate that is waiting needs
            # nothing, so it is named and left where it is.
            claimed, elsewhere = [row], []
            for mate, mate_holder in group_mates(rows, row, triage_dir):
                idle = needs_nothing(mate, triage_dir) and args.command == "next" and args.state != "waiting"
                if mate_holder is None and args.command == "next" and not idle:
                    claim(triage_dir, mate["number"], mate["title"], owner, now_utc(), config["upstream"])
                    claimed.append(mate)
                else:
                    elsewhere.append((mate, mate_holder))
            rebuild_index(triage_dir, config)
            numbers = ", ".join(f"#{r['number']}" for r in claimed)
            pushed = commit_and_push(triage_dir, f"Claim {numbers} for {owner}")
            print(f"Claimed {numbers} for {owner} ({pushed})")
            keys = ("number", "title", "url", "state", "refs", "agent_triaged", "group_shares")
            print(json.dumps([{k: r.get(k) for k in keys} for r in claimed], indent=1))
            for r in claimed:
                if r["number"] in had_work:
                    print(
                        f"Earlier work on #{r['number']} is restored into queue/{r['number']}.yaml and its reply: "
                        "start from it, and check it before trusting it."
                    )
            # Asked again: the push may have pulled in a claim made on another computer meanwhile.
            holders = {mate["number"]: holder for mate, holder in group_mates(rows, row, triage_dir)}
            for mate, _ in elsewhere:
                mate_holder = holders[mate["number"]]
                unclaimed = "answered and waiting" if needs_nothing(mate, triage_dir) else "unclaimed"
                who = f"claimed by {mate_holder}" if mate_holder else unclaimed
                print(f"Same group, {who}: #{mate['number']} {mate['title']!r}. Check it before filing anything.")
    return 0
