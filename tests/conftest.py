#
# conftest.py - pytest configuration settings
#
import configparser
import functools
import glob
import json
import logging
import os
import os.path
from pathlib import Path

import pytest

from babel_validation.core import cache_dir
from babel_validation.core.expectations import ROW_EXPECTATION_MARK
from babel_validation.tools.generate_report import read_targets as read_report_targets
from tests._pytest_helpers import (
    GITHUB_ISSUES_CACHE_FILE,
    SUMMARY_DEFAULT_MAX_LISTED,
    build_summary,
    category_selected,
    expectation_problem,
    render_summary,
    repo_expectations,
    sheet_row_section,
)


def get_targets_ini_path(config):
    """
    Return the path to targets.ini. Because of some confusion over the root path, this checks both:
        - rootpath + '/targets.ini'
        - rootpath + '/tests/targets.ini'.

    :param config: PyTest configuration settings.
    :return: The filepath to targets.ini, or raises an exception if it can't be found.
    """
    config_path = os.path.join(config.rootpath, "targets.ini")
    if not os.path.isfile(config_path):
        config_path_with_tests = os.path.join(config.rootpath, "tests", "targets.ini")
        if not os.path.isfile(config_path_with_tests):
            raise RuntimeError(
                f"Could not find targets.ini configuration file at either {config_path} or {config_path_with_tests}"
            )
        return config_path_with_tests
    return config_path


def unlink_if_exists(path) -> None:
    """
    Delete `path` if it exists. `path` must be inside cache_dir().

    This function deletes whatever it is handed, and it runs from pytest_configure before
    anything else in the session. The containment check is not about today's two callers,
    which both build their paths from cache_dir(); it is so that a later one cannot quietly
    turn a cache sweep into a delete of something that matters.

    Note that os.unlink does not follow symlinks — it removes the link, not its target — so
    a planted symlink here would be deleted rather than followed. It was the *write* side
    that could be redirected, and moving the caches out of the shared temp directory is what
    closed that.

    :param path: The path to the file to delete. Must be within cache_dir().
    :return: None
    """
    path = Path(path)
    if cache_dir() not in path.parents:
        raise ValueError(f"Refusing to delete {path}, which is outside the cache directory {cache_dir()}")
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as e:
        # Something is in the way — a directory left where a cache file belongs, or a
        # permissions problem. A stale cache is not worth failing the whole run over.
        logging.getLogger(__name__).warning("Could not delete cached file %s: %s", path, e)


# Open file handle for --report-jsonl, or None. Controller-only: xdist workers
# forward their TestReports (including user_properties and wasxfail) to the
# controller, where pytest_runtest_logreport fires again, so only the controller
# needs to write.
_report_file = None

# Every record pytest_runtest_logreport builds, kept in memory for the end-of-run summary
# (pytest_terminal_summary). Only the controller keeps or prints them, for the same reason as
# above: a worker's list would hold a record (message up to 2000 characters) for every phase
# it ran, and nothing would ever read it.
_summary_records = []


# `addopts = "-n auto"` in pyproject.toml starts one xdist worker per core. Cap it at 8, what
# dashboard.yaml uses, so a plain `pytest --target prod` on a 32-core machine does not send 32
# simultaneous requests to a live NodeNorm or NameRes. The cap goes here rather than a fixed
# `-n 8` in addopts because xdist turns itself off for --pdb only under `-n auto`; under a fixed
# count --pdb is a usage error. An explicit `-n N` skips this hook. optionalhook, so loading
# this file without pytest-xdist doesn't fail hook validation.
@pytest.hookimpl(wrapper=True, optionalhook=True)
def pytest_xdist_auto_num_workers(config):
    return min((yield), 8)


def pytest_configure(config):
    global _report_file
    report_path = config.getoption("--report-jsonl")
    if report_path and not os.environ.get("PYTEST_XDIST_WORKER"):
        # Truncate, not append: build_results takes the worst outcome per test,
        # so leftover records from an earlier run would keep a fixed test red.
        os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
        _report_file = open(report_path, "w", encoding="utf-8")

    # Delete the Google Sheet CSV cache at the start of each run so tests always
    # use a fresh download. Only the controller does this — xdist workers skip it
    # so they can share the cache file written by the controller.
    if not os.environ.get("PYTEST_XDIST_WORKER"):
        # Only the .csv files. Their .lock files are left alone for the same reason as the
        # issue cache's below — this used to unlink `<name>.lock` alongside each `<name>.csv`,
        # which is the hazard 48b1c44 removed for the issue lock and missed here.
        for f in glob.glob(os.path.join(cache_dir(), "gsheet_*.csv")):
            unlink_if_exists(f)
        # Same for the GitHub issue ID cache. The matching .lock file is left
        # alone: deleting it out from under a concurrently running pytest would
        # let that run and this one hold two different inodes of "the" lock.
        unlink_if_exists(GITHUB_ISSUES_CACHE_FILE)


