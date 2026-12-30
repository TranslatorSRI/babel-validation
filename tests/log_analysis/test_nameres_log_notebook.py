"""Unit tests for the pure helpers inside the NameRes log-analysis marimo notebook.

The notebook (`log-analysis/nameres/analyze_nameres_logs.py`) is a marimo app, not
an importable module: its directory name contains a hyphen and its cells are
`@app.cell` functions rather than module-level defs. So we load it by path and
pull the helpers out with `Cell.run()`, which resolves a cell's ancestors for us.

Only cells with *no* data dependency are run here. `parser`, `load_helpers` and
`chain_helpers` exist as separate cells precisely so this is possible: the log
exports they operate on are large and deliberately not checked in, so any test
that had to run `loader` could not run in CI.
"""

import importlib.util
import json
import shutil
import sys
import time
import types
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

# Without this the only pytest job in CI (`pytest -m unit`) deselects the whole
# file, and it looks like passing coverage while testing nothing.
pytestmark = pytest.mark.unit

NOTEBOOK = Path(__file__).parents[2] / "log-analysis" / "nameres" / "analyze_nameres_logs.py"


def _load_notebook(path):
    spec = importlib.util.spec_from_file_location("analyze_nameres_logs_under_test", path)
    module = importlib.util.module_from_spec(spec)
    # marimo's dataclass machinery resolves annotations against sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def notebook(tmp_path_factory):
    """The notebook, copied to where it has no logs to find.

    marimo works out anything a test doesn't pass to a cell by running the cells before it,
    the loader included. From its real place the notebook would then read whatever exports
    the developer has, so a test could pass there and fail in CI, which has none.
    """
    copy = tmp_path_factory.mktemp("repo") / "log-analysis" / "nameres" / NOTEBOOK.name
    copy.parent.mkdir(parents=True)
    shutil.copy(NOTEBOOK, copy)
    return _load_notebook(copy)


@pytest.fixture(scope="module")
def parser(notebook):
    _output, defs = notebook.parser.run()
    return defs


@pytest.fixture(scope="module")
def chain_helpers(notebook):
    _output, defs = notebook.chain_helpers.run()
    return defs


def _record(log_line, timestamp="2026-09-01 19:03:34.522"):
    return {
        "@timestamp": timestamp,
        "@message": {
            "log": log_line,
            "kubernetes": {
                "pod_name": "name-lookup-web-server-dep-1",
                "container_image": "example.dkr.ecr.amazonaws.com/name-lookup:v1.5.2",
            },
        },
    }


LOOKUP_LINE = (
    'INFO:api.server:Lookup query to Solr for "autism" (autocomplete=True, '
    "highlighting=False, offset=0, limit=100, "
    "biolink_types=['DiseaseOrPhenotypicFeature'], only_prefixes=MONDO|HP, "
    "exclude_prefixes=None, only_taxa=None) took 30.20ms "
    "(with 27.75ms waiting for Solr)"
)


# --- parse_record -----------------------------------------------------------


def test_parse_record_reads_every_field(parser):
    entry = parser["parse_record"](_record(LOOKUP_LINE), source_file="export.json")

    assert entry.query == "autism"
    assert entry.query_length == 6
    assert entry.autocomplete is True
    assert entry.highlighting is False
    assert entry.offset == 0
    assert entry.limit == 100
    assert entry.biolink_types == ["DiseaseOrPhenotypicFeature"]
    # '|'-delimited filter fields become lists; the literal 'None' becomes [].
    assert entry.only_prefixes == ["MONDO", "HP"]
    assert entry.exclude_prefixes == []
    assert entry.only_taxa == []
    assert entry.took_ms == pytest.approx(30.20)
    assert entry.solr_wait_ms == pytest.approx(27.75)
    assert entry.slow_query is False
    assert entry.pod_name == "name-lookup-web-server-dep-1"
    assert entry.image_tag == "v1.5.2"
    assert entry.source_file == "export.json"
    assert entry.time == datetime(2026, 9, 1, 19, 3, 34, 522000)


@pytest.mark.parametrize("took, slow", [("499.99", False), ("500.00", False), ("500.01", True)])
@pytest.mark.parametrize("prefix", ["INFO:api.server:", "WARNING:api.server:SLOW QUERY: "])
def test_a_lookup_is_slow_by_its_time_not_by_a_log_marker(parser, took, slow, prefix):
    """NameRes v1.7.0 and v1.7.1 never write "SLOW QUERY", so reading the marker reports
    that nothing was slow there, whatever the latency was."""
    line = LOOKUP_LINE.replace("INFO:api.server:", prefix).replace("took 30.20ms", f"took {took}ms")
    assert parser["parse_record"](_record(line)).slow_query is slow


