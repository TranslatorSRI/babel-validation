"""Read NameRes lookup logs out of whatever log exports are in a directory.

NameRes logs one line per lookup, when it finishes:

    INFO:api.server:Lookup query to Solr for "neutrop" (autocomplete=True, highlighting=False,
    offset=0, limit=20, biolink_types=[], only_prefixes=, exclude_prefixes=, only_taxa=None):
    took 22.01ms (with 21.30ms waiting for Solr)

`parse_record()` reads one such line, in the format of any NameRes version so far, and
`load_exports()` reads every CloudWatch Logs Insights JSON export under a directory. It keeps
each autocomplete lookup once and says, per file, what was read and what was left out.

Standard library only. Used by `log-analysis/nameres/analyze_nameres_logs.py`.

Log files are untrusted input: the queries and filters in them were sent by whoever called the
service, and NameRes logs the filters as they came. So the patterns take time proportional to a
line's length, a line that can't be read is truncated and `repr()`-escaped before it reaches a
message, and a few such lines don't stop the rest from loading.
"""

import ast
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

from babel_validation.tools.nodenorm_logs import merge_windows


@dataclass
class QueryLogEntry:
    """A single NameRes Solr lookup, parsed from one log line."""

    time: datetime  # when NameRes logged it, which is when the lookup finished
    query: str
    query_length: int
    autocomplete: bool
    highlighting: bool
    offset: int
    limit: int
    biolink_types: list[str]
    only_prefixes: list[str]
    exclude_prefixes: list[str]
    only_taxa: list[str]
    took_ms: float  # total request time (for a failed lookup: time until it failed)
    solr_wait_ms: float  # time spent waiting for Solr; NaN for a failed lookup
    slow_query: bool  # took longer than SLOW_QUERY_MS
    # NameRes's `exact` parameter (exact-match mode, from v1.7.1), not the
    # autocomplete=False lookups that #139 calls "exact": "label", "synonyms"
    # or "any". None is the default tokenized search, which is what a line logging
    # `exact=None` and an older line with no `exact=` both were.
    exact: str | None = None
    outcome: str = "ok"  # "ok", or a failed lookup's "timeout" / "error" / "cancelled"
    error_type: str = ""  # exception class of a failed lookup, e.g. "ReadTimeout"
    pod_name: str = ""
    image_tag: str = ""
    source_file: str = ""  # export the line came from, for provenance


# NameRes's own default threshold for a slow query. Worked out from the time rather than
# read from the "SLOW QUERY" marker, because v1.7.0 and v1.7.1 never write the marker, and
# failed lookups say "FAILED QUERY" instead.
SLOW_QUERY_MS = 500.0

# A lookup line, in every NameRes version so far, is:
#
#   [FAILED QUERY (<outcome>: <exception>): ]Lookup query to Solr for <query as JSON>
#   (autocomplete=…, highlighting=…, offset=…, limit=…, biolink_types=<Python list>,
#   only_prefixes=…, exclude_prefixes=…, only_taxa=…[, exact=…])[:] <timing>
#
# The versions differ in the ending: ") took" (release-v1.5.2-with-metrics), "): took"
# (v1.7.0), "exact=...): took" (v1.7.1 on), and the Solr figure as "waiting for Solr"
# (v1.7.1 and earlier) or "for the Solr round trip" (after). "cancelled" failures are
# also from after v1.7.1.
#
# A caller chose the query, the types and the three filters, and NameRes escapes only the
# first two. So the line is read from both ends, with the filters as whatever is left in
# the middle. In each pattern, neighbouring quantifiers can't match the same characters,
# which keeps the time proportional to the line's length. One pattern with a `.*?` per
# field took hours on a crafted line.
LOOKUP_MARKER = "Lookup query to Solr for "
_FAILED_RE = re.compile(r"FAILED QUERY \((timeout|error|cancelled): (\w+)\): \Z")
_HEAD_RE = re.compile(
    r'"(?P<query>(?:[^"\\]|\\.)*)" '
    r"\(autocomplete=(?P<autocomplete>True|False|None), "
    r"highlighting=(?P<highlighting>True|False|None), "
    r"offset=(?P<offset>\d+|None), limit=(?P<limit>\d+|None), "
    r"""biolink_types=(?P<biolink_types>None|\[(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|, )*\]), """
    r"only_prefixes="
)
# `exact` is logged as NameRes formats its ExactMatchMode enum: `None`, or
# `ExactMatchMode.<mode>`. NameRes has never logged `exact=True` or `exact=False`.
_TAIL_RE = re.compile(
    r"(?P<exact_field>, exact=(?:None|ExactMatchMode\.(?P<exact>label|synonyms|any)))?\):? "
    r"(?:took (?P<took>\d+(?:\.\d+)?)ms "
    r"\(with (?P<solr>\d+(?:\.\d+)?)ms (?:waiting for Solr|for the Solr round trip)\)"
    r"|failed after (?P<failed_after>\d+(?:\.\d+)?)ms)\s*\Z"
)