def pytest_itemcollected(item):
    """
    Record the target a test runs against as its "target" user property, so the end-of-run
    summary knows which tests are per-target. Guessing from the node ID took a unit test
    parametrized with '2026sep24-dev' to be a test of dev. Done at collection, in whichever
    process collects, so it is on every phase's report (even a setup error) and xdist
    forwards it to the controller.

    A sheet row whose tests/expectations.yaml entry was applied also gets "row_expectation"
    ("pass" or "fail"), as an issue test records "issue_expectation": release_triage reads it to
    tell an outcome the entry decided from one the sheet decided, whatever the file says now.
    """
    params = getattr(getattr(item, "callspec", None), "params", {})
    if "target" in params:
        item.user_properties.append(("target", params["target"]))
    elif "target_info" in params:
        # The parameter is the targets.ini section, whose name is the target.
        item.user_properties.append(("target", params["target_info"].name))
    marker = item.get_closest_marker(ROW_EXPECTATION_MARK)
    if marker is not None:
        item.user_properties.append(("row_expectation", marker.args[0]))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """
    Add a "Google Sheet row" section (category, source, query) to a failing Google Sheet
    test's report, which pytest prints in that test's failure details. The test IDs stay
    `gsheet:row=N`: the dashboard's history and the rerun command in AGENTS.md are keyed on
    them, and a category edited in the sheet would otherwise turn into a new test.

    Like any report section, pytest prints it only under the default --show-capture=all:
    the terminal reporter skips a section whose name does not contain the --show-capture
    value, and "Google Sheet row" contains none of no/stdout/stderr/log.
    """
    report = yield
    if report.when == "call" and report.failed:
        section = sheet_row_section(item.user_properties, _repositories_allowlist(item.config))
        if section:
            report.sections.append(("Google Sheet row", section))
    return report


_ALLOWLIST_KEY = pytest.StashKey[list]()


def _repositories_allowlist(config):
    """
    The targets.ini Repositories allowlist, read once per process. Empty (so no Source URL is
    shown) if targets.ini can't be found or parsed, rather than an error in the middle of
    reporting a failure.
    """
    if _ALLOWLIST_KEY not in config.stash:
        try:
            config.stash[_ALLOWLIST_KEY] = read_report_targets(get_targets_ini_path(config))[1]
        except (RuntimeError, configparser.Error):
            config.stash[_ALLOWLIST_KEY] = []
    return config.stash[_ALLOWLIST_KEY]


@pytest.fixture
def repositories_allowlist(request):
    """
    The targets.ini Repositories allowlist, for a test to pass anything it prints or records
    through validate_source_url() (or validate_issue_id()) first: its output reaches public
    Actions logs and the raw-jsonl artifact.
    """
    return _repositories_allowlist(request.config)


def pytest_runtest_logreport(report):
    """
    Record one entry per test phase: every 'call' report, plus setup/teardown
    reports that did not pass (setup skips and errors). They feed the
    end-of-run summary and, when --report-jsonl is set, are written one JSON
    line each. Raw pytest facts only — classification into
    passed/failed/xfailed/xpassed/skipped/error happens in
    babel_validation.tools.generate_report, where it is unit-testable.

    longrepr may contain untrusted text (issue bodies, sheet cells, service
    responses); it is truncated here and repr-escaped by the report generator
    before it is displayed anywhere.
    """
    if report.when != "call" and report.outcome == "passed":
        return
    if os.environ.get("PYTEST_XDIST_WORKER"):
        return
    # Prefer the one-line crash message ("AssertionError: ...") over the full
    # traceback with source and locals; skips have a (path, line, reason) tuple
    # longrepr with no reprcrash, for which str() is already the short form.
    msg = None
    if report.longrepr is not None:
        crash = getattr(report.longrepr, "reprcrash", None)
        msg = crash.message if crash is not None else str(report.longrepr)
    record = {
        "id": report.nodeid,
        "when": report.when,
        "outcome": report.outcome,
        "wasxfail": hasattr(report, "wasxfail"),
        "duration": round(report.duration, 3),
        "props": dict(report.user_properties or []),
        "msg": msg[:2000] if msg else None,
    }
    _summary_records.append(record)
    if _report_file is not None:
        _report_file.write(json.dumps(record) + "\n")
        _report_file.flush()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_terminal_summary(terminalreporter, config):
    """
    Print a summary at the end of the run, so nobody has to scroll back through thousands of
    lines of output: what was tested (targets and category filters), a one-line result per
    service, and a pass-rate table with a row per service and target and one per remaining
    directory of tests/. Then list every test that failed, errored or xpassed on any target
    (even with a single --target) and, with several, every test whose outcome differs between
    targets, grouped by their pattern of outcomes and each with an allowlisted link to its
    issue or Source URL where there is one. --summary-max-listed caps how many are listed.
    build_summary and render_summary in tests/_pytest_helpers.py do the work.

    This is a tryfirst wrapper so that it is the outermost one and prints after everything
    else, just above the final "N passed, M failed" line. A plain hook prints *before*
    pytest's "short test summary info" list, because the terminal reporter's own wrapper
    prints that after its yield, and on a run with 1500 failing sheet rows that buried the
    summary 1500 lines up.
    """
    result = yield
    if not _summary_records:
        return result
    targets = get_targets(config)
    # Not get_target(), which raises on an unknown --target: that run has already failed at
    # collection, and the summary shouldn't add a second traceback.
    # Read the way the dashboard's report generator reads it, for the Repositories allowlist;
    # its ConfigParser holds every section, and build_summary skips targets that have none.
    _, allowlist, sections = read_report_targets(get_targets_ini_path(config))
    summary = build_summary(
        _summary_records,
        targets,
        sections,
        set(config.getoption("--category")),
        set(config.getoption("--category-exclude")),
        allowlist,
    )
    terminalreporter.write_sep("=", "Babel Validation summary")
    for line in render_summary(summary, config.getoption("--summary-max-listed")):
        # TerminalWriter drops the markup itself for --color=no, NO_COLOR or a non-terminal.
        for text, markup in line:
            terminalreporter.write(text, **markup)
        terminalreporter.line("")
    return result