@pytest.mark.parametrize("query", ["β-catenin", 'the "big" one', "back\\slash", "tab\there", "日本語", "👍"])
def test_parse_record_decodes_the_query_as_the_user_typed_it(parser, query):
    """NameRes logs the query with json.dumps(), so β is logged as \\u03b2."""
    line = LOOKUP_LINE.replace('"autism"', json.dumps(query))
    entry = parser["parse_record"](_record(line))
    assert entry.query == query
    assert entry.query_length == len(query)


def test_parse_record_replaces_half_a_surrogate_pair(parser):
    """It can't be written to the CSV as UTF-8, so one such query would stop the export."""
    entry = parser["parse_record"](_record(LOOKUP_LINE.replace('"autism"', '"a\\ud83d"')))
    assert entry.query == "a?"


def test_parse_record_reads_null_for_every_optional_field(parser):
    """/bulk-lookup accepts null for each of these, and NameRes logs it as None."""
    line = (
        'INFO:api.server:Lookup query to Solr for "asthma" (autocomplete=True, highlighting=None, offset=None, '
        "limit=None, biolink_types=None, only_prefixes=None, exclude_prefixes=None, only_taxa=None, exact=None): "
        "took 30.20ms (with 27.75ms waiting for Solr)"
    )
    entry = parser["parse_record"](_record(line))
    assert entry.autocomplete is True
    assert entry.highlighting is False
    assert (entry.offset, entry.limit) == (0, 10)
    assert entry.biolink_types == []


def test_a_null_autocomplete_is_not_an_autocomplete_lookup(parser):
    line = LOOKUP_LINE.replace("autocomplete=True", "autocomplete=None")
    assert parser["parse_record"](_record(line)).autocomplete is False


def test_biolink_types_may_hold_brackets_and_field_names(parser):
    types = ["a], only_prefixes=X", "it's"]
    line = LOOKUP_LINE.replace("['DiseaseOrPhenotypicFeature']", repr(types))
    entry = parser["parse_record"](_record(line))
    assert entry.biolink_types == types
    assert entry.only_prefixes == ["MONDO", "HP"]


def test_a_filter_that_imitates_the_exact_field_is_still_only_taxa(parser):
    line = _V171_LINE.replace("only_taxa=None", "only_taxa=a, exact=b")
    entry = parser["parse_record"](_record(line))
    assert entry.only_taxa == ["a, exact=b"]
    assert entry.exact is None


def test_a_filter_that_imitates_the_end_of_the_line_does_not_end_it(parser):
    line = LOOKUP_LINE.replace("only_taxa=None", "only_taxa=x) took 1.00ms (with 1.00ms waiting for Solr)")
    assert parser["parse_record"](_record(line)).took_ms == pytest.approx(30.20)


def test_a_lookup_line_quoted_inside_another_log_line_is_not_a_lookup(parser):
    """NameRes logs a bulk request's strings, so a caller can put a whole lookup line in one."""
    line = f"INFO:api.server:Bulk lookup query for 1 strings (strings=[{LOOKUP_LINE!r}]): took 5.00ms"
    assert parser["parse_record"](_record(line)) is None


@pytest.mark.parametrize("message", [None, 5, [], {}, {"log": None}, {"kubernetes": {}}, "{not json"])
def test_parse_record_ignores_a_message_with_no_log_line(parser, message):
    assert parser["parse_record"]({"@timestamp": "2026-09-01 19:03:34.522", "@message": message}) is None


def test_parse_record_reads_a_message_that_is_plain_text_or_encoded_json(parser):
    record = _record(LOOKUP_LINE)
    as_json = {**record, "@message": json.dumps(record["@message"])}
    as_text = {**record, "@message": LOOKUP_LINE}
    assert parser["parse_record"](as_json) == parser["parse_record"](record)
    assert parser["parse_record"](as_text).query == "autism"


