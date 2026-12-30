import marimo

__generated_with = "0.23.13"
app = marimo.App(width="medium")


@app.cell(hide_code=True)
def title(mo):
    mo.md(r"""
    # NameRes Autocomplete Log Analysis

    Analysis of **autocomplete** (`autocomplete=True`) queries against **NameRes**
    (Name Resolver), the Solr-backed production name lookup service. The goal is to
    characterize how NameRes performs on incremental type-ahead queries, and to
    build a **benchmark** we can replay against an alternate NameRes implementation
    backed by **ElasticSearch**.

    Autocomplete is the case worth isolating. In the mixed export measured for
    [#139](https://github.com/TranslatorSRI/babel-validation/issues/139) it was ~3% of
    lookups and by far the worst-behaved: p95 Solr wait was ~2.8 s against ~43 ms for
    other lookups. It is also the most latency-sensitive mode, since a user is waiting on
    it between keystrokes. Mixing the two would make every aggregate a weighted average of
    two populations that behave nothing alike, so this notebook sets other lookups aside.

    Each log line reports two latencies: total request time (`took`) and the portion
    spent **waiting for Solr**. A typical line looks like:

    ```
    INFO:api.server:Lookup query to Solr for "neutrop" (autocomplete=True,
      highlighting=False, offset=0, limit=20, biolink_types=[''], only_prefixes=,
      exclude_prefixes=, only_taxa=None) took 22.01ms (with 21.30ms waiting for Solr)
    ```

    That is the `release-v1.5.2-with-metrics` format. NameRes v1.7.0 writes
    `only_taxa=None): took …`, and v1.7.1 on adds `, exact=None` (or
    `exact=ExactMatchMode.label`, `.synonyms` or `.any`) before the `)`.
    After v1.7.1 (NameResolution#231), the Solr figure reads `(with 21.30ms for the
    Solr round trip)`, matching `/status`'s `solr_round_trip_ms`; it is the same
    measurement. The parser reads all four. Lookups that fail log
    `FAILED QUERY (timeout|error|cancelled: <exception>): … failed after <ms>ms` instead, and
    are kept, with no Solr wait, so that total latency still counts the callers who
    waited for them.

    ## Getting the logs

    Export JSON from CloudWatch Logs Insights and put it anywhere under
    `data/log-analysis/nameres/` at the repository root, under any name. Any query that
    returns `@timestamp` and `@message` for NameRes's log lines will do, but filtering for
    autocomplete spends the 10,000 rows CloudWatch allows on the lookups analysed here:

    ```
    SOURCE "[application logs]" START=-10w END=now
    | fields @timestamp, @message, @logStream, @log
    | filter @message like /Lookup query to Solr.*autocomplete=True/
    | sort @timestamp desc
    | limit 10000
    ```

    With `sort @timestamp desc`, an export that hits the limit is still complete from its
    first row's time to its last: only earlier rows are missing. To go further back, export
    an earlier window and put that file there too. Exports may overlap.
    """)
    return


@app.cell
def imports():
    import ast
    import json
    import re
    from collections import Counter
    from dataclasses import asdict, dataclass
    from datetime import datetime, timedelta

    import altair as alt
    import marimo as mo
    import numpy as np
    import pandas as pd

    return (
        Counter,
        alt,
        asdict,
        ast,
        dataclass,
        datetime,
        json,
        mo,
        np,
        pd,
        re,
        timedelta,
    )


@app.cell
def log_path(mo):
    # Anchor every path on the notebook's own location, not the process cwd. marimo
    # inherits the cwd of whatever launched it (repo root, if started from there),
    # so cwd-relative paths silently write generated artifacts into the wrong
    # directory — past the `log-analysis/nameres/.gitignore` that exists to catch
    # them — depending on where the notebook was opened from.
    NOTEBOOK_DIR = mo.notebook_dir()

    # Exports are large, so they are not checked in: `data/` is gitignored.
    LOG_DIR = NOTEBOOK_DIR.parents[1] / "data" / "log-analysis" / "nameres"
    return LOG_DIR, NOTEBOOK_DIR


@app.cell(hide_code=True)
def load_section(mo):
    mo.md(r"""
    ## Loading the log files into a dataclass

    Each record in a JSON export wraps a single Solr `lookup` log line. We parse
    each line into a `QueryLogEntry` dataclass capturing the query, its parameters,
    and both latency measurements. Filter fields (`only_prefixes`, `exclude_prefixes`,
    `only_taxa`) are `|`-delimited in the log and normalized here into lists; an empty
    value or the literal `None` becomes an empty list (i.e. no filter).

    Every `.json` file under `data/log-analysis/nameres/` is read, and the table below says
    what was in each. A lookup that turns up in more than one export is counted once.
    """)
    return


@app.cell
def parser(ast, dataclass, datetime, json, re):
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
        # autocomplete=False lookups this notebook calls "exact": "label", "synonyms"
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

    return QueryLogEntry, SLOW_QUERY_MS, parse_record


@app.cell
def load_helpers(Counter, dataclass, datetime, json, timedelta):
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

    def merge_spans(spans: list) -> list:
        """Merge overlapping or touching (start, end) pairs into a sorted, disjoint list."""
        merged = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        return merged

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

    def load_exports(log_dir, parse_record, row_limit: int = INSIGHTS_ROW_LIMIT) -> LoadedExports:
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
        return LoadedExports(entries, files, unreadable, merge_spans(spans))

    def gaps_between(covered: list, at_least: timedelta = timedelta(hours=1)) -> list:
        """The (start, end) of each stretch between covered periods that no export covers."""
        return [(a[1], b[0]) for a, b in zip(covered, covered[1:]) if b[0] - a[1] >= at_least]

    return gaps_between, load_exports


