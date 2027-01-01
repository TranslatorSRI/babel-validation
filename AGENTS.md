# AGENTS.md

This file provides guidance to coding agents (Claude Code, Codex and the like) when working with code in this repository.

## Project Overview

Babel Validation is a test suite and web tools for validating outputs from [Babel](https://github.com/TranslatorSRI/Babel), which powers the Translator [Node Normalization (NodeNorm)](https://nodenorm.transltr.io/docs) and [Name Resolver (NameRes)](https://name-lookup.transltr.io/docs) services.

## About these files

Agent instructions live in `AGENTS.md` files: this one, `tests/AGENTS.md` (writing tests),
`website/AGENTS.md` (the dashboard), `log-analysis/AGENTS.md` (the marimo log-analysis
notebooks) and `tests/nodenorm/by_issue/biothings/AGENTS.md` (NodeNorm ES investigations).
**Before writing or changing anything under `tests/`, `website/` or `log-analysis/`, read
that directory's `AGENTS.md`**, because not every agent loads it for you. Claude Code loads a
subdirectory's file only when it opens a file there with the Read tool, so writing a new file
there does not load it; some other agents load only the files between the repository root and
their working directory.

Claude Code reads `AGENTS.md` directly from v2.1.277 (v2.1.281 on Amazon Bedrock or with
telemetry disabled), possibly not until the second session after an upgrade:
https://code.claude.com/docs/en/memory#agents-md. An interactive session that loaded it shows
`no CLAUDE.md found; AGENTS.md loaded: …` near its start. If yours does not, update Claude Code
rather than adding a `CLAUDE.md`.

- **Do not add a `CLAUDE.md`, `.claude/CLAUDE.md` or `CLAUDE.local.md` anywhere in the
  repository.** By default Claude Code reads `AGENTS.md` only when there is none of those in the
  working directory or above, so a single one makes it ignore every file listed above. Even a
  one-line `@AGENTS.md` shim would bring in this file but none of the subdirectory ones.
  `~/.claude/CLAUDE.md` does not count. `tests.yaml` fails a PR that commits one, but cannot see
  an untracked `CLAUDE.local.md`: for personal instructions in this repo, set **Project
  instructions** to `claude-md-and-agents-md` in `/config` first.
- **Move a rule into a subdirectory's file only if nobody can break it without first opening a
  file in that directory.** Creating a file there, running a command, or writing code elsewhere
  does not count. So a rule that guards one of those (a new test file's marker, a new
  directory's name, a dependency change, filing an issue, reading `.env`), or states a principle
  that applies to new code anywhere, stays here.

## Commands

### Python Tests (primary)

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/). Run from repo root:

```bash
# Every command runs one worker per core, at most 8 (`addopts = "-n auto"` in pyproject.toml,
# capped in tests/conftest.py); add `-n 0` for one process or `-n 16` for a fixed count. --pdb
# needs nothing extra under the default, but fails with a fixed `-n N`. pytest-xdist is required:
# `-p no:xdist` fails on the `-n auto` default, so use `-n 0`. If the xdist workers die at argparse on
# one of this suite's options, or collect nothing, pass the tests path explicitly
# (`pytest tests ...`) so they load tests/conftest.py; dashboard.yaml always does.
pytest -m unit                         # Offline unit tests only — no network, no live services (what CI runs)
pytest --target dev                    # Run all tests against dev environment (default if no --target)
pytest --target prod                   # Run against production
pytest --target dev --target prod      # Run against multiple targets
pytest --target all                    # Run against all targets in targets.ini
pytest --category "Unit Tests"         # Filter by Google Sheet category
pytest --category-exclude "Slow"       # Exclude a category
pytest tests/nodenorm/test_nodenorm_from_gsheet.py  # Run a specific test file
# Run a specific test row: -k rejects '=' in its expression, so use the full node ID
# (the target name's position in the parametrize id varies; ask pytest with --collect-only -q)
pytest "tests/nodenorm/test_nodenorm_from_gsheet.py::test_normalization[test_nodenorm_from_gsheet.test_row:row=42-dev]"
```

`-m unit` and `--category "Unit Tests"` are unrelated despite the names. `-m unit` selects the
offline tests marked `unit`; `--category "Unit Tests"` selects Google Sheet rows whose Category
column says "Unit Tests", and those still call a live NodeNorm or NameRes.

### Code Formatting

```bash
ruff check .            # Lint (pycodestyle, pyflakes, import order, pyupgrade, banned imports)
ruff check --fix .      # ...and fix what it can
ruff format .           # Format
```

CI fails a pull request on either `ruff check .` or `ruff format --check .`, and the whole tree
is clean, so formatting a file touches only the lines you changed. The settings in
`pyproject.toml` follow NCATSTranslator/Babel's, so the two repositories format alike.

### Dashboard Website (website/)

Commands and the frontend's own security rules are in `website/AGENTS.md`. These two traps
stay here, because a dependency change or a new directory hits them without opening a file in
`website/`:

CI installs with `npm ci`, which is far stricter than the `npm install` you run locally: it
refuses a lockfile that does not match `package.json`, and it fails on platform-specific
packages that npm 11 writes into the lock without `optional: true` when the runner's npm is
10 (`EBADPLATFORM` on an Android build of lightningcss). Both workflows therefore pin
`node-version: 24`. After changing any dependency, run `npm ci` locally — not just
`npm test` — or the failure surfaces only on the runner, and in `dashboard.yaml` it surfaces
four hours in, at the build step, after every test has been paid for.

Beware: the root `.gitignore`'s Python-template `lib/` pattern matches *any* directory named
`lib`, anywhere in the tree, including `website/src/lib/` — a file there builds locally but
never reaches CI. Check `git status` shows new files as tracked.

### Open pull requests

A dozen or more PRs are usually open, many stacked on one another, so before changing a file
look for open PRs that touch it:

```bash
gh pr list --state open --limit 100 --json number,title,files \
  --jq '.[] | select([.files[].path] | index("<path>")) | "#\(.number) \(.title)"'
```

A change that reshapes what another PR also edits (a field's type, a file both create) needs a
note on both PRs saying how to reconcile them, whichever merges second. #194 changed
`TestRow.BiolinkClasses` from a set to a list without this check, and found only afterwards
that #175 and #176 both build on it as a set.

## Architecture

### Library (`src/babel_validation/`)

Shared library code used by the tests and potentially other consumers. Import it as
`babel_validation`, never `src.babel_validation`. The `src.` form still resolves under pytest,
because `tests/__init__.py` makes pytest put the repository root on `sys.path` and `src/` then
counts as a namespace package, so a test using it passes. But it loads a second copy of each
module, so `from_url()` hands out a different instance with its own cache, and the same import
fails with "No module named 'src'" from anywhere else, including `python -m` from outside the
repository. `ruff check` rejects it in an import statement (TID251, configured in
`pyproject.toml`), and CI runs that on every pull request. Ruff cannot see it written as a
string, as in `monkeypatch.setattr("src.babel_validation...")` or `mock.patch(...)`, which is
worse: the patch lands on the second copy, so the code under test never sees it. The unit test
`tests/unit/test_no_src_prefix.py` fails on any `.py` file under `src/` or `tests/` that mentions
it. To fix a branch cut before the rename, run
`git grep -l 'src\.babel_validation' -- '*.py' | xargs perl -pi -e 's/src\.babel_validation/babel_validation/g'`
(Perl because `sed -i` takes different arguments on macOS and Linux), then fix by hand anything
`git grep 'src\.babel_validation'` still finds outside the documentation of this rule, such as a
`python -m src.babel_validation...` in a workflow, which ruff does not check. Limit the rewrite to
`*.py`: this file, `pyproject.toml` and `tests.yaml` mention `src.babel_validation` on purpose.

- `core/testrow.py` — `TestRow` dataclass (models a single Google Sheet test row), `TestStatus` enum, `TestResult` dataclass
- `core/babel_release.py` — recognises Babel release names (`2026sep24`, `2026sep24-dev`) and orders them by date; standard library only, so usable outside the test suite
- `core/expectations.py` — loads and checks `tests/expectations.yaml` (`load_expectations()`, `Expectations.for_sheet_row()`, `for_issue()`); it only reads the file, and the expectation is applied where it is set: `GoogleSheetTestCases.test_rows()` for rows, `tests/github_issues/test_github_issues.py` for issues
- `services/service_checks.py` — test-facing checks over NodeNorm/NameRes responses: the cached NodeNorm and NameRes `/status` and OpenAPI document fetches (`get_status()`, `get_openapi()`), `nodenorm_version()`, `nameres_version()` and `require_babel_release()` for gating a test on a release, `offered_babel_releases()` and `babel_release_params()` for asking NodeNorm ES for a particular release it holds, `biolink_model_version()` and `require_biolink_model()` for gating one on the Biolink Model NodeNorm loads, the OpenAPI `x-translator` and backend checks, `get_normalized_node()`, and `truncated_repr()` for putting service output into an assertion message
- `services/nodenorm.py` — `CachedNodeNorm`: wraps the NodeNorm `get_normalized_nodes` API with per-instance caching; `ConflatedNodeNorm` and `ReleaseNodeNorm` wrap it in turn to ask every question with one set of conflations, or about one Babel release (NodeNorm ES only)
- `services/nameres.py` — `CachedNameRes`: wraps the NameRes `lookup`/`bulk-lookup` APIs with per-instance caching
- `tools/nameres_logs.py` — reads NameRes lookup logs (CloudWatch Logs Insights JSON exports) from a directory: `parse_record()` reads one lookup line in any NameRes version's format, and `load_exports()` keeps each autocomplete lookup once, with a summary per file; standard library only, used by `log-analysis/nameres/analyze_nameres_logs.py`
- `tools/nodenorm_logs.py` — reads NodeNorm request logs (Loki exports, loose or in tar archives) from a directory into per-request columns, de-duplicated, with a `FileSummary` per file saying what was read and skipped; standard library only, used by `log-analysis/nodenorm/analyze_nodenorm_logs.py`
- `sources/google_sheets/google_sheet_test_cases.py` — `GoogleSheetTestCases`: downloads and parses the shared Google Sheet into `TestRow` instances and pytest `ParameterSet` lists
- `sources/github/github_issues_test_cases.py` — `parse_babel_tests()` turns issue-body text into `Assertion` objects (plain strings, no PyGithub `Issue`, so other tools can build and pickle them); `GitHubIssuesTestCases` finds and fetches the issues
- `runner.py` — `run_assertions()`/`run_issue_tests()` return `IssueReport`s and own the expectation rules (an open issue whose tests all pass is `closeable`, a closed one with a failure is `reopened`, and one whose assertions produced no results `tested_nothing`; `needs_attention` covers that, an unknown assertion name and an error, none of which `closeable` or `reopened` can flag). An issue that cannot be parsed or run gets an `error` on its own report, with the results gathered before it, rather than raising and losing every other issue's report; `tests/github_issues/test_github_issues.py` maps a report onto pytest outcomes. `babel_validation/__init__.py` exports the names other repositories may rely on (README, "Use as a library")
- `tools/assertion_authors.py` — records who wrote each BabelTest assertion, from GitHub's edit history of each issue body (`userContentEdits`, GraphQL only), with the report as it stood before the assertion was added and an `assertion_history` of each later change, in claims (`claims.py`). `versions_of()`, `assertion_history()`, `describe()` and `summarise()` are pure and take literal nodes, so its tests need no network; it takes `SEARCH_KEYWORDS`, `search_query()`, `body_has_tests()` and `read_repositories()` from `github_issues_test_cases.py`, as the harness does, so what it searches for and what "carries an assertion" means cannot drift from what the harness runs
- `tools/claims.py` — `parse()` reads assertions as the harness would, returning an error rather than raising, and `claims()` splits them into the separate statements they make, so that two sets can be compared whatever their syntax or order. `compare_claims()` matches claims whose CURIEs differ only in case or percent-encoding, and lists them, because Translator mostly treats CURIEs as case-insensitive (labels, synonyms and Biolink types must match exactly, as the harness compares them); compare CURIEs from different texts with its `curie_key()`, and keep the spelling as written so that the difference can be reported. Pure; it is a module of its own because `draft_assertions.py` imports `assertion_authors.py`, so what both need can be in neither
- `tools/issue_assertions.py` — `recorded_assertions()` puts an issue's assertions into words (each handler's `describe()`) with the CURIEs they are about; the issue test records it, and `generate_report.py`'s `issue_details()` checks, escapes and publishes it for the Results page. The limits on its size are in `generate_report.py`. The issue test records it only after the last subtest, because pytest copies a test's properties into every later subtest's record
- `tools/links.py` — `without_google_links()` and `link_warnings()`, for any tool that writes issue text to a file that may be committed (see "Untrusted Input"); `assertion_authors.py` and `draft_assertions.py` use both
- `tools/draft_assertions.py` — gives each report-and-assertion pair from `assertion_authors.py`'s output to a model through `claude -p` and compares the draft with the issue's assertions. It takes the pairs from `assertion_authors.summarise()` and parses and compares with `claims.py`, which uses `parse_babel_tests()`, so neither definition can drift. An assertion's CURIEs come from its handler's `curie_params()` (`tested_curies()`), never from a regex over its text, which would cut some short and count those in labels and YAML comments. The report is an untrusted issue body, so the model must run with every tool, MCP server and settings source off, and with every `@` in the report replaced and attachments disabled, because Claude Code attaches the contents of any file a prompt mentions as `@path` even with no tools; `tests/unit/test_draft_assertions.py` checks all of these
- `tools/review_drafts.py` — lists every statement (`claims.py`) that the maintainer or a model made about each report in one CSV, `docs/draft-assertions/2026dec22/review.csv`, for a person to judge, and scores each model from the verdicts. **Never decide what goes in its `follows_from_report` or `notes` columns**, even as a suggestion: they are the independent standard that models are scored against. Enter only what the maintainer has told you to, such as the rule for statements that the maintainer and a model both made (`docs/draft-assertions/2026dec22/README.md`). `build` keeps both columns, and any row that has either, matching rows on `issue` and `assertion`, so run `check` on an edited file before `build` or a commit: it compares the file with the last commit, and a changed `assertion` would otherwise look like a row that the maintainer added. `statement` is the same thing for reading, with names that can change. `implied()` may only say that one statement follows from others where that holds whatever Babel does, because a wrong `implied` hides something a model left out
- `tools/babel_build.py` — answers as NodeNorm would about a Babel release that NodeNorm ES no longer holds, from the build's own `compendia/` and `conflation/`: `extract()` keeps the cliques that hold the CURIEs asked about, and `BuildNodeNorm` is a `NodeNormService` over them. `review_drafts extract` and `review_drafts build --extract` use it. It must never turn something unknown into an answer: a CURIE nobody looked for raises `NotExtracted`, a build that is cut short or still being copied is an error, and one that has a CURIE in two cliques is asked each way (`readings()`)
- `tools/babel_names.py` — `find_names()` says what an identifier is called when Babel's output has no name for it, from the `babel_downloads/` of a Babel checkout; `review_drafts names` saves the names it needs. What it finds is committed here, so a name that UMLS marks as restricted (`SRL` other than 0) may be used only if a public report gives it for that identifier. Pass it the reports alone, never a file that has names from it
- `tools/release_triage.py` — sorts one target's `--report-jsonl` outcomes by what to do about them after a Babel release (rows and issues needing an entry in `tests/expectations.yaml`, entries to delete, tests to read) and proposes the entries with `reason: TODO`; `--baseline` lists what changed between two runs. It takes `parse_nodeid`, `classify_record`, `annotate_result`, `is_blocklist` and `sanitize` from `generate_report.py`, so it counts outcomes as the dashboard does, escapes everything it prints and never describes a blocklist test. It reads each test's outcome against the entry its run applied (the `row_expectation` and `issue_expectation` properties), not against the file as it is now, so a test that an entry can apply to must record that property. On a target other than `ci` it only lists where that target differs, since the file is kept for `ci`

Before writing a `requests` call to NodeNorm or NameRes and its checks — in a test, a tool such
as `generate_report.py`, or the library itself — look in `services/service_checks.py`:
`get_status()`, `get_openapi()`, `get_normalized_node()` and `assert_x_translator()` already
check the response's shape and escape what the service returned, and the `/status` and OpenAPI
fetches are cached per target. Both serve either service: `get_status(target_info)` fetches
NodeNorm's `/status` and `get_status(target_info, "NameResURL")` NameRes's.

**Every GitHub issue search must name `is:issue` or `is:pull-request`.** For some tokens
(seen on 2026-12-01 with one limited to public repositories) GitHub accepts no other kind:
REST answers 422, and GraphQL answers with no results and no error, so the search looks like
it found nothing. The token from `gh auth token` did not need it, so a search tested only
with that passes. Build the query with `search_query()` in
`sources/github/github_issues_test_cases.py`, which refuses any other kind; the harness and
`assertion_authors.py` both do. For the same reason, read the token with `github_token()` from
that file, never with a fallback to `gh auth token`: everything should run with the token CI
runs with. The one exception is `src/feedback_triage/`, which reads a private
tracker through the `gh` command: the CI token cannot read it, and the tool never runs in CI.

### Feedback triage (`src/feedback_triage/`)

An experimental tool, kept apart from the library because it is of little use without a private triage
repository that most people who clone this one cannot see. It is the deterministic part of triaging
reports from an upstream tracker (Translator's private feedback repository) into Babel issues, as
`docs/feedback-triage.md` describes. Run it from a checkout with `uv run python -m feedback_triage`:
the wheel leaves it out, so it is not installed with `babel_validation`. It may import
`babel_validation`, but **nothing in `babel_validation` may import it**, or the installed library
would fail on that import. Its tests are in `tests/feedback/unit/`.

`survey` computes each report's state from its comments and the component issues it links and moves an answered entry to `queue/waiting/`, where a short acknowledgement does not bring it back while it waits for a fix, `next`/`claim`/`release` hand out reports to sessions working in parallel (a claim is an exclusive file create, and every Git operation in the private triage clone runs here under one lock), `file-issue` files a component issue only after checking the draft (nothing of the report's own text, tests that fail on `ci`, no other entry or open issue about the same CURIEs) and adds the notice that nobody reviewed it, `wait` marks an answered report's comments read (the maintainer's call), `sync` checks every queue entry and pushes, `check` runs a draft's BabelTests on several targets and `link` builds a Babel Explorer link. `classify()`, `load_entry()`, `entry_status()` and the renderers are pure, so its tests need no network. The tracker and the queue are private, so the module names neither: `config.yaml` in the triage repository does

