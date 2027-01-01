# Running the tests

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.4.27 or later, the first
release that reads the `[dependency-groups]` table in `pyproject.toml`, where the test and
formatting tools are listed. `uv self update` upgrades a standalone install.

## Without a network

```shell
$ uv run pytest -m unit
```

This runs the tests marked `unit`, in about half a minute, and needs no services. It is what GitHub
Actions runs on every pull request, alongside `ruff check` and `ruff format --check`. Most are in
[`tests/unit`](../tests/unit/), covering the library in `src/babel_validation/`, but others sit beside the
code they test, such as [`tests/github_issues/unit`](../tests/github_issues/unit/) and
[`tests/test_environment`](../tests/test_environment/). The marker, not the directory, is what decides
whether a test is offline, so a new offline test needs `pytestmark = pytest.mark.unit` wherever you
put it.

## Against a NodeNorm and NameRes

Everything else needs a live NodeNorm or NameRes, and is run on demand against a chosen *target*: one
of the environments in [`tests/targets.ini`](../tests/targets.ini), whose `[DEFAULT]` section applies to
them all.

```shell
$ uv run pytest --target dev                  # one environment (dev is also the default)
$ uv run pytest --target dev --target prod    # several
$ uv run pytest --target all                  # every one in targets.ini
```

The run ends with a summary: a pass rate for each service and environment, then every test that
failed or passed unexpectedly, and every test that came out differently in different environments. An
`xfail` in it is a failure that was expected, and doesn't count against the rate.

Tests run in parallel by default, one worker per core up to 8 (`-n auto` in `pyproject.toml`). Pass
`-n 16` for a fixed number of workers, or `-n 0` to run in one process; `--pdb` turns parallelism off by
itself. To turn it off, use `-n 0` rather than `-p no:xdist`, which fails on the `-n auto` default.

## The Google Sheet tests

About 2,000 test cases are rows of the shared Babel Validation Google Sheet, each a fact that a NodeNorm
or a NameRes should get right. The sheet's ID is deliberately not checked in: copy
[`env.default`](../env.default) to `.env` and fill in `BABEL_VALIDATION_SHEET_ID`. Ask a maintainer for the
ID; in GitHub Actions it comes from a repository secret of the same name. `env.default` documents
every variable this repository reads, and what each one turns on.

Each row has a category, which you can filter by. Rows in other categories are skipped.

```shell
$ uv run pytest --target dev --category "Unit Tests" tests/nodenorm/test_nodenorm_from_gsheet.py
$ uv run pytest --target dev --category-exclude "Slow"
```

`--category "Unit Tests"` has nothing to do with `-m unit`: those rows still call a live service.

## The GitHub issue tests

[GitHub issue tests](./github-issue-tests.md) has its own page.