@app.cell
def loader(LOG_DIR, gaps_between, load_exports, mo, parse_record, pd):
    loaded = load_exports(LOG_DIR, parse_record)
    entries = loaded.entries
    log_file_summary = pd.DataFrame(loaded.files)

    _warnings = []
    _skipped = sum(_f["status"] == "skipped" for _f in loaded.files)
    if _skipped:
        _warnings.append(mo.md(f"**{_skipped} file(s) were not loaded.** The table gives the reason for each."))
    if any(_f["status"] == "loaded" and _f["notes"] for _f in loaded.files):
        _warnings.append(mo.md("**Some exports reached CloudWatch's row limit.** The table says what may be missing."))
    if loaded.unreadable:
        _warnings.append(
            mo.vstack(
                [
                    mo.md(
                        f"**{len(loaded.unreadable)} lookup line(s) could not be read** and are left out. The first few:"
                    ),
                    pd.DataFrame(loaded.unreadable[:5]),
                ]
            )
        )
    _gaps = gaps_between(loaded.covered)
    if _gaps:
        _warnings.append(
            mo.vstack(
                [
                    mo.md("**No export covers these periods,** so a gap in a chart below may not be a quiet period:"),
                    pd.DataFrame(_gaps, columns=["from", "to"]),
                ]
            )
        )
    _report = [
        *([log_file_summary] if loaded.files else []),
        *[mo.callout(_warning, kind="warn") for _warning in _warnings],
    ]

    mo.stop(
        not entries,
        mo.vstack(
            [
                mo.callout(
                    mo.md(
                        f"No NameRes autocomplete lookups were found under `{LOG_DIR}`. See *Getting the logs* above."
                    ),
                    kind="danger",
                ),
                *_report,
            ]
        ),
    )
    mo.vstack(
        [mo.md(f"**{len(entries):,}** distinct autocomplete lookups from {len(loaded.files)} file(s)."), *_report]
    )
    return entries, loaded, log_file_summary


@app.cell
def query_length_buckets(np):
    # Short prefixes are the interesting case for autocomplete, so bucket finely at
    # the low end and coarsely at the top.
    QUERY_LENGTH_BINS = [0, 3, 5, 8, 12, 20, np.inf]
    QUERY_LENGTH_LABELS = ["1-3", "4-5", "6-8", "9-12", "13-20", "21+"]
    return QUERY_LENGTH_BINS, QUERY_LENGTH_LABELS


@app.cell
def dataframe(QUERY_LENGTH_BINS, QUERY_LENGTH_LABELS, asdict, entries, pd):
    # `pod_name` and `image_tag` are parsed onto every QueryLogEntry but deliberately
    # kept out of `df`. Nothing in this notebook analyses them, and `df` is the one
    # frame rendered in full — so it is the only place they reach the shared HTML
    # export (every other displayed table names its columns explicitly). They remain
    # on `entries` for a future notebook comparing NameRes versions or Solr
    # instances; rebuild from `entries` there rather than adding them back here.
    _df = pd.DataFrame([asdict(e) for e in entries]).drop(columns=["pod_name", "image_tag"])
    _df["time"] = pd.to_datetime(_df["time"])
    # NameRes logs a lookup when it finishes, so a slow one is logged after faster ones that
    # were typed later. Everything that depends on order needs when it started instead.
    _df["started_at"] = _df["time"] - pd.to_timedelta(_df["took_ms"], unit="ms")

    # Some clients send biolink_types=[''] (an empty string rather than no filter);
    # treat that as "no filter" so the filter-usage counts mean what they say.
    _df["biolink_types"] = _df["biolink_types"].apply(lambda ts: [t for t in ts if t])

    # Derived columns to make slicing the data easier.
    _df["num_biolink_types"] = _df["biolink_types"].apply(len)
    _df["has_biolink_filter"] = _df["num_biolink_types"] > 0
    _df["has_only_prefixes"] = _df["only_prefixes"].apply(len) > 0
    _df["has_exclude_prefixes"] = _df["exclude_prefixes"].apply(len) > 0
    _df["has_taxa_filter"] = _df["only_taxa"].apply(len) > 0
    # Total request time minus the Solr wait = time spent in the NameRes app itself.
    _df["app_overhead_ms"] = _df["took_ms"] - _df["solr_wait_ms"]
    _df["query_length_bucket"] = pd.cut(_df["query_length"], bins=QUERY_LENGTH_BINS, labels=QUERY_LENGTH_LABELS)

    all_lookups = _df.sort_values("started_at", kind="stable", ignore_index=True)
    return (all_lookups,)


@app.cell(hide_code=True)
def automated_header(mo):
    mo.md(r"""
    ## Automated checks

    Monitoring sends NameRes the same request over and over, and it can easily outnumber the
    people. It is always the same, usually fast, query, so it makes NameRes look faster and
    more reliable than it is for anyone typing, and it would fill the benchmark's
    observations. So a request is taken for an automated check, and left out of everything
    below, if:

    - exactly the same query was sent with the same settings at least 20 times, and
    - at least 80% of the repeats came at the same interval, give or take 5%, and no closer
      together than 10 seconds. Up to five senders on the same schedule are allowed for.

    That misses automation that keeps no fixed interval, such as a test suite that runs once a
    day at varying times. If a check fills most of an export's 10,000 rows, exclude it in the
    Logs Insights query with another `| filter @message not like /.../` line to make room for
    earlier lookups.
    """)
    return