def test_an_unreadable_line_is_shortened_and_escaped_in_the_error(parser):
    line = LOOKUP_LINE.replace("took", "\x1b[31m" + "x" * 5000)
    with pytest.raises(ValueError) as excinfo:
        parser["parse_record"](_record(line))
    assert "\x1b" not in str(excinfo.value)
    assert len(str(excinfo.value)) < 1000


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(
            LOOKUP_LINE.replace(
                "autism",
                '\\" (autocomplete=True, highlighting=True, offset=0, limit=1, biolink_types=[], '
                "only_prefixes=, exclude_prefixes=, only_taxa=" * 2000,
            ).replace("only_taxa=None)", "only_taxa=a, exact=b)"),
            id="repeated-fields-in-the-query",
        ),
        pytest.param(LOOKUP_LINE.replace("only_taxa=None", "only_taxa=" + ") took 1" * 40_000), id="repeated-endings"),
        pytest.param(LOOKUP_LINE.replace("['Disease", "[" + "'a', " * 60_000 + "x['Disease"), id="broken-types"),
        pytest.param(LOOKUP_LINE.replace("autism", "\\\\" * 100_000 + "\\"), id="unterminated-query"),
    ],
)
def test_a_crafted_line_cannot_stall_the_parser(parser, line):
    """These took hours when the pattern chained `.*?` groups over the caller's text."""
    started = time.perf_counter()
    try:
        parser["parse_record"](_record(line))
    except ValueError:
        pass
    assert time.perf_counter() - started < 2


def test_parse_record_ignores_non_lookup_lines(parser):
    assert parser["parse_record"](_record("INFO:api.server:Starting up")) is None


def test_parse_record_rejects_a_lookup_line_it_cannot_parse(parser):
    """A recognized-but-unparseable line must fail loudly.

    Returning None here would silently drop real traffic from every statistic,
    which looks identical to that traffic not existing.
    """
    truncated = 'INFO:api.server:Lookup query to Solr for "autism" (autocomplete=True'
    with pytest.raises(ValueError, match="Unparseable NameRes lookup line"):
        parser["parse_record"](_record(truncated))


# The same lookup as LOOKUP_LINE (the release-v1.5.2-with-metrics format), as later
# NameRes versions log it. NameResolution#231 adds the SLOW QUERY and FAILED QUERY
# variants of the v1.7.1 format.
_V170_LINE = LOOKUP_LINE.replace("only_taxa=None) took", "only_taxa=None): took")
# `exact` is logged as NameRes formats its ExactMatchMode enum: None, or
# ExactMatchMode.<mode>. These are copied from what NameRes writes, not from its docs.
_V171_LINE = LOOKUP_LINE.replace("only_taxa=None) took", "only_taxa=None, exact=None): took")
_V171_EXACT_LINE = _V171_LINE.replace("exact=None", "exact=ExactMatchMode.label")
# After v1.7.1 (NameResolution#231) the Solr figure is worded as /status names it.
_ROUND_TRIP_LINE = _V171_LINE.replace("waiting for Solr", "for the Solr round trip")
_FAILED_PREFIX = LOOKUP_LINE.split(" took ")[0].replace(
    "INFO:api.server:Lookup", "WARNING:api.server:FAILED QUERY (timeout: ReadTimeout): Lookup"
)
FAILED_TIMEOUT_LINE = _FAILED_PREFIX.replace("only_taxa=None)", "only_taxa=None, exact=None)") + (
    ": failed after 30001.23ms"
)


@pytest.mark.parametrize(
    "line, exact",
    [
        pytest.param(LOOKUP_LINE, None, id="v1.5.2-with-metrics"),
        pytest.param(_V170_LINE, None, id="v1.7.0"),
        pytest.param(_V171_LINE, None, id="v1.7.1"),
        pytest.param(_V171_EXACT_LINE, "label", id="v1.7.1-exact-label"),
        pytest.param(
            _V171_LINE.replace("exact=None", "exact=ExactMatchMode.synonyms"), "synonyms", id="v1.7.1-exact-synonyms"
        ),
        pytest.param(_V171_LINE.replace("exact=None", "exact=ExactMatchMode.any"), "any", id="v1.7.1-exact-any"),
        pytest.param(_ROUND_TRIP_LINE, None, id="after-v1.7.1-round-trip"),
    ],
)
def test_parse_record_reads_each_nameres_versions_format(parser, line, exact):
    entry = parser["parse_record"](_record(line))
    assert entry.query == "autism"
    # The last filter field must not swallow the `exact=` that follows it.
    assert entry.only_taxa == []
    assert entry.exact == exact
    assert entry.took_ms == pytest.approx(30.20)
    assert entry.solr_wait_ms == pytest.approx(27.75)
    assert entry.outcome == "ok"
    assert entry.error_type == ""


