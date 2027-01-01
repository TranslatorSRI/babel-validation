# Babel Validator

This repository has several tools for validating the outputs from
[Babel](https://github.com/TranslatorSRI/Babel) runs, which are the
underlying data used for the Translator
[Node Normalization](https://nodenorm.transltr.io/docs) and
[Name Resolver](https://name-lookup.transltr.io/docs) services.

## PyTest

The best tests in this repository are Python tests stored in the [`./tests`](./tests/) folder.
This includes both unit tests as well as "Google Sheet"-based tests, which use the shared
Babel Validation Google Sheet containing facts that we can use to test a NodeNorm instance.
The sheet's ID is deliberately not checked in: copy [`env.default`](./env.default) to `.env`
and fill in `BABEL_VALIDATION_SHEET_ID` (ask a maintainer for the ID; in GitHub Actions it
comes from a repository secret of the same name). `env.default` documents every variable
this repository reads, and what each one turns on.

The offline subset needs no services at all and runs in a couple of seconds:

```shell
$ uv run pytest -m unit
```

These are the tests marked `unit`, wherever they are: most are in [`./tests/unit`](./tests/unit/),
covering the library in `src/babel_validation/`, but others sit beside the code they test, such as
[`./tests/github_issues/unit`](./tests/github_issues/unit/) and [`./tests/test_environment`](./tests/test_environment/).
The marker, not the directory, is what decides whether a test is offline, so a new offline test needs
`pytestmark = pytest.mark.unit` wherever you put it.
They are what GitHub Actions runs on every pull request, alongside `ruff check` and `ruff format --check`.
Everything else needs a live NodeNorm or NameRes, and is run on demand against a chosen target.

To run those, you need to [install `uv`](https://docs.astral.sh/uv/getting-started/installation/) 0.4.27 or later
(the first release that reads the `[dependency-groups]` table in `pyproject.toml`, where the test and formatting
tools are listed; `uv self update` upgrades a standalone install).
You can then use `uv` to run the tests. The file [`tests/targets.ini`](./tests/targets.ini) allows you to
control which NodeNorm instance is tested. The `[DEFAULT]` section applies defaults for all the environments.
Tests run in parallel by default, one worker per core up to 8 (`-n auto` in `pyproject.toml`). Pass
`-n 16` for a fixed number of workers, or `-n 0` to run in one process; `--pdb` turns parallelism off by
itself. To turn it off, use `-n 0` rather than `-p no:xdist`, which fails on the `-n auto` default.
For example, to run all the tests on the `dev` instance, you can use `--target`:

```shell
$ pytest --target dev
============================= test session starts ==============================
platform darwin -- Python 3.13.3, pytest-8.3.3, pluggy-1.5.0
testing target 'dev': {'nodenormurl': 'https://nodenormalization-sri.renci.org/', 'nameresurl': 'https://name-resolution-sri.renci.org/', 'namereslimit': '20', 'nameresxfailifintop': '5'}
included categories: set()
excluded categories: set()
rootdir: /Users/gaurav/Developer/translator/babel-validation
collected 4338 items 
[...]
```

Google Tests have a `Category` column. To filter based on this column, you can
specify a `--category` on the command line.

```shell
$ pytest --target dev --category "Unit Tests" tests/nodenorm/test_nodenorm_from_gsheet.py
==================================================================== test session starts ====================================================================
platform darwin -- Python 3.13.3, pytest-8.3.3, pluggy-1.5.0
testing target 'dev': {'nodenormurl': 'https://nodenormalization-sri.renci.org/', 'nameresurl': 'https://name-resolution-sri.renci.org/', 'namereslimit': '20', 'nameresxfailifintop': '5'}
included categories: {'Unit Tests'}
excluded categories: set()
rootdir: /Users/gaurav/Developer/translator/babel-validation/tests
configfile: pytest.ini
collected 2010 items                                                                                                                                        

tests/nodenorm/test_nodenorm_from_gsheet.py sssssxsssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss.ss.x.....sssssssssssssssssssss.ssssss [  5%]
ssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss...........ssss.....ss.........s...x..sxsssssssssss.ssssss..sssssssssssssssssss [ 12%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 20%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 27%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 34%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 42%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 49%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 57%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 64%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 71%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 79%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 86%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss [ 94%]
sssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssssss                                 [100%]

======================================================= 41 passed, 1965 skipped, 4 xfailed in 10.11s ========================================================
```

### GitHub issue tests

Assertions can also be embedded directly in GitHub issue descriptions (comments are not read) — see
[`src/babel_validation/assertions/README.md`](./src/babel_validation/assertions/README.md)
for the syntax and the available assertion types. The repositories scanned for them are
listed under `Repositories` in the `[DEFAULT]` section of
[`tests/targets.ini`](./tests/targets.ini).

Issue bodies are untrusted input, so the harness caps what one issue may contain — 100
assertions, 1,000 params lists, 1,000 parameters, 1,000 characters per parameter — and
rejects YAML anchors, aliases and duplicate keys. An issue over a cap fails loudly rather
than running part of itself; split it into several issues. The caps are listed in
[`src/babel_validation/assertions/README.md`](./src/babel_validation/assertions/README.md).
`--issue` resolves only within the configured `Repositories`, so a run can never be pointed
at assertions from somewhere else.

Beware when *discussing* the syntax in an issue: a complete `{{BabelTest|...}}` marker is
picked up wherever it appears, backticks included, and an unrecognised assertion name fails
the run rather than being ignored. Quote a partial marker instead — the pattern needs the
closing `}}` to match.

```shell
$ pytest tests/github_issues --target dev                       # every issue carrying assertions
$ pytest tests/github_issues --target dev --issue 'org/repo#42' # just one (also 'repo#42' or '42')
```

These tests need a `GITHUB_TOKEN`, in the environment or in a `.env` file. Without one they
**skip rather than fail**, so a run can look green having tested nothing. Generate a
[personal access token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens);
inside a GitHub Action, use the
[automatic `GITHUB_TOKEN`](https://docs.github.com/en/actions/security-for-github-actions/security-guides/automatic-token-authentication)
instead.

The token is not needed for authentication as such — every repository we scan is public, and
both the single-issue and search endpoints answer unauthenticated requests. It is needed for
the [rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api):

| | Unauthenticated | With a token |
| --- | --- | --- |
| Core | 60 / hour, **per IP** | 5,000 / hour |
| [Search](https://docs.github.com/en/rest/search/search) | 10 / minute | 30 / minute |

Discovery is search-bound, not core-bound: two searches per configured repository (one per
trigger keyword, plus a request per extra page of results), and then no core request at all,
because a search result already carries the issue `body` and `html_url` the harness needs.
Scanning the five configured repositories currently finds 96 issues for zero core requests.

Core requests are spent re-hydrating issues one at a time, which happens whenever the cached
ID list is reused instead of the search being repeated — notably in every `pytest-xdist`
worker after the first. That path costs one request per issue per worker, so an
unauthenticated run would exhaust the 60/hour core budget well before finishing.

`GET /rate_limit` reports what is left without itself counting against the limit
([docs](https://docs.github.com/en/rest/rate-limit/rate-limit)). Note that the search window
resets every 60 seconds, so its counter is often back at zero by the time you look:

```shell
$ curl -s -H "Authorization: Bearer $GITHUB_TOKEN" https://api.github.com/rate_limit
```

### After a Babel release

A new Babel release changes which Google Sheet rows and which issues' assertions pass. Neither
the sheet nor the issues are edited to match it. Where the `ci` target does something other
than what a row's "expected to pass" cell or an issue's open/closed state says, an entry in
[`tests/expectations.yaml`](./tests/expectations.yaml) says so, with a reason: an `expect: fail`
on a row that fails for a known cause, an `expect: pass` on an open issue whose assertions pass
but which has not been verified and closed yet. A run against `ci` is kept clear this way, so
that anything red on another target is a difference from `ci`.

```shell
$ uv run pytest tests --target ci -m "not unit" --report-jsonl data/ci.jsonl
$ uv run python -m babel_validation.tools.release_triage --jsonl data/ci.jsonl --target ci
```

The second command sorts everything that failed or unexpectedly passed by what to do about it,
and proposes the entries. The [dashboard](#the-dashboard-website) lists the entries: the
issues held open although their assertions pass, the closed ones expected to fail, and the
reason beside every overridden test. [`docs/release-triage.md`](./docs/release-triage.md) is the whole
procedure, and [`docs/test-data/README.md`](./docs/test-data/README.md) explains why
expectations are kept in this repository.

#### Who wrote each assertion

An issue's author is whoever reported the problem; who turned the report into a test is in the
issue's edit history. `assertion_authors` reads that history for every issue and pull request
that carries an assertion, and writes one JSON record for each: who opened it, who first put an
assertion in it and when, every later change to its assertions with the claims it added and
removed (`assertion_history`), and, where the assertion was added later, the report as it stood
before. Those report-and-assertion pairs are what an automatic way of drafting assertions from
reports would be measured against.

```shell
$ uv run python -m babel_validation.tools.assertion_authors \
    --targets-ini tests/targets.ini --out data/assertion-authors/assertion-authors.json
```

It prints the counts and writes the records, with issue titles and bodies, to `--out`; `data/`
is gitignored. Google links are replaced in the records, because one can hold a sheet's ID, and each
other domain they link to gets one warning, as do links to GitHub that may hold a password or token, to
check before sharing the file. The comment at the top of
[`assertion_authors.py`](./src/babel_validation/tools/assertion_authors.py) says what the fields
and counts do and do not mean.

#### Can a model draft the assertion from the report?

`draft_assertions` takes those report-and-assertion pairs, gives each report to a language model
through Claude Code (`claude -p`, with every tool turned off, so it cannot query NodeNorm or
NameRes), and compares the draft with the assertions the issue carries today: whether it parses,
which claims and CURIEs it shares, and which CURIEs it took from somewhere other than the report.
CURIEs that differ only in case or percent-encoding count as the same, with a warning, so that the
issue's assertions can be corrected.

```shell
$ uv run python -m babel_validation.tools.draft_assertions \
    --authors data/assertion-authors/assertion-authors.json \
    --out data/draft-assertions/draft-assertions.json --model claude-opus-5-5
```

It needs Claude Code installed and signed in, and prints a summary of the counts. To compare the drafts of
an earlier run again without asking the model, after a change to the comparison or to the issues'
assertions, add `--rescore` and that run's output. Claude Code
tells the model your account's email address, which a report could get it to repeat, so read
`--out` before sharing it. The counts are exact matches only: a draft can say the same thing with an equivalent identifier, or be right
where the hand-written assertion is wrong, so read the pairs where the two disagree before
reporting a score. The comment at the top of
[`draft_assertions.py`](./src/babel_validation/tools/draft_assertions.py) says what else the
comparison does not show.

[`docs/draft-assertions/`](./docs/draft-assertions/README.md) keeps the runs worth recording, each in a
directory of its own named for its date, with the `--authors` file it read. The first is
[the run of 2026-12-22](./docs/draft-assertions/2026dec22/README.md).

Whether a draft is any good, rather than whether it agrees with the maintainer, is for a person to judge.
`review_drafts` lists every statement that the maintainer or a model made about each report in one CSV, with
whether it passes on each Babel release that NodeNorm ES holds or that was restored from backup, and works out from the verdicts how many of a
model's assertions follow from the report and how many it missed. That run's page says
[how to review them](./docs/draft-assertions/2026dec22/README.md#judging-each-assertion) and how to add another model, and
[`curation.md`](./docs/draft-assertions/2026dec22/curation.md) summarises the verdicts so far.

## Use as a library

Other repositories can install `babel_validation` to run the BabelTest assertions written in
GitHub issues (the `{{BabelTest|...}}` and ```` ```yaml babel_tests: ```` syntax, described in
[`assertions/README.md`](./src/babel_validation/assertions/README.md)). Reading issues needs a
GitHub token.

```shell
$ uv add --dev "babel-validation @ git+https://github.com/TranslatorSRI/babel-validation"
```

**Run every issue's tests against a chosen NodeNorm/NameRes pair**, and see which issues look
closeable, due to be reopened, or in need of a look:

```python
from babel_validation import CachedNameRes, CachedNodeNorm, GitHubIssuesTestCases, run_issue_tests

cases = GitHubIssuesTestCases(github_token, ["NCATSTranslator/Babel"])
reports = run_issue_tests(
    cases,
    nodenorm=CachedNodeNorm.from_url("https://nodenorm.transltr.io/"),
    nameres=CachedNameRes.from_url("https://name-lookup.transltr.io/"),
)
for r in reports:
    if r.closeable:
        print(f"{r.issue_id} now passes; consider closing it ({r.url})")
    elif r.reopened:
        print(f"{r.issue_id} fails again; consider reopening it ({r.url})")
        for failure in r.failed_results:
            print(f"    {failure.assertion}: {failure.message!r}")
    if r.needs_attention:
        print(
            f"{r.issue_id} needs a look ({r.url}): error={r.error!r}, "
            f"unknown assertions={r.unknown_assertions!r}, tested nothing={r.tested_nothing}"
        )
```

**Check a draft before posting it**, with the same parser and limits an issue body gets:

```python
from babel_validation import parse_babel_tests

for assertion in parse_babel_tests(open("draft.md").read(), source_id="draft.md"):
    ...  # assertion.run(nodenorm, nameres) yields TestResults
```

**Run the assertions against your own data** (a pipeline checking its output before it reaches
NodeNorm, say): each `Assertion` has the assertion's name, its param sets and the issue's state.

```python
from babel_validation import split_conflations

for issue in cases.get_issues_with_tests():
    for assertion in cases.get_test_issues_from_issue(issue):
        # assertion.assertion: "Resolves", "HasLabel", ...; assertion.issue_state: "open" or "closed"
        for param_set in assertion.param_sets:
            params, conflations = split_conflations(param_set)
            ...  # check params against your local data
```

`conflations` is the set of conflations the test asks for, empty if it asks for none, or `None` if it
doesn't say, which for a NodeNorm assertion means both
([Choosing Conflations](./src/babel_validation/assertions/README.md#choosing-conflations)).

Messages in the results come from issue bodies and service responses, which nobody reviews, so
format them with `!r` before they reach a terminal or a web page.

## Log Analysis

Two marimo notebooks analyse request logs: `log-analysis/nodenorm/analyze_nodenorm_logs.py` for
NodeNorm and `log-analysis/nameres/analyze_nameres_logs.py` for NameRes autocomplete lookups. Each
reads every log export in its service's directory under `data/log-analysis/`, which is gitignored,
and its first cell or the README beside it says how to get the logs. Open one with
`uv run marimo edit <notebook>`.

## The dashboard website

The Astro site in `website/` is deployed to https://translatorsri.github.io/babel-validation/.
It shows the results of running this test suite against every environment in
`tests/targets.ini`, alongside each environment's `/status` information (Babel version,
database sizes, NameRes latency). Because test expectations are pinned to the environment
where a new Babel version lands first, environments are not expected to all be green — the
dashboard's purpose is to show *which* issues are visible in *which* environment.

The `.github/workflows/dashboard.yaml` workflow regenerates and deploys it daily (or on
manual dispatch): it runs pytest per target with `--report-jsonl`, turns the raw outcomes
and `/status` responses into `report.json` and `history.jsonl` with
`babel_validation.tools.generate_report`, and publishes the built site to the
`gh-pages` branch.

The Vue components' client-side logic (URL round-tripping, filtering, pagination, the
odd-one-out shading, the drift grouping, and the withholding of blocklist detail) has vitest
tests in `website/test/`, run by `npm test` and by the Tests workflow.

To work on the site against the data the live dashboard is showing, download the published
`report.json` and `history.jsonl` instead of generating them (both land in
`website/public/data/`, which is gitignored):

```shell
$ cd website && npm install && npm run fetch-data && npm run dev
```

To regenerate it locally against a couple of environments:

```shell
$ uv run pytest tests/nodenorm/test_nodenorm_from_gsheet.py tests/nameres/test_nameres_from_gsheet.py \
      --target dev --target prod -n 8 --report-jsonl raw/local.jsonl
$ uv run python -m babel_validation.tools.generate_report --raw-dir raw \
      --targets-ini tests/targets.ini --out-dir website/public/data
$ cd website && npm install && npm run dev
```

## The Babel Validator in Scala

An initial version of the Babel Validator was written in Scala, but this is no longer being maintained.
It is available in the `scala-validation/` directory.

### Subcommands supported by Babel Validator

The main Babel Validator 

### diff

```shell
$ sbt diff {latest Babel output} {earlier Babel output} --n-cores {number of cores} --output {output directory for Diff files}
```

Generates a list of differences between two versions of Babel outputs.