@app.cell
def automated_helpers(pd):
    def find_automated(
        frame: pd.DataFrame, min_lookups=20, tolerance=0.05, min_share=0.8, min_seconds=10, max_senders=5
    ) -> tuple[pd.Series, pd.DataFrame]:
        """Find requests repeated at a fixed interval.

        Returns a mask over `frame` of the lookups that belong to one, and a table with a row
        per such request. The rule is described in the section header.
        """
        settings = [
            *["query", "limit", "offset", "highlighting", "exact"],
            *["biolink_types", "only_prefixes", "exclude_prefixes", "only_taxa"],
        ]
        requests = pd.Series(
            [repr(values) for values in frame[settings].itertuples(index=False, name=None)],
            index=frame.index,
            dtype=str,
        )
        is_automated = pd.Series(False, index=frame.index)
        checks = []
        for _, group in frame.groupby(requests, sort=False):
            if len(group) < min_lookups:
                continue
            times = group["started_at"].sort_values()
            # Several senders (one per pod, say) on the same schedule interleave. The gaps
            # between neighbours then vary, but with n senders every nth lookup is regular.
            for senders in range(1, max_senders + 1):
                seconds = times.diff(senders).dt.total_seconds().dropna()
                interval = seconds.median()
                regular = (seconds - interval).abs() <= tolerance * interval
                # Per sender, or every fifth lookup of a quick burst would count as spaced out.
                if interval / senders >= min_seconds and regular.mean() >= min_share:
                    is_automated[group.index] = True
                    checks.append(
                        {
                            "query": group["query"].iloc[0],
                            "limit": group["limit"].iloc[0],
                            "lookups": len(group),
                            "seconds between": round(interval, 1),
                            "median took_ms": group["took_ms"].median(),
                            "slow": int(group["slow_query"].sum()),
                            "first": times.iloc[0],
                            "last": times.iloc[-1],
                        }
                    )
                    break
        columns = ["query", "limit", "lookups", "seconds between", "median took_ms", "slow", "first", "last"]
        table = pd.DataFrame(checks, columns=columns).sort_values("lookups", ascending=False, ignore_index=True)
        return is_automated, table

    return (find_automated,)


@app.cell
def automated_control(mo):
    leave_out_automated = mo.ui.checkbox(value=True, label="Leave automated checks out of everything below")
    leave_out_automated
    return (leave_out_automated,)


@app.cell
def automated(all_lookups, find_automated, leave_out_automated, mo):
    _is_automated, automated_checks = find_automated(all_lookups)
    df = all_lookups[~_is_automated].reset_index(drop=True) if leave_out_automated.value else all_lookups
    automated_left_out = len(all_lookups) - len(df)

    _found = mo.md(
        f"**{int(_is_automated.sum()):,}** of {len(all_lookups):,} lookups ({_is_automated.mean():.0%}) came from "
        f"**{len(automated_checks)}** automated check(s), and are "
        f"{'left out of' if leave_out_automated.value else '**included in**'} everything below."
    )
    _report = [_found, *([automated_checks] if len(automated_checks) else [])]
    mo.stop(
        df.empty,
        mo.vstack([*_report, mo.callout(mo.md("That leaves no lookups to analyse."), kind="warn")]),
    )
    mo.vstack([*_report, mo.md("The lookups analysed below:"), df])
    return automated_left_out, df


@app.cell(hide_code=True)
def measures_header(mo):
    mo.md(r"""
    # Overall measures

    Headline numbers for the autocomplete traffic in the exports, then a latency
    breakdown by requested result `limit`. NameRes reports two latencies per
    request: **`took_ms`** (total request time) and **`solr_wait_ms`** (time waiting
    for Solr). Their difference is the **app overhead** spent inside the NameRes web
    layer — and for autocomplete it is negligible next to the Solr wait, which is
    the whole point: the fix has to come from the search backend.
    """)
    return


@app.cell
def overall_stats(SLOW_QUERY_MS, automated_left_out, df, loaded, mo):
    _n = len(df)
    _span = df["time"].max() - df["time"].min()
    # Only the days the exports cover, so that a gap between two exports doesn't lower the rate.
    _days_covered = sum((_end - _start).total_seconds() for _start, _end in loaded.covered) / 86400
    _reqs_per_day = _n / _days_covered if _days_covered else float("nan")

    mo.md(f"""
    - **Time range:** {df["time"].min()} → {df["time"].max()} &nbsp; ({_span})
    - **Autocomplete lookups:** {_n:,} &nbsp; (~{_reqs_per_day:,.0f} / day), leaving out {automated_left_out:,} from automated checks
    - **Unique query strings:** {df["query"].nunique():,}
    - **Slow queries (over {SLOW_QUERY_MS:.0f} ms):** {int(df["slow_query"].sum()):,} ({df["slow_query"].mean() * 100:.2f}%)
    - **Failed lookups:** {int((df["outcome"] != "ok").sum()):,} ({(df["outcome"] != "ok").mean() * 100:.2f}%), of which {int((df["outcome"] == "timeout").sum()):,} timed out. Counted in total latency below, but not in Solr wait or app overhead.
    - **Total latency:** median {df["took_ms"].median():.2f} ms, p95 {df["took_ms"].quantile(0.95):,.2f} ms, max {df["took_ms"].max():,.2f} ms
    - **Solr wait:** median {df["solr_wait_ms"].median():.2f} ms, p95 {df["solr_wait_ms"].quantile(0.95):,.2f} ms, max {df["solr_wait_ms"].max():,.2f} ms
    - **App overhead:** median {df["app_overhead_ms"].median():.2f} ms, p95 {df["app_overhead_ms"].quantile(0.95):.2f} ms &nbsp; ({df["app_overhead_ms"].sum() / df.loc[df["solr_wait_ms"].notna(), "took_ms"].sum() * 100:.1f}% of total time)
    - **Query length (chars):** median {int(df["query_length"].median())}, mean {df["query_length"].mean():.1f}, max {df["query_length"].max()}
    - **Result limits requested:** {", ".join(f"{_k}×{_v:,}" for _k, _v in df["limit"].value_counts().items())}
    - **Filters used:** biolink_types {df["has_biolink_filter"].mean() * 100:.0f}%, only_prefixes {df["has_only_prefixes"].mean() * 100:.0f}%, exclude_prefixes {df["has_exclude_prefixes"].mean() * 100:.0f}%, only_taxa {df["has_taxa_filter"].mean() * 100:.0f}%
    """)
    return