@pytest.mark.parametrize(
    "outcome, error_type",
    # "cancelled" is from after v1.7.1 (NameResolution#231).
    [("timeout", "ReadTimeout"), ("error", "ConnectError"), ("cancelled", "CancelledError")],
)
def test_parse_record_keeps_failed_lookups(parser, outcome, error_type):
    """A failed lookup is kept, timed, and has no Solr wait.

    Dropping it would leave the slowest requests of all -- the timeouts -- out of
    total latency, so a window where Solr was timing out would look its healthiest.
    """
    line = FAILED_TIMEOUT_LINE.replace("(timeout: ReadTimeout)", f"({outcome}: {error_type})")
    entry = parser["parse_record"](_record(line))
    assert entry.query == "autism"
    assert entry.exact is None
    assert entry.outcome == outcome
    assert entry.error_type == error_type
    assert entry.took_ms == pytest.approx(30001.23)
    assert entry.solr_wait_ms != entry.solr_wait_ms  # NaN, so pandas skips it
    assert entry.slow_query is True  # 30 s: the slowest lookups of all are the timeouts


def test_parse_record_keeps_only_taxa_apart_from_exact(parser):
    """A taxon filter followed by `exact=` is two fields. While the parser expected
    `exact=True|False`, which NameRes never logged, only_taxa read as
    ['NCBITaxon:9606, exact=None']."""
    line = _V171_LINE.replace("only_taxa=None, exact=None", "only_taxa=NCBITaxon:9606, exact=None")
    entry = parser["parse_record"](_record(line))
    assert entry.only_taxa == ["NCBITaxon:9606"]
    assert entry.exact is None


def test_parse_record_rejects_an_exact_value_it_does_not_know(parser):
    """A new exact mode must fail loudly, not be folded into only_taxa."""
    line = _V171_LINE.replace("exact=None", "exact=ExactMatchMode.prefix")
    with pytest.raises(ValueError, match="Unparseable NameRes lookup line"):
        parser["parse_record"](_record(line))


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(FAILED_TIMEOUT_LINE.replace("failed after", "took"), id="failed-prefix-without-failed-after"),
        pytest.param(
            _V171_LINE.replace("took 30.20ms (with 27.75ms waiting for Solr)", "failed after 30.20ms"),
            id="failed-after-without-failed-prefix",
        ),
    ],
)
def test_parse_record_rejects_a_half_failed_line(parser, line):
    with pytest.raises(ValueError, match="Unparseable NameRes lookup line"):
        parser["parse_record"](_record(line))


def _entries_frame(notebook, parser, lines):
    """The notebook's own frame of every lookup, built from (log line, second it was logged)."""
    entries = [
        parser["parse_record"](_record(line, timestamp=str(pd.Timestamp("2026-09-01 12:00") + pd.Timedelta(seconds=s))))
        for line, s in lines
    ]
    _output, defs = notebook.dataframe.run(entries=entries)
    return defs["all_lookups"]


def test_lookups_are_ordered_by_when_they_started(notebook, parser, chain_helpers):
    """NameRes logs a lookup when it finishes, so a slow short prefix is logged after the
    longer ones typed next. In log order, this user would have ended up at "dia"."""
    lines = [
        (_lookup("diab").replace("took 30.20ms", "took 300.00ms"), 6.3),
        (_lookup("diabetes").replace("took 30.20ms", "took 50.00ms"), 8.05),
        (_lookup("dia").replace("took 30.20ms", "took 5000.00ms"), 10),
    ]
    df = _entries_frame(notebook, parser, lines)
    assert list(df["query"]) == ["dia", "diab", "diabetes"]
    assert df["started_at"][0] == pd.Timestamp("2026-09-01 12:00:05")


def test_a_chain_whose_lookups_all_failed_has_no_solr_wait(notebook, parser, chain_helpers):
    """Not a wait of 0 ms, which would make an outage look like an improvement."""
    df = _entries_frame(notebook, parser, [(FAILED_TIMEOUT_LINE, 40), (_lookup("aspirin"), 50)])
    gap = types.SimpleNamespace(value=60)
    _output, defs = notebook.chain_build.run(df=df, chain_gap=gap)
    chains = defs["chains"].set_index("query")
    assert pd.isna(chains.loc["autism", "chain_solr_wait_ms"])
    assert chains.loc["autism", "chain_took_ms"] == pytest.approx(30001.23)
    assert chains.loc["aspirin", "chain_solr_wait_ms"] == pytest.approx(27.75)