def _parse_filter_list(value: str) -> list[str]:
    """Normalize a '|'-delimited filter field; '' or 'None' -> []."""
    value = value.strip()
    if value in ("", "None"):
        return []
    return [part for part in value.split("|") if part]


def _writable(text: str) -> str:
    """`text` with any half of a surrogate pair replaced, so it can be written as UTF-8."""
    return text.encode("utf-8", "replace").decode("utf-8")


def _unreadable(line: str) -> ValueError:
    return ValueError(f"Unparseable NameRes lookup line ({len(line):,} characters): {line[:300]!r}")


def parse_record(record: dict, source_file: str = "") -> QueryLogEntry | None:
    """Parse one CloudWatch record into a QueryLogEntry, or None if it is not a
    NameRes lookup line. Raises ValueError for a lookup line it cannot read."""
    message = record.get("@message")
    if isinstance(message, str) and message.startswith("{"):
        try:
            message = json.loads(message)
        except (ValueError, RecursionError):
            pass
    line = message.get("log") if isinstance(message, dict) else message
    if not isinstance(line, str):
        return None

    before, marker, rest = line.partition(LOOKUP_MARKER)
    # A quote before the marker means it is inside something a caller sent: NameRes also
    # logs each bulk request with its strings.
    if not marker or '"' in before or "'" in before:
        return None

    failed = _FAILED_RE.search(before)
    head = _HEAD_RE.match(rest)
    tail = _TAIL_RE.search(rest, head.end()) if head else None
    # A FAILED QUERY prefix and a "failed after" ending come together or not at all.
    if not tail or ("FAILED QUERY" in before) != bool(failed) or bool(failed) != bool(tail["failed_after"]):
        raise _unreadable(line)

    only_prefixes, found_exclude, others = rest[head.end() : tail.start()].partition(", exclude_prefixes=")
    exclude_prefixes, found_taxa, only_taxa = others.partition(", only_taxa=")
    # Without an `exact=` that _TAIL_RE knows, one in the filters is most likely a mode
    # NameRes has added since, so don't read it as part of only_taxa.
    if not found_exclude or not found_taxa or (tail["exact_field"] is None and ", exact=" in only_taxa):
        raise _unreadable(line)

    try:
        query = _writable(json.loads(f'"{head["query"]}"'))
        biolink_types = [_writable(t) for t in ast.literal_eval(head["biolink_types"]) or []]
        # /bulk-lookup accepts null for these. Read it as the default for each.
        offset = 0 if head["offset"] == "None" else int(head["offset"])
        limit = 10 if head["limit"] == "None" else int(head["limit"])
    except (ValueError, SyntaxError) as e:
        raise _unreadable(line) from e

    k8s = message.get("kubernetes") if isinstance(message, dict) else None
    k8s = k8s if isinstance(k8s, dict) else {}
    image = str(k8s.get("container_image") or "")
    took_ms = float(tail["failed_after"] or tail["took"])

    return QueryLogEntry(
        time=datetime.fromisoformat(record["@timestamp"]),
        query=query,
        query_length=len(query),
        autocomplete=head["autocomplete"] == "True",
        highlighting=head["highlighting"] == "True",
        offset=offset,
        limit=limit,
        biolink_types=biolink_types,
        only_prefixes=_parse_filter_list(only_prefixes),
        exclude_prefixes=_parse_filter_list(exclude_prefixes),
        only_taxa=_parse_filter_list(only_taxa),
        took_ms=took_ms,
        # NaN rather than 0: pandas skips NaN, so Solr-wait statistics leave out
        # failed lookups while total-latency statistics still count them.
        solr_wait_ms=float("nan") if failed else float(tail["solr"]),
        slow_query=took_ms > SLOW_QUERY_MS,
        exact=tail["exact"],
        outcome=failed[1] if failed else "ok",
        error_type=failed[2] if failed else "",
        pod_name=str(k8s.get("pod_name") or ""),
        image_tag=image.split(":")[-1] if image else "",
        source_file=source_file,
    )


# The most rows CloudWatch Logs Insights will return for one query.
INSIGHTS_ROW_LIMIT = 10_000


@dataclass
class LoadedExports:
    entries: list  # the QueryLogEntry of every distinct autocomplete lookup
    files: list  # one dict per file, for the summary table
    unreadable: list  # {"file", "line"} for each lookup line that could not be read
    covered: list  # (start, end) of the periods the exports cover, merged