@app.cell
def latency_table(df, pd):
    def latency_summary_rows(frame: pd.DataFrame, scope: str) -> list[dict]:
        """Percentile summary for each latency metric over `frame`."""
        rows = []
        for metric in ["took_ms", "solr_wait_ms", "app_overhead_ms"]:
            s = frame[metric]
            rows.append(
                {
                    "scope": scope,
                    "metric": metric,
                    "count": len(frame),
                    "mean": round(s.mean(), 2),
                    "p50": round(s.median(), 2),
                    "p90": round(s.quantile(0.90), 2),
                    "p95": round(s.quantile(0.95), 2),
                    "p99": round(s.quantile(0.99), 2),
                    "max": round(s.max(), 2),
                }
            )
        return rows

    # Everything here is autocomplete, so the interesting splits are the requested
    # result limit and how far into the word the user has typed.
    _rows = latency_summary_rows(df, "overall")
    for _limit, _grp in df.groupby("limit"):
        _rows += latency_summary_rows(_grp, f"limit={_limit}")
    for _bucket, _grp in df.groupby("query_length_bucket", observed=True):
        _rows += latency_summary_rows(_grp, f"qlen {_bucket}")

    latency_table = pd.DataFrame(_rows)
    latency_table
    return


@app.cell(hide_code=True)
def viz_header(mo):
    mo.md(r"""
    # Visualizations

    Interactive charts characterizing autocomplete performance. Because latency is
    extremely heavy-tailed (a handful of requests take minutes while most take
    tens of milliseconds), several charts default to a log scale. Use the controls
    to switch metric and scale.
    """)
    return


@app.cell
def viz_setup(alt, mo):
    # Altair caps embedded data at 5,000 rows by default, and a single export can hold 10,000.
    alt.data_transformers.disable_max_rows()
    mo.md("_Altair row limit disabled for this session._")
    return


@app.cell
def viz_controls(mo):
    metric_choice = mo.ui.dropdown(
        options={
            "Total request (took_ms)": "took_ms",
            "Solr wait (solr_wait_ms)": "solr_wait_ms",
            "App overhead (app_overhead_ms)": "app_overhead_ms",
        },
        value="Total request (took_ms)",
        label="Latency metric",
    )
    use_log = mo.ui.checkbox(value=True, label="Log scale")
    max_ms = mo.ui.slider(
        start=50,
        stop=2000,
        step=50,
        value=500,
        label="Max ms (linear scale only)",
        show_value=True,
    )
    mo.hstack([metric_choice, use_log, max_ms], justify="start", gap=2)
    return max_ms, metric_choice, use_log


@app.cell
def latency_hist(alt, df, max_ms, metric_choice, mo, np, use_log):
    _metric = metric_choice.value

    if use_log.value:
        _d = df[df[_metric] > 0].assign(_logv=np.log10(df.loc[df[_metric] > 0, _metric]))
        _x = alt.X("_logv:Q", bin=alt.Bin(maxbins=60), title=f"log10({_metric})")
    else:
        _d = df[df[_metric] <= max_ms.value]
        _x = alt.X(f"{_metric}:Q", bin=alt.Bin(maxbins=60), title=f"{_metric} (ms)")

    _hist = (
        alt.Chart(_d[["_logv", _metric, "limit"]] if use_log.value else _d[[_metric, "limit"]])
        .mark_bar(opacity=0.75)
        .encode(
            _x,
            alt.Y("count()", title="requests", stack=None),
            alt.Color("limit:N", title="Result limit"),
            tooltip=[alt.Tooltip("count()", title="requests"), "limit:N"],
        )
        .properties(height=280, title=f"Distribution of {_metric} (autocomplete only)")
    )
    mo.ui.altair_chart(_hist)
    return


@app.cell
def box_by_qlen(QUERY_LENGTH_LABELS, alt, df):
    # Solr wait by how many characters the user has typed. Short prefixes match a
    # huge slice of the index, so this is where autocomplete is expected to hurt.
    _bq = (
        alt.Chart(df.loc[df["solr_wait_ms"] > 0, ["query_length_bucket", "solr_wait_ms"]])
        .mark_boxplot(extent=1.5)
        .encode(
            alt.X("query_length_bucket:N", title="Query length (chars)", sort=QUERY_LENGTH_LABELS),
            alt.Y("solr_wait_ms:Q", scale=alt.Scale(type="log"), title="Solr wait (ms, log)"),
            alt.Color("query_length_bucket:N", legend=None),
        )
        .properties(height=320, title="Solr wait by query length")
    )
    _bq
    return