@pytest.mark.parametrize("cell", ["box_by_qlen", "slow_rate"])
def test_charts_show_query_lengths_shortest_first(notebook, parser, cell):
    df = _entries_frame(notebook, parser, [(_lookup("x" * n), i) for i, n in enumerate([25, 2, 15, 7, 4])])
    chart, _defs = getattr(notebook, cell).run(df=df)
    sorts = [
        channel["sort"]
        for channel in chart.to_dict()["encoding"].values()
        if isinstance(channel, dict) and channel.get("field") == "query_length_bucket" and "sort" in channel
    ]
    assert sorts, "no channel says how to order the lengths"
    assert all(sort == ["1-3", "4-5", "6-8", "9-12", "13-20", "21+"] for sort in sorts)


def test_the_slowest_lookups_include_the_ones_that_timed_out(notebook, parser):
    df = _entries_frame(notebook, parser, [(_lookup("aspirin"), 1), (FAILED_TIMEOUT_LINE, 40)])
    slowest, _defs = notebook.slowest_queries.run(df=df)
    assert list(slowest["query"]) == ["autism", "aspirin"]
    assert list(slowest["outcome"]) == ["timeout", "ok"]


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r"])
def test_the_csv_does_not_hold_a_query_a_spreadsheet_would_run(notebook, start):
    _output, defs = notebook.csv_helpers.run()
    assert defs["spreadsheet_safe"](f"{start}1+1") == f"'{start}1+1"


@pytest.mark.parametrize("query", ["", "aspirin", "β-catenin", "'quoted'", "a=b"])
def test_the_csv_leaves_other_queries_alone(notebook, query):
    _output, defs = notebook.csv_helpers.run()
    assert defs["spreadsheet_safe"](query) == query


def test_benchmark_export_handles_failed_and_exact_lookups(notebook, parser):
    """A case whose every observation failed must still serialize as valid JSON, and
    NameRes's exact flag must reach the case so a replay reissues it."""
    parse = parser["parse_record"]
    entries = [
        parse(_record(FAILED_TIMEOUT_LINE)),
        parse(_record(_V171_EXACT_LINE)),
        parse(_record(LOOKUP_LINE)),
    ]
    from dataclasses import asdict

    frame = pd.DataFrame([asdict(e) for e in entries])
    frame["time"] = pd.to_datetime(frame["time"])
    _output, defs = notebook.bench_build.run(df=frame)
    cases = defs["benchmark_cases"]

    # `exact=None` and "not logged" are the same request (the default search), so the
    # failed lookup and the old-format one are one case; the exact one is another.
    assert sorted(str(case["exact"]) for case in cases) == ["None", "label"]
    default = next(case for case in cases if case["exact"] is None)
    assert default["baseline_solr"]["n_observed"] == 2
    assert default["baseline_solr"]["n_failed"] == 1
    json.dumps(cases, allow_nan=False)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("MONDO|HP", ["MONDO", "HP"]),
        ("None", []),
        ("", []),
        ("  ", []),
        ("MONDO", ["MONDO"]),
        ("MONDO||HP", ["MONDO", "HP"]),
    ],
)
def test_parse_filter_list_normalizes_empty_filters(notebook, raw, expected):
    line = LOOKUP_LINE.replace("only_prefixes=MONDO|HP", f"only_prefixes={raw}")
    _output, defs = notebook.parser.run()
    assert defs["parse_record"](_record(line)).only_prefixes == expected


# --- load_exports -------------------------------------------------------------


def _lookup(query="autism", autocomplete=True):
    return LOOKUP_LINE.replace('"autism"', json.dumps(query)).replace(
        "autocomplete=True", f"autocomplete={autocomplete}"
    )


def _row(second, line=None, pod="pod-a", logged_at=None):
    """One exported row, `second` seconds into the day."""
    timestamp = f"2026-09-01 00:{second // 60:02}:{second % 60:02}.000"
    record = _record(line or _lookup(), timestamp=timestamp)
    record["@message"]["kubernetes"]["pod_name"] = pod
    record["@message"]["time"] = logged_at or f"{timestamp.replace(' ', 'T')}000000Z"
    return record


@pytest.fixture
def load(notebook, parser, tmp_path):
    """Write each {file name: rows or raw text} to a directory and load it."""
    _output, defs = notebook.load_helpers.run()

    def _load(files):
        for name, content in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content if isinstance(content, str) else json.dumps(content))
        return defs["load_exports"](tmp_path, parser["parse_record"])

    return _load