### Test Framework (`tests/`)

The core of this project. Tests validate NodeNorm and NameRes services across multiple deployment environments.

**Target system:** `tests/targets.ini` defines endpoints for each environment (dev, prod, test, ci, exp, localhost). Tests use `target_info` fixture to get URLs. The `conftest.py` parametrizes tests across targets via `--target` CLI option; default is `dev`.

**Google Sheet integration:** ~2000+ test cases are pulled from the shared Babel Validation
Google Sheet. Its ID comes from the `BABEL_VALIDATION_SHEET_ID` environment variable (`.env`
locally, a repository secret in Actions) and is deliberately not checked in.
`src/babel_validation/sources/google_sheets/google_sheet_test_cases.py` fetches and parses
the rows into `TestRow` dataclasses. Rows marked as not expected to pass are wrapped with `pytest.mark.xfail(strict=True)`. Tests are parametrized by row, with IDs like `gsheet:row=42`. A row's NodeNorm request always names both conflations (`TestRow.nodenorm_conflation_params()`): `true` for each one its Conflations cell lists and `false` for the rest, because NodeNorm Redis's GET and NodeNorm ES default `drug_chemical_conflate` differently (NCATSTranslator/NodeNormalization#398), and a row that left it out was a different question on each. A BabelTest assertion names both too, as `true` (`AssertionHandler.CONFLATIONS`) unless its params list has a `conflations=` option: `split_conflations()` reads it, and the handler is given a `ConflatedNodeNorm` that applies it, so a handler never passes conflation parameters itself. A failing row's report gets a "Google Sheet row" section with its category, source and query (`pytest_runtest_makereport` in `conftest.py`, from the properties the test records; like any report section, it is printed only under the default `--show-capture=all`); the ID deliberately stays the row number, since the dashboard's history is keyed on it. Most rows cite their Source URL under the old `TranslatorSRI/{Babel,NodeNormalization,NameResolution}` names, which aren't in the `Repositories` allowlist, so `TestRow.from_data_row` rewrites them to `NCATSTranslator` (`current_source_url()` in `core/testrow.py`); GitHub redirects the result, including to issues since transferred to Babel.

**Expectations overlay:** `tests/expectations.yaml` records where a test case is expected to do
something other than what its own source says: a sheet row whose cell says "expected to pass"
but which fails on `ci`, an open issue whose BabelTests all pass but which is held open, a
closed issue whose fix is not in the Babel release `ci` serves. Each entry has `expect: pass`
or `expect: fail`, a `reason` and `checked_on` (the Babel release `ci` served when the entry was
last checked, not the release with a fix), and applies on every target; `ci` is the reference,
so the file is kept such that a run against `ci` is clear and other targets show where they
differ. **After a new Babel release, follow
`docs/release-triage.md`** rather than editing the sheet or the issues; `docs/test-data/README.md`
says why expectations live here. Three rules keep the file from hiding anything:

- **An entry that cannot be applied fails its test; it is never skipped.** A sheet entry carries
  the row's Query ID, Query Label or Preferred ID, because rows are numbered by position; an
  entry that does not match its row, or that says what the sheet or the issue's state already
  says, fails that test with a message naming the entry. For a sheet row this is the
  `expectation_problem` marker plus an autouse fixture in `tests/conftest.py`, and the row gets
  no xfail mark alongside it: a strict xfail would absorb the fixture's failure. The one
  exception is a row that `--category` or `--category-exclude` filters out, which its test
  skips as it skips any other; an unfiltered run, such as the dashboard's, still fails it.
- **An entry that names nothing fails a live test**:
  `test_sheet_expectations_name_rows_with_tests` in `tests/test_environment/test_env.py` and
  `test_issue_expectations_name_collected_issues` in `tests/github_issues/test_github_issues.py`.
- **Never close an issue because its BabelTests pass**, and never add an entry without a
  researched reason (the loader rejects `reason: TODO`). An `expect: pass` entry on an open
  issue is the record that it is waiting to be verified and closed, which is separate work.

**A reason is published.** The dashboard shows every entry's `reason`, `checked_on` and `issue`
on a public page, so write a reason for a reader who has only that page, and never put a
link to either Google Sheet in one: the loader rejects a reason that mentions
`docs.google.com`, which fails the unit test that loads the checked-in file. An `issue:` in a
repository outside the `Repositories` allowlist (a `biothings/` one, say) is shown as text
and not linked.

**Category filtering:** Google Sheet rows have a Category column. The `test_category` fixture (from conftest.py) returns a callable that tests use to `pytest.skip()` rows not matching `--category`/`--category-exclude` filters.

**End-of-run summary:** after pytest's own list of failed tests and just above its final counts line, `pytest_terminal_summary` in `conftest.py` (a `tryfirst` wrapper, so it prints last: a plain hook would land above that list) prints the targets and category filters, a one-line result per service (NodeNorm, NameRes, Other), and a table with a row per target under each service, then under "Other" one per remaining directory of `tests/` with the files it holds. Skipped and xfailed tests (category-filtered rows, known failures) are left out of the rate, which `pass_rate()` keeps to 1–99% unless everything or nothing passed, so 100% means nothing failed; a strict XPASS counts as a failure. It then lists every test that failed, errored or xpassed anywhere, and (with several `--target`s) every test whose outcome differs between targets, grouped by pattern ("failed on dev; passed on prod"), failures first, with each test's full node ID from the target where it went wrong (so it can be found in the log or rerun) and, when there is one, an allowlisted link to the GitHub issue or sheet Source URL behind it. Links come from the dashboard's `annotate_result` in `generate_report.py`, so the two agree: a GitHub issue test links to its issue and a Google Sheet row (`*_from_gsheet.py`, `:row=N`) to its recorded `source_url`, each only if it points into a `Repositories` repo, because this output lands in public Actions logs. `--summary-max-listed` sets how many tests it lists (0 for counts only, -1 for all). `build_summary` in `tests/_pytest_helpers.py` does the counting, reusing `classify_record`/`parse_nodeid` from `generate_report.py` so outcomes are counted the way the dashboard counts them; `render_summary` returns lines of `(text, markup)` segments, which conftest writes through `terminalreporter.write()` so pytest drops the colour for `--color=no`, `NO_COLOR` and piped output. Unit tests compare `plain_text()` of the rendering.

**Test modules:**
- `tests/nodenorm/` — NodeNorm tests (normalization accuracy, preferred IDs/labels, Biolink types, conflation, descriptions, OpenAPI spec, setid endpoint, choosing a Babel release with `babel_version`)
- `tests/nameres/` — NameRes tests (label lookup, autocomplete, Biolink type filtering, blocklist, taxon_specific flag)
- `tests/unit/` (and `tests/github_issues/unit/`) — Offline tests for the library in `src/babel_validation/`: service caching, Google Sheet parsing and downloading, the report generator, the issue parser. Marked `unit`. CI runs `pytest -m unit` on every PR, so it is the marker that makes a test offline, not the directory: `tests/test_cache_dir.py`, `tests/test_environment/test_assertions_docs.py` and the `unit`-marked tests in `tests/test_environment/test_assertions.py` run there too, while the rest of `tests/test_environment/` is live
- `tests/feedback/unit/` — Offline tests for the feedback-triage tool, marked `unit` and kept apart from the library's as its code is
- `tests/nodenorm/by_issue/` — Per-issue regression tests for NodeNorm, one or more GitHub issues each; `by_issue/biothings/` holds those for NodeNorm ES bugs filed in `biothings/NodeNormalizationAPI` and `biothings/pending.api`

### Dashboard Website

- **`website/`** — Astro + Vue site deployed to GitHub Pages
  (https://translatorsri.github.io/babel-validation/). Three pages under one `Layout.astro`
  shell (nav bar, cards on a tinted page, `data-bs-theme` dark mode, all custom CSS in
  `src/styles/theme.css`): `/` renders the environment cards, the promotion-drift panel, the
  overridden-expectations panel and the `/status` matrix from `report.json`; `/results/`
  renders the tests-by-environment matrix behind a sticky filter bar; `/history/` renders
  `history.jsonl` plus a diff against the previous run. Everything about the report that is not markup — link builders, labels,
  the interestingness predicate — lives in `src/reportData.js`. Regenerated daily by `.github/workflows/dashboard.yaml`: pytest per target with
  `--report-jsonl` (a `pytest_runtest_logreport` hook in `tests/conftest.py`), then
  `src/babel_validation/tools/generate_report.py` aggregates the raw outcomes, fetches each
  target's `/status`, and writes both data files into `website/public/data/`. It also reads
  `tests/expectations.yaml` (`--expectations`, by default that path from the repository root)
  and fails rather than write a report without it: every entry goes into the report's
  `expectations` section (`build_expectations()`), and the entry the run applied to a result
  goes on it as `expectation` (`result_expectation()`). That is read, as `release_triage`
  reads it, from the `row_expectation` or `issue_expectation` the test recorded, not from a
  row number or issue id alone: an entry that no longer matches its row, or that repeats an
  issue's state, fails its test and must not be shown as overriding it. `/` lists the issues held open with passing BabelTests and the
  closed ones expected to fail, each with its reason; `/results/` marks an overridden test,
  shows its reason in the expanded row and filters to them with `?exp=1`.
- **`scala-validation/`** — Legacy, unmaintained

### Scratch space

`data/` is gitignored scratch space for investigations: files people send us (an ORION
schema diff, a colleague's message describing a discrepancy), downloaded Babel compendia,
one-off comparison output. Name a subdirectory for the investigation and date
(`data/nodenorm-discrepency-2026sep29/`). Nothing there survives a fresh clone, so anything
worth keeping — what was learned, how to reproduce it — goes into a tracked file: a
regression test, a directory `AGENTS.md` (see `tests/nodenorm/by_issue/biothings/AGENTS.md`
for the NodeNorm ES-vs-Redis investigation notes), or the issue itself.

## Untrusted Input

Most of what this project reads was written by someone else and reviewed by nobody. Treat it as
hostile, not merely as data that might be malformed:

- **GitHub issue bodies** (`src/babel_validation/sources/github/`) — anyone with a GitHub account
  can write one, and we parse it into live NodeNorm/NameRes calls.
- **The Google Sheet** (`src/babel_validation/sources/google_sheets/`) — anyone with edit access.
- **Anything off the network**, including a service's response.
- **Reports in an upstream tracker** (`src/feedback_triage/`) — anyone who can file one, and
  the tracker is private while this repository and Babel's are public. So besides being
  hostile text, a report is confidential: only a link to it and a restatement of the problem
  from what NodeNorm and NameRes return may go into an issue, a commit, a pull request or a
  file here. The queue that quotes reports lives in a private repository cloned under `data/`
  (`docs/feedback-triage.md`).

`tests/targets.ini` is the exception: its URLs and its `Repositories` list are checked-in config,
so they are trusted, and guards belong on what the issue supplies rather than on them.

Every failure mode below was real, and found in this code. These are the shapes to look for.

**A regex over untrusted text can hang the process.** `\s+ .*? \s+` before a literal is three
nested backtracking quantifiers, and matched in cubic time: 53s on an 8KB body, hours at GitHub's
65536-character limit. Avoid adjacent quantifiers that can match the same characters — anchor on
something disjoint, such as a newline or a literal. Note that `pytest --timeout` only wraps test
execution, so anything running at **collection** time has no timeout at all.

**`yaml.safe_load` is not a safe parser, only a non-executing one.** It still resolves anchors,
aliases and merge keys, and PyYAML shares the aliased nodes rather than copying them — so the load
looks cheap and the blow-up lands on whatever formats the result afterwards. 337 bytes became a
25MB error message. Use `_NoAliasSafeLoader` in `sources/github/github_issues_test_cases.py`.

**Format untrusted text with `%r` / `!r`, never `%s` / `{}`.** `repr()` escapes exactly the
characters `str.isprintable()` rejects — ANSI escapes, C0/C1 controls, bidi overrides, zero-width
characters — so it is the whole defence for anything reaching a terminal, a log line or a pytest
ID. Truncate before `repr()`ing anything that might be large: the message is kept in pytest's
report.

**A guard that runs after the value was logged is too late.** Validate at the one choke point that
sees every value before anything formats it. For assertion params that is
`AssertionHandler._rejection()`, because the per-handler CURIE check skips whatever
`curie_params()` excludes and is turned off entirely by `VALIDATE_CURIES = False`.

**`claude -p` reads files that its prompt names, even with `--tools ""`.** Claude Code expands an
`@path` in the prompt itself and attaches the file's contents, so an issue body containing `@.env`
would have put its secrets in front of the model. `draft()` in `tools/draft_assertions.py` shows
what to do before piping outside text to it.

**Never let outside text choose what we fetch.** `get_issues_by_ids()` takes an ID that decides
which repository we read assertions from, and its `[^#]+` group admits slashes — so check the
allowlist *before* the call, or the value reaches the GitHub API as a URL path.

**Fail loudly; skipping looks like passing.** Reject a bad issue rather than silently running a
truncated part of it. The same goes for missing credentials: the GitHub issue tests *skip* without
a token, so a green run may have tested nothing. A search that finds no issue at all, though,
fails the run (`github-search-found-nothing` in `tests/github_issues/conftest.py`), because GitHub
answers some searches it does not accept with an empty result rather than an error.

**The dashboard publishes untrusted text on a public website.**
`src/babel_validation/tools/generate_report.py` is the choke point between the raw pytest
outcomes and `report.json`: it repr-escapes and truncates all text, passes `/status`
responses through a key whitelist, only emits issue ids and source URLs that match the
`targets.ini` `Repositories` allowlist, and withholds blocklist test details entirely (that
sheet may not be public — do not add `ids=` to the blocklist parametrize or link to it).
The entries of `tests/expectations.yaml` go through the same escaping although the file is
checked in, and `result_expectation()` gives a blocklist test none.
Anything that aggregates over `results`, in Python or in the website, must exclude blocklist
rows the same way (in Python, with `is_blocklist()`). The Vue components that render the report have rules of their own, in
`website/AGENTS.md`.

**Never leak the Google Sheet ID or the GitHub token.** The report, the website, and any
Git commit must not contain the test-case sheet's ID or a link to either sheet — casual
observers of the public site must not be able to find them, and the ID is the capability
that grants access (the sheets are shared as "anyone with the link", because the CSV fetch
is unauthenticated). The IDs live only in the `BABEL_VALIDATION_SHEET_ID` and
`BABEL_VALIDATION_BLOCKLIST_SHEET_ID` environment variables (`.env` locally — gitignored —
and repository secrets in Actions), resolved through
`src/babel_validation/sources/google_sheets/resolve_sheet_id()`. Refer to it as the
"Babel Validation Google Sheet"; sheet *content* (row numbers, queried/expected CURIEs and
labels, category, source — often a GitHub issue link) is fine to publish once it passes the
generator's validation. The sheet is expected to be fully replaced by the GitHub issue
system over the next few months, at which point it can be removed from this repo entirely.

The exception is a row's **Source URL**, a free-text cell that could link to another sheet.
A test's own output reaches public Actions logs and the `raw-jsonl` artifact without going
through the generator, so a test uses it only after `validate_source_url()` with the
`repositories_allowlist` fixture, and `TestRow`'s repr and str show it only if it links into
one of the four public repositories in `TestRow.PUBLIC_SOURCE_REPOSITORIES`: pytest's long
traceback prints `test_row = TestRow(...)` for every failure (#197).

**A tool that saves issue text can save a sheet link with it**: issues and their old versions
link to sheets. Pass the output of any tool that may be committed through
`without_google_links()` in `tools/links.py`, which replaces every Google link (a sheet's ID also
works in Drive, API, redirect and percent-encoded links) and the configured sheet IDs with
`GOOGLE-LINK-REMOVED`, then print its `link_warnings()`: one line for each other domain linked
to, and for links to GitHub that may hold a password or token, to be checked before committing.
Pass it the whole output rather than only the parts that came from an issue: a model's answer can
repeat a link. A warning about a link names only its domain, because the
link itself can hold a secret and the warning ends up in logs and transcripts. Do this before the
first commit, because removing a link in a later one leaves it in the history.

**Do not read `.env`, and do not print the variables it sets.** Everything a coding agent
reads goes into a transcript that is stored, replayed and pasted into issues, so `cat .env`,
`Read`ing it, `grep`ping it, `echo $BABEL_VALIDATION_SHEET_ID` or printing a CSV export URL
turns a secret into a logged one. This holds even when the user asks for help with the
values: `env.default` documents every variable, so there is no reason to look at the filled-in
copy. Writing is fine — `cp env.default .env`, or appending a line the user dictates — it is
reading back that leaks. To check whether something is set without revealing it, print a
boolean and nothing else:

```bash
uv run python -c "import os, dotenv; dotenv.load_dotenv(); print('BABEL_VALIDATION_SHEET_ID' in os.environ)"
```

If a value does end up in the transcript, say so plainly rather than carrying on: the sheet is
shared as "anyone with the link", so an exposed ID means re-sharing that sheet under a new ID
and rotating the repository secret.

**A `requests` exception message contains the URL, and the URL contains the sheet ID.** So a
429 or a connect timeout on a sheet download published the capability into a public Actions
log. `fetch_sheet_csv()` catches `RequestException` and re-raises with only the status line —
and with `from None`, because pytest prints an exception chain in full, so a merely-attached
context leaks the original message anyway. Any new outbound call built from a secret needs the
same treatment.

**Caches belong in `cache_dir()`** (`src/babel_validation/core/__init__.py`), a 0700 directory
under the user's home — never a fixed name in the shared temp directory. On a CI runner or a
shared machine anyone can pre-create such a file, and the issue cache decides what a later run
fetches and executes. `cache_dir()` loads `.env` itself (once per process): it used to read
`os.environ` directly, so its answer depended on whether `resolve_sheet_id()` had run yet, and
the two halves of the codebase disagreed about where the cache was.

## Key Dependencies

- Python >=3.11, pytest, requests, pygithub, pyyaml, filelock, python-dotenv (runtime: `[project] dependencies`); deepdiff, openapi-spec-validator, the pytest plugins, ruff, and marimo, matplotlib, numpy, pandas and seaborn for the notebooks in `log-analysis/` (the `dev` dependency group, which `uv sync`/`uv run` install but the wheel does not)
- `uv` 0.4.27 or later for Python dependency management (no requirements.txt — uses pyproject.toml): it is the first release that reads PEP 735 `[dependency-groups]`, where the `dev` group is declared. The `revision` at the top of `uv.lock` does not set the minimum: uv only refuses a lockfile with a higher `version` (https://docs.astral.sh/uv/concepts/resolution/#lockfile-versioning), and a newer uv bumping `revision` is harmless churn

## Testing Patterns

Rules for *writing* tests — fixtures, xfail markers, where a new test goes, what it may
assert — are in `tests/AGENTS.md`. These ones apply whenever you create a test file, validate
an OpenAPI document anywhere in the repo, run the suite, change what it fetches, or file an
issue, so they stay here:

- **A new unit test needs `pytestmark = pytest.mark.unit`, or CI never runs it.** The only pytest
  job in `tests.yaml` is `pytest -m unit`, so an unmarked file is silently deselected — it looks
  like a passing suite while testing nothing. This is not hypothetical: `test_milestones_page.py`
  in #112 had six tests that had never run.
- **Validate an OpenAPI document with `validate(parsed_json, base_uri=url)`, never
  `validate_url(url)`.** `validate_url` re-fetches the URL and reads it as YAML, and YAML 1.1 needs
  both a `.` and a signed exponent in a float — so NodeNorm's `1e-06` parses as the *string*
  `'1e-06'` and the validator reports `'1e-06' is not of type 'number'` against JSON that is
  perfectly valid. The spurious error is also first, so it masks the real one further down the
  document.
- **A red `pytest tests/github_issues` is a finding about Babel, not a defect in this repo.**
  An open issue whose assertions all pass is a strict XPASS, meaning it looks closeable; a
  closed issue with failing assertions means its fix is not deployed or the bug is back. Do
  not "fix" either by editing the assertions, and do not close the issue: record it in
  `tests/expectations.yaml` with a reason (`docs/release-triage.md`), which is how a run
  against `ci` is kept clear. On other targets such results are expected, since entries are
  written for `ci`. Only a hard ERROR (an unknown assertion name, a rejected issue body, an
  entry that repeats the issue's state) is a problem here.
- When checking that a new test really fails without its fix, **clear `__pycache__` between runs**.
  A same-length edit (`%r` for `%s`, say) leaves the source's size unchanged, and if the mtime lands
  in the same granularity the `.pyc` is not invalidated — so the mutation appears to pass a test
  that never saw it.
- **Never put a complete `{{BabelTest|...}}` marker or a fenced `babel_tests:` block into a GitHub
  issue you file** — not even in prose explaining the syntax. `TranslatorSRI/babel-validation` is
  itself in the scanned `Repositories` list, so the harness collects the marker and runs it: an
  issue that merely *describes* an assertion becomes a test of that assertion. Because a new issue
  is open, an assertion that passes then reports as a strict XPASS failure. This is not
  hypothetical — issue #115 was filed with a marker in it and immediately failed the live suite.
  Quote a partial marker instead, dropping the closing `}}`, which the pattern needs to match. A
  one-line ```` ```yaml babel_tests: ``` ```` in prose is already safe: the block pattern requires a
  newline after the key. This is about *describing* the syntax: a block meant to run as a test of the
  issue belongs in its description.
- **To add tests to someone else's issue, follow Babel's rule**,
  [Tests added to someone else's issue](https://github.com/NCATSTranslator/Babel/blob/main/docs/Triage.md#tests-added-to-someone-elses-issue):
  append them below the author's text, leave that text alone, and don't put back tests that someone
  removed. The one thing in the author's text that may change is a BabelTest that can't work as
  written, or whose issue is being closed as a duplicate or not planned. The rule covers every
  repository in the `Repositories` list, this one included, and is kept there because that is where
  such issues are filed and where reporters are sent to read about it. Don't copy it here.
- To check behaviour when no GitHub token is available, run with `GITHUB_TOKEN=` (set but
  empty) rather than unsetting it: `dotenv.load_dotenv()` will not override a key already
  present in `os.environ`, so this defeats the token in the developer's `.env` file
- **Anything fetched at collection time must go through a shared cache.**
  `pytest_generate_tests` runs in *every* xdist worker, so an uncached download is one request
  per worker (8 in `dashboard.yaml` and by default, more with an explicit `-n`), fired simultaneously at an
  unauthenticated endpoint. If one of them fails or comes back different, that worker collects a
  different set of tests and xdist aborts the whole run before executing anything:
  `ERROR gw2 - Different tests were collected between gw0 and gw2`. Use
  `babel_validation.sources.google_sheets.fetch_sheet_csv()`, which caches under a
  `FileLock`, rather than calling `requests.get` from a generate-tests hook. The same failure
  mode reappears if a cache's TTL can expire *during* a run, which is why
  `pytest_configure` deletes `gsheet_*.csv` before collection starts.
- **To tell what a branch changes from what the services did, run it and `main` back to back**
  against the same target, each with `--report-jsonl`, and compare per-test outcomes: the
  live services change between runs, so a result from an earlier day is not a baseline. Run
  `main` from a worktree (`git worktree add <dir> origin/main`) with
  `uv run --env-file <this checkout>/.env pytest tests ...`, because a worktree outside the
  checkout has no `.env` of its own, and `--env-file` loads it without printing it. Give both
  runs the same `PYTHONHASHSEED`: a test that iterates a set can change outcome with it (#193).