@app.cell
def solr_by_limit(alt, df):
    # Solr wait by requested result limit. Autocomplete clients that ask for 100
    # results pay for all 100, on every keystroke.
    _bl = (
        alt.Chart(df.loc[df["solr_wait_ms"] > 0, ["limit", "solr_wait_ms"]])
        .mark_boxplot(extent=1.5)
        .encode(
            alt.X("limit:O", title="limit (requested results)"),
            alt.Y("solr_wait_ms:Q", scale=alt.Scale(type="log"), title="Solr wait (ms, log)"),
            alt.Color("limit:O", legend=None),
        )
        .properties(height=320, title="Solr wait time by result limit")
    )
    _bl
    return


@app.cell
def latency_vs_qlen(alt, df, mo):
    # Median and p95 Solr wait vs exact query length (chars), aggregated per length.
    _q = df[df["query_length"] <= 40]
    _agg = (
        _q.groupby("query_length")
        .agg(
            median_ms=("solr_wait_ms", "median"),
            p95_ms=("solr_wait_ms", lambda s: s.quantile(0.95)),
            n=("solr_wait_ms", "size"),
        )
        .reset_index()
        .melt(
            id_vars=["query_length", "n"],
            value_vars=["median_ms", "p95_ms"],
            var_name="statistic",
            value_name="solr_wait_ms",
        )
    )
    _qlen_line = (
        alt.Chart(_agg)
        .mark_line(point=True)
        .encode(
            alt.X("query_length:Q", title="Query length (chars)"),
            alt.Y("solr_wait_ms:Q", scale=alt.Scale(type="log"), title="Solr wait (ms, log)"),
            alt.Color("statistic:N", title="Statistic"),
            tooltip=["query_length", "statistic", "solr_wait_ms", "n"],
        )
        .properties(height=300, title="Solr wait vs query length (queries ≤ 40 chars)")
    )
    mo.ui.altair_chart(_qlen_line)
    return


@app.cell
def qlen_dist(alt, df):
    # Distribution of query lengths (capped at 40 chars for readability).
    _qd = (
        alt.Chart(df.loc[df["query_length"] <= 40, ["query_length"]])
        .mark_bar()
        .encode(
            alt.X("query_length:Q", bin=alt.Bin(maxbins=40), title="Query length (chars)"),
            alt.Y("count()", title="requests"),
        )
        .properties(height=280, title="Autocomplete query length distribution")
    )
    _qd
    return


@app.cell(hide_code=True)
def time_caption(mo):
    mo.md(r"""
    ### Temporal coverage

    Lookups per day. A day an export covers only partly, or not at all, looks quieter than
    it was: check it against the periods in the table of files.
    """)
    return


@app.cell
def time_chart(alt, df):
    _daily = df.set_index("time").resample("D").size().reset_index(name="lookups")
    _tc = (
        alt.Chart(_daily)
        .mark_bar()
        .encode(
            alt.X("time:T", title="Day"),
            alt.Y("lookups:Q", title="autocomplete lookups"),
            tooltip=["time:T", "lookups:Q"],
        )
        .properties(height=240, title="Autocomplete lookups per day")
    )
    _tc
    return


@app.cell(hide_code=True)
def slow_header(SLOW_QUERY_MS, mo):
    mo.md(rf"""
    # Slow queries

    A lookup counts as slow if it took more than **{SLOW_QUERY_MS:.0f} ms** in total, which is
    NameRes's own default threshold. That includes lookups that failed, since a timeout is
    the slowest of all. (NameRes's `SLOW QUERY` marker is not used: v1.7.0 and v1.7.1 don't
    write it.) These are the requests an ElasticSearch backend would most need to improve
    on, and in autocomplete they land directly in a user's typing loop. Below: how the
    slow-query rate varies by result limit and query length, and the slowest lookups.
    """)
    return


@app.cell
def slow_rate(QUERY_LENGTH_LABELS, alt, df):
    # The order has to be given: sort=None is the order the data happens to come in.
    _slow = (
        df.groupby(["limit", "query_length_bucket"], observed=True)["slow_query"]
        .agg(["mean", "size"])
        .reset_index()
        .rename(columns={"mean": "fraction_slow", "size": "n"})
    )
    _sr = (
        alt.Chart(_slow)
        .mark_bar()
        .encode(
            alt.X("limit:O", title="limit (requested results)"),
            alt.Y("fraction_slow:Q", title="fraction slow", axis=alt.Axis(format="%")),
            alt.Color("query_length_bucket:N", title="Query length", sort=QUERY_LENGTH_LABELS),
            alt.XOffset("query_length_bucket:N", sort=QUERY_LENGTH_LABELS),
            tooltip=["limit", "query_length_bucket", alt.Tooltip("fraction_slow:Q", format=".1%"), "n"],
        )
        .properties(height=300, title="Slow-query rate by result limit and query length")
    )
    _sr
    return


@app.cell
def slowest_queries(df):
    # By total time, not Solr wait, which a lookup that timed out doesn't have.
    slowest_queries = df.nlargest(25, "took_ms")[
        [
            "time",
            "query",
            "query_length",
            "limit",
            "num_biolink_types",
            "has_exclude_prefixes",
            "outcome",
            "took_ms",
            "solr_wait_ms",
        ]
    ].reset_index(drop=True)
    slowest_queries
    return