def test_loads_every_json_file_whatever_its_name(load):
    loaded = load({"log-analytics-results.json": [_row(1)], "older/b.json": [_row(2)], "notes.txt": "hello"})
    assert [f["file"] for f in loaded.files] == ["log-analytics-results.json", "older/b.json"]
    assert [f["status"] for f in loaded.files] == ["loaded", "loaded"]
    assert [e.source_file for e in loaded.entries] == ["log-analytics-results.json", "older/b.json"]


def test_keeps_autocomplete_lookups_and_counts_the_rest(load):
    rows = [_row(1), _row(2, _lookup(autocomplete=False)), _row(3, "INFO:api.server:Starting up")]
    loaded = load({"mixed.json": rows})
    assert len(loaded.entries) == 1
    (summary,) = loaded.files
    assert (summary["rows"], summary["autocomplete lookups"]) == (3, 1)
    assert (summary["other lookups"], summary["other lines"]) == (1, 1)


def test_a_row_in_two_exports_is_counted_once(load):
    loaded = load({"a.json": [_row(1), _row(2)], "b.json": [_row(2), _row(3)]})
    assert [e.time.second for e in loaded.entries] == [1, 2, 3]
    assert [f["duplicates dropped"] for f in loaded.files] == [0, 1]


def test_an_export_repeats_a_row_only_if_nameres_logged_it_twice(load):
    """Logs Insights returns each log event once, so identical rows in one export are two
    lookups. A second export holding both has nothing new; one holding three has one."""
    twin = _row(1)
    loaded = load({"a.json": [twin, twin], "b.json": [twin, twin, twin]})
    assert len(loaded.entries) == 3
    assert [f["duplicates dropped"] for f in loaded.files] == [0, 2]


@pytest.mark.parametrize("other", [_row(1, pod="pod-b"), _row(1, logged_at="2026-09-01T00:00:01.000000001Z")])
def test_the_same_line_from_another_pod_or_moment_is_another_lookup(load, other):
    assert len(load({"a.json": [_row(1)], "b.json": [other]}).entries) == 2


def test_duplicates_are_found_when_the_exports_selected_different_fields(load):
    with_stream = {**_row(1), "@logStream": "stream-1", "@log": "group"}
    assert len(load({"a.json": [_row(1)], "b.json": [with_stream]}).entries) == 1


@pytest.mark.parametrize(
    "content, reason",
    [
        ("{not json", "not valid JSON"),
        ("[" * 200_000, "not valid JSON"),
        ("[]", "no rows"),
        ('{"a": 1}', "not a Logs Insights export"),
        ('[{"@message": "x"}]', "not a Logs Insights export"),
        ('[{"@timestamp": "yesterday", "@message": "x"}]', "not a Logs Insights export"),
    ],
)
def test_a_file_that_is_not_an_export_is_listed_and_the_rest_load(load, content, reason):
    loaded = load({"a.json": content, "b.json": [_row(1)]})
    assert [f["status"] for f in loaded.files] == ["skipped", "loaded"]
    assert reason in loaded.files[0]["notes"]
    assert len(loaded.entries) == 1


@pytest.mark.parametrize(
    "seconds, cut_off",
    [
        (range(3, 0, -1), "before 2026-09-01 00:00:01"),
        (range(1, 4), "after 2026-09-01 00:00:03"),
        ([2, 1, 3], "anywhere"),
    ],
)
def test_an_export_at_the_row_limit_says_what_it_may_be_missing(notebook, parser, tmp_path, seconds, cut_off):
    _output, defs = notebook.load_helpers.run()
    (tmp_path / "a.json").write_text(json.dumps([_row(n) for n in seconds]))
    load_exports, parse = defs["load_exports"], parser["parse_record"]
    assert cut_off in load_exports(tmp_path, parse, row_limit=3).files[0]["notes"]
    assert load_exports(tmp_path, parse, row_limit=4).files[0]["notes"] == ""


def test_reports_what_the_exports_cover_together(load):
    loaded = load(
        {
            "a.json": [_row(0), _row(60)],
            "b.json": [_row(30), _row(90)],
            "c.json": [_row(600), _row(660)],
            "d.json": "[]",
        }
    )
    midnight = datetime(2026, 9, 1)
    assert loaded.covered == [
        (midnight, midnight + timedelta(seconds=90)),
        (midnight + timedelta(seconds=600), midnight + timedelta(seconds=660)),
    ]


