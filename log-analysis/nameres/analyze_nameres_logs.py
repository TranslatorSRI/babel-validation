import marimo

__generated_with = "0.26.1"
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


@app.cell
def imports():
    import json
    from dataclasses import asdict

    import altair as alt
    import marimo as mo
    import numpy as np
    import pandas as pd

    from babel_validation.tools import nameres_logs

    return (
        alt,
        asdict,
        json,
        mo,
        nameres_logs,
        np,
        pd,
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
    ## Loading the log files

    Each record in a JSON export wraps a single Solr `lookup` log line.
    `babel_validation.tools.nameres_logs` parses each into a `QueryLogEntry`, capturing the query, its parameters,
    and both latency measurements. Filter fields (`only_prefixes`, `exclude_prefixes`,
    `only_taxa`) are `|`-delimited in the log and normalized here into lists; an empty
    value or the literal `None` becomes an empty list (i.e. no filter).

    Every `.json` file under `data/log-analysis/nameres/` is read, and the table below says
    what was in each. A lookup that turns up in more than one export is counted once.
    """)


@app.cell
def loader(LOG_DIR, mo, nameres_logs, pd):
    loaded = nameres_logs.load_exports(LOG_DIR)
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
    _gaps = nameres_logs.gaps_between(loaded.covered)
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


@app.cell
def overall_stats(automated_left_out, df, loaded, mo, nameres_logs):
    _n = len(df)
    _span = df["time"].max() - df["time"].min()
    # Only the days the exports cover, so that a gap between two exports doesn't lower the rate.
    _days_covered = sum((_end - _start).total_seconds() for _start, _end in loaded.covered) / 86400
    _reqs_per_day = _n / _days_covered if _days_covered else float("nan")

    mo.md(f"""
    - **Time range:** {df["time"].min()} → {df["time"].max()} &nbsp; ({_span})
    - **Autocomplete lookups:** {_n:,} &nbsp; (~{_reqs_per_day:,.0f} / day), leaving out {automated_left_out:,} from automated checks
    - **Unique query strings:** {df["query"].nunique():,}
    - **Slow queries (over {nameres_logs.SLOW_QUERY_MS:.0f} ms):** {int(df["slow_query"].sum()):,} ({df["slow_query"].mean() * 100:.2f}%)
    - **Failed lookups:** {int((df["outcome"] != "ok").sum()):,} ({(df["outcome"] != "ok").mean() * 100:.2f}%), of which {int((df["outcome"] == "timeout").sum()):,} timed out. Counted in total latency below, but not in Solr wait or app overhead.
    - **Total latency:** median {df["took_ms"].median():.2f} ms, p95 {df["took_ms"].quantile(0.95):,.2f} ms, max {df["took_ms"].max():,.2f} ms
    - **Solr wait:** median {df["solr_wait_ms"].median():.2f} ms, p95 {df["solr_wait_ms"].quantile(0.95):,.2f} ms, max {df["solr_wait_ms"].max():,.2f} ms
    - **App overhead:** median {df["app_overhead_ms"].median():.2f} ms, p95 {df["app_overhead_ms"].quantile(0.95):.2f} ms &nbsp; ({df["app_overhead_ms"].sum() / df.loc[df["solr_wait_ms"].notna(), "took_ms"].sum() * 100:.1f}% of total time)
    - **Query length (chars):** median {int(df["query_length"].median())}, mean {df["query_length"].mean():.1f}, max {df["query_length"].max()}
    - **Result limits requested:** {", ".join(f"{_k}×{_v:,}" for _k, _v in df["limit"].value_counts().items())}
    - **Filters used:** biolink_types {df["has_biolink_filter"].mean() * 100:.0f}%, only_prefixes {df["has_only_prefixes"].mean() * 100:.0f}%, exclude_prefixes {df["has_exclude_prefixes"].mean() * 100:.0f}%, only_taxa {df["has_taxa_filter"].mean() * 100:.0f}%
    """)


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


@app.cell(hide_code=True)
def viz_header(mo):
    mo.md(r"""
    # Visualizations

    Interactive charts characterizing autocomplete performance. Because latency is
    extremely heavy-tailed (a handful of requests take minutes while most take
    tens of milliseconds), several charts default to a log scale. Use the controls
    to switch metric and scale.
    """)


@app.cell
def viz_setup(alt, mo):
    # Altair caps embedded data at 5,000 rows by default, and a single export can hold 10,000.
    alt.data_transformers.disable_max_rows()
    mo.md("_Altair row limit disabled for this session._")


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


@app.cell(hide_code=True)
def time_caption(mo):
    mo.md(r"""
    ### Temporal coverage

    Lookups per day. A day an export covers only partly, or not at all, looks quieter than
    it was: check it against the periods in the table of files.
    """)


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


@app.cell(hide_code=True)
def slow_header(mo, nameres_logs):
    mo.md(rf"""
    # Slow queries

    A lookup counts as slow if it took more than **{nameres_logs.SLOW_QUERY_MS:.0f} ms** in total, which is
    NameRes's own default threshold. That includes lookups that failed, since a timeout is
    the slowest of all. (NameRes's `SLOW QUERY` marker is not used: v1.7.0 and v1.7.1 don't
    write it.) These are the requests an ElasticSearch backend would most need to improve
    on, and in autocomplete they land directly in a user's typing loop. Below: how the
    slow-query rate varies by result limit and query length, and the slowest lookups.
    """)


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


@app.function
def spreadsheet_safe(text: str) -> str:
    """`text`, with a leading apostrophe if a spreadsheet would run it as a formula."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


@app.cell
def chain_csv_export(NOTEBOOK_DIR, chains, df, mo):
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


if __name__ == "__main__":
    app.run()