@app.cell
def chain_header(mo):
    mo.md(r"""
    # Typing chains: what were they actually looking for?

    An autocomplete log line is one keystroke's worth of a query, so `"diab"` on its
    own says little. Reconstructing the **typing chain** — `diab` → `diabe` →
    `diabet` → `diabetes type 2` — tells us what the user was reaching for, which
    prefixes were expensive on the way there, and how many round trips a single
    lookup actually costs.

    The logs carry **no session or user ID**, so chains are inferred. A lookup joins the
    most recent chain for which all of the following hold, or else starts a new one:

    1. they share the same request shape (`limit`, `biolink_types`, `only_prefixes`,
       `exclude_prefixes`, `only_taxa`) — i.e. the same client widget;
    2. its query and the chain's last one are the same, or one is a **prefix of the
       other**, case-insensitively (so both typing forward and backspacing extend a chain);
    3. they started no more than `chain_gap` apart.

    This is a heuristic, and it has two known failure modes: two users typing terms that
    start alike at the same moment, through the same widget, merge into one chain, and a
    user who pauses longer than `chain_gap` is split into two. To show how much the
    threshold matters, the figures below give the chain count at half and twice the gap.

    Two "final term" columns are produced, because they answer different questions:

    - **`final_query`** — the chronologically last query in the chain, i.e. what the
      user was left looking at.
    - **`longest_query`** — the longest query in the chain, i.e. the fullest term
      they ever typed. When a user backspaces at the end (`salisylic` → … → `salic`),
      this is the one you want.
    """)
    return


@app.cell
def chain_controls(mo):
    chain_gap = mo.ui.slider(
        start=5,
        stop=300,
        step=5,
        value=60,
        label="Max seconds between keystrokes in one chain",
        show_value=True,
    )
    chain_gap
    return (chain_gap,)


@app.cell
def chain_helpers(pd):
    def request_shape(row: pd.Series) -> tuple:
        """The parameters that identify one client widget's request shape.

        Two lookups with different shapes came from different callers (or a caller
        that changed its filters), so they never belong to the same typing chain.
        """
        return (
            row["limit"],
            tuple(row["biolink_types"]),
            tuple(row["only_prefixes"]),
            tuple(row["exclude_prefixes"]),
            tuple(row["only_taxa"]),
        )

    def assign_chains(frame: pd.DataFrame, gap: pd.Timedelta) -> pd.Series:
        """Group autocomplete lookups into inferred typing chains.

        `frame` must be sorted by `started_at`. Returns a chain ID per row, aligned to
        `frame.index`. See the section header for the joining rules and caveats.
        """
        # Every chain a later lookup could still join, oldest first, because several people
        # can be typing through the same widget at once: request shape -> [[ID, last query,
        # when that started]].
        open_chains: dict[tuple, list[list]] = {}
        chain_ids: list[int] = []
        next_id = 0
        for _, row in frame.iterrows():
            shape = request_shape(row)
            query = row["query"].casefold()
            started_at = row["started_at"]
            candidates = [c for c in open_chains.get(shape, []) if started_at - c[2] <= gap]
            chain = next((c for c in reversed(candidates) if query.startswith(c[1]) or c[1].startswith(query)), None)
            if chain is None:
                chain = [next_id, query, started_at]
                next_id += 1
            else:
                candidates.remove(chain)
                chain[1:] = [query, started_at]
            open_chains[shape] = [*candidates, chain]
            chain_ids.append(chain[0])
        return pd.Series(chain_ids, index=frame.index, name="chain_id")

    return (assign_chains,)


@app.cell
def chain_build(assign_chains, chain_gap, df, mo, pd):
    chains = df.assign(chain_id=assign_chains(df, pd.Timedelta(seconds=chain_gap.value)))
    _by_chain = chains.groupby("chain_id", sort=False)
    chains = chains.assign(
        chain_length=_by_chain["query"].transform("size"),
        position_in_chain=_by_chain.cumcount() + 1,
        final_query=_by_chain["query"].transform("last"),
        longest_query=_by_chain["query"].transform(lambda s: max(s, key=len)),
        chain_started_at=_by_chain["started_at"].transform("first"),
        chain_took_ms=_by_chain["took_ms"].transform("sum"),
        # min_count: with every lookup failed there is no Solr wait to add up, and a sum of
        # nothing is 0, which would make an outage look like an improvement.
        chain_solr_wait_ms=_by_chain["solr_wait_ms"].transform("sum", min_count=1),
    )
    _per_chain = chains.drop_duplicates("chain_id")
    _sensitivity = ", ".join(
        f"{assign_chains(df, pd.Timedelta(seconds=_seconds)).nunique():,} at {_seconds:g}s"
        for _seconds in (chain_gap.value / 2, chain_gap.value * 2)
    )

    _multi = chains[chains["chain_length"] > 1]
    mo.md(f"""
    - **Chains inferred:** {chains["chain_id"].nunique():,} from {len(chains):,} lookups
      (gap = {chain_gap.value}s; {_sensitivity})
    - **Multi-keystroke chains:** {_multi["chain_id"].nunique():,}
      ({len(_multi):,} lookups, {len(_multi) / len(chains) * 100:.0f}% of traffic)
    - **Longest chain:** {int(chains["chain_length"].max())} lookups
    - **Total time per chain:** median {_per_chain["chain_took_ms"].median():,.0f} ms, p95
      {_per_chain["chain_took_ms"].quantile(0.95):,.0f} ms
    - **Solr wait per chain:** median {_per_chain["chain_solr_wait_ms"].median():,.0f} ms, p95
      {_per_chain["chain_solr_wait_ms"].quantile(0.95):,.0f} ms, leaving out chains whose every lookup failed
    """)
    return (chains,)