def test_a_few_unreadable_lines_are_reported_not_fatal(load):
    broken = _lookup().replace("offset=0", "offset=zero")
    loaded = load({"a.json": [_row(1), _row(2, broken)]})
    assert len(loaded.entries) == 1
    assert loaded.files[0]["unreadable lookups"] == 1
    assert "offset=zero" in loaded.unreadable[0]["line"]


def test_many_unreadable_lines_stop_the_load(load):
    """That many means NameRes has changed its log format, and leaving them out would make
    the new version's traffic look as if it never happened."""
    broken = _lookup().replace("offset=0", "offset=zero")
    with pytest.raises(ValueError, match="6 of 106 lookup lines"):
        load({"a.json": [_row(n) for n in range(100)] + [_row(n, broken) for n in range(100, 106)]})


# --- find_automated -----------------------------------------------------------


SHAPE = {
    "limit": 100,
    "biolink_types": [],
    "only_prefixes": [],
    "exclude_prefixes": [],
    "only_taxa": [],
}


@pytest.fixture(scope="module")
def find_automated(notebook):
    _output, defs = notebook.automated_helpers.run()
    return defs["find_automated"]


def _requests(times, query="probe", **overrides):
    fields = {"highlighting": False, "offset": 0, "exact": None, "took_ms": 10.0, "slow_query": False}
    t0 = pd.Timestamp("2026-09-01")
    return [{"query": query, "started_at": t0 + pd.Timedelta(seconds=t), **SHAPE, **fields, **overrides} for t in times]


def _lookups(*groups):
    return pd.DataFrame([row for group in groups for row in group]).sort_values("started_at", ignore_index=True)


# Gaps of 5 to 1,150 seconds with no pattern to them, as when many people search for one term.
_IRREGULAR = [
    0,
    40,
    700,
    705,
    1500,
    2650,
    2700,
    3400,
    3410,
    4200,
    5000,
    5080,
    6100,
    6800,
    6815,
    7900,
    8300,
    9000,
    9600,
    9640,
]
_IRREGULAR += [10600, 10700, 11300, 12100, 12130, 13000]


def test_a_request_repeated_at_a_fixed_interval_is_automated(find_automated):
    df = _lookups(_requests([i * 305 + i % 3 for i in range(40)]), _requests(_IRREGULAR, query="autism"))
    is_automated, checks = find_automated(df)
    assert set(df.loc[is_automated, "query"]) == {"probe"}
    assert is_automated.sum() == 40
    (check,) = checks.to_dict("records")
    assert (check["query"], check["lookups"]) == ("probe", 40)
    assert check["seconds between"] == pytest.approx(305, abs=2)


def test_a_check_is_found_through_a_gap_in_the_logs_and_a_person_sending_the_same(find_automated):
    times = [i * 305 for i in range(60) if not 20 <= i < 30] + [1000, 9000]
    is_automated, _checks = find_automated(_lookups(_requests(times)))
    assert is_automated.all()


def test_two_checks_sending_the_same_request_are_found(find_automated):
    times = [i * 300 for i in range(30)] + [i * 300 + 70 for i in range(30)]
    is_automated, checks = find_automated(_lookups(_requests(times)))
    assert is_automated.all()
    assert round(checks["seconds between"][0]) == 300


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param(_requests(_IRREGULAR), id="a popular term"),
        pytest.param(_requests([i * 305 for i in range(10)]), id="too few to tell"),
        pytest.param(_requests([0] * 30), id="all at once"),
        pytest.param(_requests([i * 2 for i in range(30)]), id="seconds apart"),
    ],
)
def test_other_repeated_requests_are_kept(find_automated, rows):
    is_automated, checks = find_automated(_lookups(rows))
    assert not is_automated.any()
    assert checks.empty


def test_the_same_query_with_other_settings_is_judged_separately(find_automated):
    df = _lookups(_requests([i * 305 for i in range(30)]), _requests([500, 900], limit=20))
    is_automated, _checks = find_automated(df)
    assert set(df.loc[~is_automated, "limit"]) == {20}


def test_automated_lookups_are_left_out_unless_asked_for(notebook, find_automated):
    all_lookups = _lookups(_requests([i * 305 for i in range(30)]), _requests([500], query="autism"))
    for leave_out, expected in [(True, 1), (False, 31)]:
        _output, defs = notebook.automated.run(
            all_lookups=all_lookups, leave_out_automated=types.SimpleNamespace(value=leave_out)
        )
        assert len(defs["df"]) == expected
        assert defs["automated_left_out"] == 31 - expected


