"""Unit tests for the pure helpers inside the NameRes log-analysis marimo notebook.

The notebook (`log-analysis/nameres/analyze_nameres_logs.py`) is a marimo app, not
an importable module: its directory name contains a hyphen and its cells are
`@app.cell` functions rather than module-level defs. So we load it by path and
pull the helpers out with `Cell.run()`, which resolves a cell's ancestors for us.

The log exports are large and deliberately not checked in, so nothing here runs `loader`.
Reading and parsing them is `babel_validation.tools.nameres_logs`, whose tests are in
`tests/unit/test_nameres_logs.py`.
"""

import importlib.util
import json
import shutil
import sys
import types
from pathlib import Path

import pandas as pd
import pytest

from babel_validation.tools.nameres_logs import parse_record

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


# A lookup that timed out, and one in NameRes's exact-match mode, as v1.7.1 on logs them.
FAILED_TIMEOUT_LINE = LOOKUP_LINE.replace(
    "INFO:api.server:", "WARNING:api.server:FAILED QUERY (timeout: ReadTimeout): "
).replace(") took 30.20ms (with 27.75ms waiting for Solr)", ", exact=None): failed after 30001.23ms")
EXACT_LINE = LOOKUP_LINE.replace("only_taxa=None) took", "only_taxa=None, exact=ExactMatchMode.label): took")


def _lookup(query="autism", autocomplete=True):
    return LOOKUP_LINE.replace('"autism"', json.dumps(query)).replace(
        "autocomplete=True", f"autocomplete={autocomplete}"
    )


def _entries_frame(notebook, lines):
    """The notebook's own frame of every lookup, built from (log line, second it was logged)."""
    entries = [
        parse_record(_record(line, timestamp=str(pd.Timestamp("2026-09-01 12:00") + pd.Timedelta(seconds=s))))
        for line, s in lines
    ]
    _output, defs = notebook.dataframe.run(entries=entries)
    return defs["all_lookups"]


def test_lookups_are_ordered_by_when_they_started(notebook):
    """NameRes logs a lookup when it finishes, so a slow short prefix is logged after the
    longer ones typed next. In log order, this user would have ended up at "dia"."""
    lines = [
        (_lookup("diab").replace("took 30.20ms", "took 300.00ms"), 6.3),
        (_lookup("diabetes").replace("took 30.20ms", "took 50.00ms"), 8.05),
        (_lookup("dia").replace("took 30.20ms", "took 5000.00ms"), 10),
    ]
    df = _entries_frame(notebook, lines)
    assert list(df["query"]) == ["dia", "diab", "diabetes"]
    assert df["started_at"][0] == pd.Timestamp("2026-09-01 12:00:05")


def test_a_chain_whose_lookups_all_failed_has_no_solr_wait(notebook):
    """Not a wait of 0 ms, which would make an outage look like an improvement."""
    df = _entries_frame(notebook, [(FAILED_TIMEOUT_LINE, 40), (_lookup("aspirin"), 50)])
    gap = types.SimpleNamespace(value=60)
    _output, defs = notebook.chain_build.run(df=df, chain_gap=gap)
    chains = defs["chains"].set_index("query")
    assert pd.isna(chains.loc["autism", "chain_solr_wait_ms"])
    assert chains.loc["autism", "chain_took_ms"] == pytest.approx(30001.23)
    assert chains.loc["aspirin", "chain_solr_wait_ms"] == pytest.approx(27.75)


@pytest.mark.parametrize("cell", ["box_by_qlen", "slow_rate"])
def test_charts_show_query_lengths_shortest_first(notebook, cell):
    df = _entries_frame(notebook, [(_lookup("x" * n), i) for i, n in enumerate([25, 2, 15, 7, 4])])
    chart, _defs = getattr(notebook, cell).run(df=df)
    sorts = [
        channel["sort"]
        for channel in chart.to_dict()["encoding"].values()
        if isinstance(channel, dict) and channel.get("field") == "query_length_bucket" and "sort" in channel
    ]
    assert sorts, "no channel says how to order the lengths"
    assert all(sort == ["1-3", "4-5", "6-8", "9-12", "13-20", "21+"] for sort in sorts)


def test_the_slowest_lookups_include_the_ones_that_timed_out(notebook):
    df = _entries_frame(notebook, [(_lookup("aspirin"), 1), (FAILED_TIMEOUT_LINE, 40)])
    slowest, _defs = notebook.slowest_queries.run(df=df)
    assert list(slowest["query"]) == ["autism", "aspirin"]
    assert list(slowest["outcome"]) == ["timeout", "ok"]


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r"])
def test_the_csv_does_not_hold_a_query_a_spreadsheet_would_run(notebook, start):
    assert notebook.spreadsheet_safe(f"{start}1+1") == f"'{start}1+1"


@pytest.mark.parametrize("query", ["", "aspirin", "β-catenin", "'quoted'", "a=b"])
def test_the_csv_leaves_other_queries_alone(notebook, query):
    assert notebook.spreadsheet_safe(query) == query


def test_benchmark_export_handles_failed_and_exact_lookups(notebook):
    """A case whose every observation failed must still serialize as valid JSON, and
    NameRes's exact flag must reach the case so a replay reissues it."""
    entries = [
        parse_record(_record(FAILED_TIMEOUT_LINE)),
        parse_record(_record(EXACT_LINE)),
        parse_record(_record(LOOKUP_LINE)),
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