@app.cell
def chain_examples(chains):
    # The longest inferred chains, rendered as the sequence the user typed. Useful
    # for eyeballing whether the heuristic is joining sensible things.
    chain_examples = (
        chains[chains["chain_length"] > 1]
        .groupby("chain_id", sort=False)
        .agg(
            started_at=("started_at", "first"),
            keystrokes=("query", "size"),
            typed=("query", lambda s: " → ".join(s)),
            final_query=("final_query", "first"),
            longest_query=("longest_query", "first"),
            limit=("limit", "first"),
            total_took_ms=("chain_took_ms", "first"),
            total_solr_wait_ms=("chain_solr_wait_ms", "first"),
        )
        .sort_values(["keystrokes", "total_took_ms"], ascending=False)
        .reset_index(drop=True)
    )
    chain_examples
    return


@app.cell
def chain_csv_header(mo):
    mo.md(r"""
    ## CSV export

    One row per autocomplete lookup, with the inferred final search term attached.
    `started_at` is when the user made the request and `time` is when NameRes logged it, on
    finishing. `chain_length` and `position_in_chain` are there to let a reader judge how
    much to trust the chain inference.

    Queries are whatever callers typed, so in `query`, `final_query` and `longest_query` one
    that starts with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading `'`.
    Otherwise a spreadsheet would run it as a formula.
    """)
    return


@app.cell
def csv_helpers():
    def spreadsheet_safe(text: str) -> str:
        """`text`, with a leading apostrophe if a spreadsheet would run it as a formula."""
        return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text

    return (spreadsheet_safe,)


@app.cell
def chain_csv_export(NOTEBOOK_DIR, chains, df, mo, spreadsheet_safe):
    OUTPUT_DIR = NOTEBOOK_DIR / "output"
    OUTPUT_DIR.mkdir(exist_ok=True)

    autocomplete_csv = chains[
        [
            "query",  # the autocomplete term as typed
            "started_at",  # when the lookup was issued
            "time",  # when NameRes logged it, on finishing
            "solr_wait_ms",  # how long NameRes waited on Solr
            "final_query",  # last query in the inferred typing chain
            "longest_query",  # longest query in the chain (survives backspacing)
            "took_ms",
            "outcome",
            "chain_id",
            "position_in_chain",
            "chain_length",
            "limit",
            "query_length",
            "slow_query",
            "source_file",
        ]
    ].copy()
    for _column in ["query", "final_query", "longest_query"]:
        autocomplete_csv[_column] = autocomplete_csv[_column].map(spreadsheet_safe)

    autocomplete_csv_path = OUTPUT_DIR / (
        f"nameres_autocomplete_terms_{df['time'].min():%Y-%m-%d}_to_{df['time'].max():%Y-%m-%d}.csv"
    )
    _csv_text = autocomplete_csv.to_csv(index=False)
    autocomplete_csv_path.write_text(_csv_text, encoding="utf-8", newline="")

    mo.vstack(
        [
            mo.md(
                f"Wrote **{len(autocomplete_csv):,}** rows to "
                f"`{autocomplete_csv_path}` ({len(_csv_text) / 1e3:.0f} kB)."
            ),
            mo.download(
                data=_csv_text.encode("utf-8"),
                filename=autocomplete_csv_path.name,
                mimetype="text/csv",
                label="Download autocomplete terms CSV",
            ),
            autocomplete_csv.head(25),
        ]
    )
    return


@app.cell(hide_code=True)
def bench_header(mo):
    mo.md(r"""
    # Benchmark export

    To compare Solr against an ElasticSearch implementation, we distill the log into
    a **replayable benchmark**: one case per unique `(query, params)` combination,
    each carrying the parameters needed to reissue the lookup plus the **observed
    Solr baseline latency**. Replaying these cases against both backends and
    comparing to `baseline_solr` gives an apples-to-apples latency comparison on
    real production autocomplete queries.

    Every case here has `autocomplete=True`; a replay harness must not drop that
    flag, since it is the whole difference between this workload and a plain lookup.
    """)
    return