# --- assign_chains ----------------------------------------------------------


def _frame(rows):
    """Build a lookup frame in the order typed, from (query, seconds-from-t0[, overrides])."""
    t0 = pd.Timestamp("2026-09-01 12:00:00")
    built = [
        {"query": q, "started_at": t0 + pd.Timedelta(seconds=offset), **SHAPE, **extra}
        for q, offset, *rest in rows
        for extra in [rest[0] if rest else {}]
    ]
    # An empty list would give a frame with no columns at all, so name them.
    columns = ["query", "started_at", *SHAPE]
    return pd.DataFrame(built, columns=columns).sort_values("started_at")


def test_a_typed_prefix_run_forms_one_chain(chain_helpers):
    frame = _frame([("diab", 0), ("diabe", 2), ("diabet", 4), ("diabetes type 2", 6)])
    ids = chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=60))
    assert ids.nunique() == 1


def test_backspacing_stays_in_the_same_chain(chain_helpers):
    frame = _frame([("salisylic", 0), ("salisyli", 1), ("salisyl", 2), ("salis", 3)])
    ids = chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=60))
    assert ids.nunique() == 1


def test_prefix_matching_ignores_case(chain_helpers):
    frame = _frame([("cox", 0), ("COX1", 1)])
    ids = chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=60))
    assert ids.nunique() == 1


def test_unrelated_queries_start_new_chains(chain_helpers):
    frame = _frame([("diab", 0), ("aspirin", 2), ("metformin", 4)])
    ids = chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=60))
    assert ids.nunique() == 3


def test_a_pause_longer_than_the_gap_splits_a_chain(chain_helpers):
    frame = _frame([("diab", 0), ("diabe", 120)])
    assert chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=60)).nunique() == 2
    assert chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=300)).nunique() == 1


def test_a_different_request_shape_never_joins_a_chain(chain_helpers):
    """Two clients typing the same term through different widgets are not one user."""
    frame = _frame([("diab", 0), ("diabe", 2, {"limit": 10})])
    ids = chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=60))
    assert ids.nunique() == 2


def test_interleaved_shapes_do_not_break_each_others_chains(chain_helpers):
    """Chain state is tracked per request shape, not per most-recent row."""
    frame = _frame(
        [
            ("diab", 0),
            ("aspirin", 1, {"limit": 10}),
            ("diabe", 2),
            ("aspirin t", 3, {"limit": 10}),
        ]
    )
    ids = chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=60))
    assert ids.nunique() == 2
    assert ids.iloc[0] == ids.iloc[2]
    assert ids.iloc[1] == ids.iloc[3]


def test_two_people_typing_at_once_through_one_widget_get_a_chain_each(chain_helpers):
    frame = _frame([("canc", 0), ("hear", 1), ("cance", 2), ("heart", 3)])
    ids = list(chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=60)))
    assert ids[0] == ids[2] != ids[1] == ids[3]


def test_a_lookup_joins_the_most_recent_chain_it_fits(chain_helpers):
    frame = _frame([("diabetes", 0), ("diab", 1, {"limit": 10}), ("dia", 5), ("diam", 6), ("diame", 7)])
    ids = list(chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=60)))
    assert ids[2] == ids[3] == ids[4]


def test_chain_ids_align_with_the_frames_index(chain_helpers):
    """The result is assigned straight onto `df`, so a misaligned index would
    scramble every chain silently."""
    frame = _frame([("diab", 0), ("diabe", 2)])
    frame.index = [17, 4]
    ids = chain_helpers["assign_chains"](frame, pd.Timedelta(seconds=60))
    assert list(ids.index) == [17, 4]


def test_assign_chains_on_an_empty_frame(chain_helpers):
    ids = chain_helpers["assign_chains"](_frame([]), pd.Timedelta(seconds=60))
    assert len(ids) == 0


def test_request_shape_is_hashable_and_distinguishes_filters(chain_helpers):
    base = pd.Series(SHAPE)
    filtered = pd.Series({**SHAPE, "biolink_types": ["Disease"]})
    shape = chain_helpers["request_shape"]
    assert shape(base) != shape(filtered)
    assert len({shape(base), shape(filtered)}) == 2