def pytest_addoption(parser):
    # The target environment(s) to target.
    parser.addoption(
        "--target",
        default=[],
        action="append",  # You can specify multiple targets, e.g. `--target prod --target dev`
        help="The target to test. See targets.ini file for a list of targets.",
    )
    # Categories to process.
    parser.addoption("--category", default=[], action="append", help="The categories of tests to run.")
    parser.addoption("--category-exclude", default=[], action="append", help="The categories of tests to exclude.")

    # Write one JSON line per test outcome, for the dashboard report generator.
    parser.addoption(
        "--report-jsonl",
        default=None,
        help="Append raw per-test outcome records (JSONL) to this file, for babel_validation.tools.generate_report.",
    )

    parser.addoption(
        "--summary-max-listed",
        type=int,
        default=SUMMARY_DEFAULT_MAX_LISTED,
        help="How many failing tests, and tests whose outcome differs between targets, to list "
        f"in the end-of-run summary (default {SUMMARY_DEFAULT_MAX_LISTED}); 0 lists only "
        "how many there are of each kind, and -1 lists them all.",
    )

    # Only test particular GitHub issues.
    parser.addoption(
        "--issue",
        default=[],
        action="append",
        help="One or more GitHub issues to test. Should be specified as either 'organization/repo#110', 'repo#110' or '110'",
    )


def read_targets(config_path):
    cp = configparser.ConfigParser()
    cp.read(config_path, encoding="utf8")
    return cp


def get_target(config, target):
    config_path = get_targets_ini_path(config)
    targets = read_targets(config_path)
    if target not in targets:
        raise RuntimeError(f"Could not find target '{target}' in {targets} loaded from {config_path}.")
    return targets[target]


def get_targets(config):
    targets = config.getoption("--target")
    if not targets:
        # Default to 'dev'
        return ["dev"]
    if "all" in targets:
        config_path = get_targets_ini_path(config)
        return read_targets(config_path).sections()
    return targets


def pytest_report_header(config):
    target_info = []
    targets = get_targets(config)
    for target in targets:
        target_info.append(f"testing target '{target}': {dict(get_target(config, target))}")

    categories_include = set(config.getoption("--category"))
    categories_exclude = set(config.getoption("--category-exclude"))
    target_info.append(f"included categories: {categories_include}")
    target_info.append(f"excluded categories: {categories_exclude}")

    return target_info


def pytest_generate_tests(metafunc):
    targets = get_targets(metafunc.config)
    if "target" in metafunc.fixturenames:
        metafunc.parametrize("target", targets)
    if "target_info" in metafunc.fixturenames:
        metafunc.parametrize(
            "target_info", map(lambda target: get_target(metafunc.config, target), targets), ids=targets
        )


@pytest.fixture
def categories_include(request):
    return set(request.config.getoption("--category"))


@pytest.fixture
def categories_exclude(request):
    return set(request.config.getoption("--category-exclude"))


@pytest.fixture
def test_category(request):
    """A callable saying whether --category and --category-exclude let a row of a category run."""
    return functools.partial(category_selected, request.config)


@pytest.fixture(autouse=True)
def _fail_on_expectation_problem(request):
    """
    Fail a test whose entry in tests/expectations.yaml cannot be applied: one written for a
    different sheet row, or one that repeats what the sheet says. Autouse, because the mark is
    put on a parameter by GoogleSheetTestCases.test_rows(), and a mark nothing acts on would let
    the row run as if it had no entry. A row the category filter leaves out is not failed, but
    skipped by its test as any other row is (see expectation_problem()).
    """
    problem = expectation_problem(request.node)
    if problem:
        pytest.fail(problem, pytrace=False)


@pytest.fixture(scope="session")
def expectations():
    """The entries in tests/expectations.yaml."""
    return repo_expectations()


# --issue is consumed by tests/github_issues/conftest.py; this fixture exposes it to any test that wants it.
@pytest.fixture
def selected_github_issues(pytestconfig):
    return pytestconfig.getoption("issue")