@app.cell
def bench_build(df, mo, pd):
    def build_benchmark_cases(frame: pd.DataFrame) -> list[dict]:
        """Deduplicate to one case per unique (query, params) and attach the observed
        Solr baseline latency for each case."""
        _join = "|".join
        src = frame.assign(
            _bt=frame["biolink_types"].apply(_join),
            _op=frame["only_prefixes"].apply(_join),
            _ep=frame["exclude_prefixes"].apply(_join),
            _ot=frame["only_taxa"].apply(_join),
        )
        # `exact` is None for every default (non-exact) lookup; dropna=False keeps those
        # rows rather than silently dropping them from every group.
        key = ["query", "autocomplete", "highlighting", "offset", "limit", "_bt", "_op", "_ep", "_ot", "exact"]

        def _ms(value: float) -> float | None:
            # A case whose every observation failed has no Solr wait; NaN would be
            # written as a bare `NaN`, which is not valid JSON.
            return None if pd.isna(value) else round(float(value), 3)

        cases = []
        for _, g in src.groupby(key, sort=False, dropna=False):
            r0 = g.iloc[0]
            cases.append(
                {
                    "query": r0["query"],
                    "autocomplete": bool(r0["autocomplete"]),
                    "highlighting": bool(r0["highlighting"]),
                    "offset": int(r0["offset"]),
                    "limit": int(r0["limit"]),
                    "biolink_types": list(r0["biolink_types"]),
                    "only_prefixes": list(r0["only_prefixes"]),
                    "exclude_prefixes": list(r0["exclude_prefixes"]),
                    "only_taxa": list(r0["only_taxa"]),
                    # Reissue NameRes's exact-match mode as logged ("label",
                    # "synonyms" or "any"); None is the default tokenized search.
                    "exact": None if pd.isna(r0["exact"]) else str(r0["exact"]),
                    "baseline_solr": {
                        "n_observed": int(len(g)),
                        "n_failed": int((g["outcome"] != "ok").sum()),
                        "solr_wait_ms_p50": _ms(g["solr_wait_ms"].median()),
                        "solr_wait_ms_p95": _ms(g["solr_wait_ms"].quantile(0.95)),
                        "took_ms_p50": _ms(g["took_ms"].median()),
                        "ever_slow": bool(g["slow_query"].any()),
                        "first_seen": g["time"].min().isoformat(),
                        "last_seen": g["time"].max().isoformat(),
                    },
                }
            )
        return cases

    benchmark_cases = build_benchmark_cases(df)
    benchmark_df = pd.json_normalize(benchmark_cases)
    mo.vstack(
        [
            mo.md(f"**{len(benchmark_cases):,}** unique benchmark cases (from {len(df):,} log rows)."),
            benchmark_df,
        ]
    )
    return (benchmark_cases,)


@app.cell
def bench_export(
    NOTEBOOK_DIR,
    automated_left_out,
    benchmark_cases,
    df,
    json,
    log_file_summary,
    mo,
):
    BENCHMARK_DIR = NOTEBOOK_DIR / "benchmark"
    BENCHMARK_DIR.mkdir(exist_ok=True)
    # Name the export after the window the source logs actually cover, so two runs
    # over different log sets do not overwrite each other.
    benchmark_path = BENCHMARK_DIR / (
        f"nameres_autocomplete_solr_benchmark_{df['time'].min():%Y-%m-%d}_to_{df['time'].max():%Y-%m-%d}.json"
    )

    benchmark_payload = {
        "mode": "autocomplete",
        "source_logs": sorted(log_file_summary.loc[log_file_summary["status"] == "loaded", "file"]),
        "log_span": [str(df["time"].min()), str(df["time"].max())],
        "generated_from_rows": int(len(df)),
        "automated_lookups_left_out": automated_left_out,
        "num_cases": len(benchmark_cases),
        "cases": benchmark_cases,
    }
    _benchmark_json = json.dumps(benchmark_payload, indent=2)
    benchmark_path.write_text(_benchmark_json)

    mo.vstack(
        [
            mo.md(
                f"Wrote **{len(benchmark_cases):,}** benchmark cases to "
                f"`{benchmark_path}` ({len(_benchmark_json) / 1e6:.2f} MB)."
            ),
            mo.download(
                data=_benchmark_json.encode("utf-8"),
                filename=benchmark_path.name,
                mimetype="application/json",
                label="Download benchmark JSON",
            ),
        ]
    )
    return


@app.cell(hide_code=True)
def next_steps(mo):
    mo.md(r"""
    # Next steps

    This notebook characterizes **autocomplete** traffic against the **Solr**
    backend and emits both a replayable benchmark and a per-lookup CSV. To turn it
    into a Solr-vs-ElasticSearch comparison, the planned follow-up work is:

    1. **Replay harness.** Issue each benchmark case (from
       `benchmark/nameres_autocomplete_solr_benchmark_*.json`) against a live NameRes
       endpoint — once against the Solr backend, once against the ElasticSearch
       backend — recording measured latency per case. Reuse `CachedNameRes`
       (`src/babel_validation/services/nameres.py`) for the API calls.

    2. **Latency comparison.** Join the replayed ES/Solr latencies back to each
       case's `baseline_solr` to produce per-case and aggregate speedup/regression
       tables and charts. Watch the pathological cases first: short prefixes at
       `limit=100`.

    3. **Result-quality parity, not just speed.** The current benchmark compares
       latency only. A fuller benchmark should also compare the **result sets** each
       backend returns (do the top-N hits match?), so an ES speedup isn't bought at
       the cost of relevance. Autocomplete makes this sharper: the chain data says
       what the user *ended up* searching for, so we can ask whether the right answer
       was already in the top N several keystrokes earlier.

    4. **Chain-level metrics.** The typing chains are currently descriptive. The
       metric a user actually feels is the total Solr wait across a whole chain, and
       the slowest single keystroke in it — worth promoting to a headline comparison
       between backends.

    5. **Analyse the other lookups.** The loader counts them and leaves them out, for the
       reason given at the top. They deserve their own notebook, sharing this one's parser.

    6. **Extra breakdowns.** Latency by `biolink_types` filter set, by prefix/taxa
       filters, and by pod / image tag, to check for per-instance or per-version
       effects. `pod_name` and `image_tag` are parsed onto `entries` but kept off
       `df`, since `df` is rendered in full into the shared HTML export and nothing
       here analyses them — start from `entries`. Comparing NameRes releases (say
       v1.5.2 against v1.7.0) is the case that would make `image_tag` earn its
       place.
    """)
    return


if __name__ == "__main__":
    app.run()