def record_key(record: dict) -> tuple:
    """What tells one log event from another, using only fields every export has.

    `@message` holds the container runtime's own timestamp, to the nanosecond.
    `@timestamp`, to the millisecond, stands in where a message is plain text.
    """
    message = record["@message"]
    if not isinstance(message, dict):
        return (None, record["@timestamp"], str(message))
    k8s = message.get("kubernetes")
    pod = k8s.get("pod_name") if isinstance(k8s, dict) else None
    return (str(pod), str(message.get("time") or record["@timestamp"]), str(message.get("log")))


def read_export(path) -> tuple[list, list, str]:
    """(rows, their times, "") from one file, or ([], [], why it was skipped)."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        return [], [], "not valid JSON"
    if rows == []:
        return [], [], "no rows"
    not_an_export = "not a Logs Insights export with @timestamp and @message in every row"
    if not isinstance(rows, list) or not all(isinstance(row, dict) and "@message" in row for row in rows):
        return [], [], not_an_export
    try:
        times = [datetime.fromisoformat(row["@timestamp"]) for row in rows]
        min(times)  # raises TypeError if only some have a time zone
        return rows, times, ""
    except (KeyError, TypeError, ValueError):
        return [], [], not_an_export


def what_the_limit_cut_off(times: list) -> str:
    """Which rows an export that reached Logs Insights' limit is missing."""
    if times == sorted(times, reverse=True):
        where = f"before {min(times)}"
    elif times == sorted(times):
        where = f"after {max(times)}"
    else:
        where = "anywhere in this period, because the query did not sort by time"
    return f"has exactly as many rows as CloudWatch returns, so rows may be missing {where}"


def load_exports(log_dir, row_limit: int = INSIGHTS_ROW_LIMIT) -> LoadedExports:
    """Read every .json file under `log_dir`, keeping each autocomplete lookup once.

    Raises ValueError if many lookup lines can't be read, since that means NameRes has
    changed its log format, and leaving them out would make that version's traffic look
    as if it never happened. A few are only reported: NameRes logs filters exactly as the
    caller sent them, and long lines may be split in two, so an odd request can produce a
    line that nothing could read, and one request must not block every export.
    """
    entries, files, unreadable, spans = [], [], [], []
    seen = Counter()  # record_key -> the most times any one export so far holds it
    lookups = 0
    for path in sorted(p for p in log_dir.rglob("*.json") if p.is_file()):
        name = path.relative_to(log_dir)
        if any(part.startswith(".") for part in name.parts):
            continue
        rows, times, problem = read_export(path)
        counts = Counter()
        in_this_file = Counter()
        for row in rows:
            # Logs Insights returns each event once, so a key repeated within an export
            # is a separate event; only what an earlier export also holds is a duplicate.
            key = record_key(row)
            in_this_file[key] += 1
            if in_this_file[key] <= seen[key]:
                counts["duplicates dropped"] += 1
                continue
            try:
                entry = parse_record(row, source_file=name.as_posix())
            except ValueError as e:
                counts["unreadable lookups"] += 1
                unreadable.append({"file": name.as_posix(), "line": str(e)})
                continue
            if entry is None:
                counts["other lines"] += 1
            elif entry.autocomplete:
                counts["autocomplete lookups"] += 1
                entries.append(entry)
            else:
                counts["other lookups"] += 1
        seen |= in_this_file
        lookups += counts["autocomplete lookups"] + counts["other lookups"] + counts["unreadable lookups"]
        if times:
            spans.append((min(times), max(times)))
        files.append(
            {
                "file": name.as_posix(),
                "status": "skipped" if problem else "loaded",
                "rows": len(rows),
                "autocomplete lookups": counts["autocomplete lookups"],
                "other lookups": counts["other lookups"],
                "other lines": counts["other lines"],
                "duplicates dropped": counts["duplicates dropped"],
                "unreadable lookups": counts["unreadable lookups"],
                "from": min(times, default=None),
                "to": max(times, default=None),
                "notes": problem or (what_the_limit_cut_off(times) if len(rows) == row_limit else ""),
            }
        )

    if len(unreadable) > max(5, lookups / 100):
        raise ValueError(
            f"{len(unreadable):,} of {lookups:,} lookup lines could not be read, so NameRes has "
            f"probably changed its log format. The first: {unreadable[0]['line']}"
        )
    return LoadedExports(entries, files, unreadable, merge_windows(spans))


def gaps_between(covered: list, at_least: timedelta = timedelta(hours=1)) -> list:
    """The (start, end) of each stretch between covered periods that no export covers."""
    return [(a[1], b[0]) for a, b in zip(covered, covered[1:]) if b[0] - a[1] >= at_least]
