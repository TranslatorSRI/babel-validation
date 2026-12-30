# Clearing the suite on `ci` after a Babel release

Every Babel release changes what NodeNorm and NameRes return, so Google Sheet rows and issue
BabelTests change outcome: rows that passed fail, known failures start passing, a closed issue's
assertions fail because its fix is not in the release, an open issue's assertions all pass.

The `ci` target (NodeNorm ES and NameRes Solr, the system that is promoted to `test` and `prod`)
is the reference. This procedure gets a run against it down to nothing failed and nothing
unexpectedly passing, with a written reason for every exception. Once `ci` is clear, anything
red on another target is a difference between that target and `ci`: an older Babel release, an
older service version, or the other backend (NodeNorm Redis on `dev` and `exp`, NameRes ES on
`ci-nameres-es`). That is the point of doing it.

Do it when `ci` starts serving a new Babel release (its `babel_version` on the
[dashboard](https://translatorsri.github.io/babel-validation/) changes), and again whenever the
`ci` column has drifted from clear.

## What you may change, and what you may not

| | |
| --- | --- |
| **Change** | `tests/expectations.yaml`: add an entry, delete an entry. |
| **Change** | A hand-written test under `tests/`, when the data it pinned legitimately changed, or to add a strict xfail or a version gate for a bug that has an issue. |
| **Do not** | Close an issue because its BabelTests pass. Passing assertions do not show the whole issue is fixed, and the issue may have an upstream report (in the Translator Feedback repository, for one) that has to be closed with it, with evidence. Add an `expect: pass` entry; closing is a separate piece of work. |
| **Do not** | Edit an issue's assertions, or a sheet row, so that it goes green. |
| **Do not** | Add an entry without finding out why. `reason: TODO` is rejected on purpose. |
| **Do not** | Edit, comment on, reopen or file a GitHub issue without the maintainer's say-so. Draft it and ask. |
| **Do not** | Read `.env` or print what it sets (see "Untrusted Input" in `AGENTS.md`). |

## Steps

### 1. Run `ci` and keep the results

```shell
mkdir -p data/triage-<release>
PYTHONHASHSEED=0 uv run pytest tests --target ci -m "not unit" \
    --report-jsonl data/triage-<release>/before.jsonl
```

About two minutes. `data/` is gitignored scratch space. The run needs `GITHUB_TOKEN` and
`BABEL_VALIDATION_SHEET_ID` (`env.default` describes them); without the token the issue tests
skip, and the run looks clearer than it is. `PYTHONHASHSEED=0` keeps runs comparable (#193).

The daily dashboard workflow keeps the same file for every target for 14 days, if a local run
is not possible: `gh run download <run-id> --name raw-jsonl`.

### 2. Triage it

```shell
uv run python -m babel_validation.tools.release_triage \
    --jsonl data/triage-<release>/before.jsonl --target ci
```

It sorts every test that failed, errored or unexpectedly passed into the sections below and
ends with proposed entries for `tests/expectations.yaml`, each with `reason: TODO`. It exits 0
when the target is clear. Each test records the entry its run applied (`row_expectation`,
`issue_expectation`), and the triage compares that with the current file, so triaging a run
again after editing the file does not propose what you have already added or deleted. A run
made by a suite too old to record `row_expectation` gets a warning at the top: rerun it. Its output can contain sheet content and issue text, so treat it as
you would the test log: it is escaped and has no blocklist details, but it is not something to
paste into a public issue wholesale.

| Section | What it means | What to do |
| --- | --- | --- |
| Sheet rows that fail but are expected to pass | The sheet says `y`; the row fails on `ci`. | Find out why (step 3), then add an `expect: fail` entry with that reason. |
| Sheet rows that pass but are expected to fail | The sheet says not-`y`; the row passes on `ci`. | Add an `expect: pass` entry saying what fixed it. |
| Sheet rows that already have the entry they call for | The run used an older `tests/expectations.yaml` than the current one, as the dashboard's `raw-jsonl` does. | Nothing, once a rerun with the current file confirms it. |
| Open issues whose assertions all pass | The issue looks closeable. | Add an `expect: pass` entry. **Do not close the issue.** The `expect: pass` issue entries are the list of issues waiting to be verified and closed. |
| Closed issues with a failing assertion | Either the fix was merged after this Babel release was built, or the bug is back. | Compare the fixing PR's merge date with the release date. Not built yet: an `expect: fail` entry naming the PR. Back: tell the maintainer; reopening is their decision. |
| Issues that already have the entry they call for | As for sheet rows: the run used an older `tests/expectations.yaml`. | Nothing, once a rerun with the current file confirms it. |
| Rows and issues that passed under an `expect: pass` entry and fail again | A regression: an earlier release fixed them and this one broke them. | Find out what changed and tell the maintainer, with a drafted comment for the issue (for a row, its Source issue). Then delete the entry. Deleting it alone turns the failure into an expected XFAIL, and nobody hears of the regression. |
| Entries in tests/expectations.yaml to delete | An `expect: fail` entry's override no longer holds: the row or issue now passes, as its own source says it should. Or the entry says what the sheet or the issue's state already says, which fails the test. | Delete the entry. |
| Entries deleted since this run | The run applied an entry that the current file no longer has, which is what the outcome called for. | Nothing, once a rerun with the current file confirms it. |
| Sheet rows that failed before they ran | Usually an entry that no longer matches its row, because rows were inserted or deleted above it. | Find the row's new number from the query in the entry, and fix `row:`. |
| Issue tests that failed without reaching a failing assertion | An assertion the issue body gets wrong, an entry that repeats the issue's state, or an outage. | Fix the entry; for an issue body, ask before editing it. |
| Other tests | Hand-written tests. | Read each one (step 4). |

### 3. Find the reason for each row

An entry's reason should let the next person decide, a release later, whether it still holds.
Places to look, roughly in order of how often they answer the question:

- **The row's Source URL** (printed beside the row): often an issue that is still open, or was
  closed by a fix that is not in this release.
- **The other backend.** Run the suite against `dev` as well (NodeNorm Redis, usually the same
  Babel release): `pytest tests --target ci --target dev -m "not unit"` ends with a list of
  every test whose outcome differs between the two. A row that fails on both is about Babel's
  data; one that fails only on `ci` is about NodeNorm ES.
  `tests/nodenorm/by_issue/biothings/AGENTS.md` has notes on telling the two apart.
- **Babel's own reports** for the release, under
  `https://stars.renci.org/var/babel_outputs/<release>/reports/duckdb/`: duplicate CURIEs and
  duplicate clique leaders account for many rows at once.
- **The service's version** on the dashboard's `/status` matrix, against the release that fixed
  the bug.

To learn what a row would do with a different cell, run the test's body over a changed copy of
the row rather than editing the sheet. This asks whether row 152 would pass with
`drug_chemical` in its Conflations cell:

```python
# uv run python this-file.py, from the repository root
import dataclasses

from babel_validation.core.testrow import TestRow
from babel_validation.sources.google_sheets.google_sheet_test_cases import GoogleSheetTestCases
from tests.nodenorm.test_nodenorm_from_gsheet import test_normalization

row = TestRow.from_data_row(GoogleSheetTestCases().rows[152 - 2])  # sheet row 152
changed = dataclasses.replace(row, Conflations={"drug_chemical"})
for url in ("https://nodenorm-es.ci.transltr.io/", "https://nodenormalization-sri.renci.org/"):
    # Raises AssertionError, with the test's own message, if the changed row would fail.
    test_normalization({"NodeNormURL": url}, changed, lambda category: True, lambda *args: None, frozenset())
```

Group rows that share a cause and give them the same reason and `issue:`. If the cause has no
issue yet, say "not yet reported" in the reason and bring it to the maintainer; a later
triage can then add the `issue:`.

An entry looks like this (the fields are described in
`src/babel_validation/core/expectations.py`):

```yaml
google_sheet:
  nodenorm:
    - row: 318
      query_id: "MESH:C000001"      # must match the row, so a renumbered sheet fails loudly
      expect: fail
      reason: >-
        Why, in a sentence or two that will still make sense next release.
      issue: NCATSTranslator/Babel#276
      checked_on: 2026jul22         # the Babel release ci served when this entry was last checked
github_issues:
  - issue: NCATSTranslator/Babel#900
    expect: pass
    reason: >-
      Every assertion passes on 2026jul22; held open until the whole issue is verified.
    checked_on: 2026jul22
```

Entries apply on every target, not only `ci`. An `expect: fail` row that passes on `dev` is a
strict XPASS there, which is the signal that the two differ.

### 4. Hand-written tests

A test under "Other tests" needs reading. Which of three things it is decides the change:

- **The data legitimately changed** (a clique gained a description, two concepts stopped being
  conflated): update what the test pins. Say in a comment why it pins what it does now (a
  value the obvious choice lacks, say), and in the commit message what it replaced. Check
  the replacement on both NodeNorm backends.
- **A bug in a service**: a strict xfail with a narrow `raises=` and the issue's URL, on the
  targets that have the bug (`tests/AGENTS.md` has the pattern). No issue yet means drafting one
  for the maintainer, and saying "not yet reported" in the reason meanwhile.
- **Fixed in a newer service version than the target runs**: a version gate, with
  `nodenorm_version()` or `nameres_version()` from
  `src/babel_validation/services/service_checks.py`.

Check for an open PR that already touches the test before changing it (the command is in
`AGENTS.md`, "Open pull requests").

### 5. Run it again

```shell
PYTHONHASHSEED=0 uv run pytest tests --target ci -m "not unit" \
    --report-jsonl data/triage-<release>/after.jsonl
uv run python -m babel_validation.tools.release_triage \
    --jsonl data/triage-<release>/after.jsonl --target ci \
    --baseline data/triage-<release>/before.jsonl
```

`--baseline` lists every test whose outcome changed between the two files. Use it, or
`classify_record()` from `generate_report.py`, rather than reading a record's `outcome`
yourself: an xfailed test is written as `"outcome": "skipped"` with `"wasxfail": true`, a test
has one record per phase (`when`), and its node ID is the `id` field. Each change should
be one you made: `failed → xfailed` for an `expect: fail` entry, `xpassed → passed` for an
`expect: pass` one. Anything else changed on the service between the runs.

### 6. Review old entries

The run itself reports an entry that stopped holding, but not one whose reason has gone stale
while the outcome stayed the same. So when the release changes, read through the entries whose
`checked_on:` is an older release: check that the issue each names is still the reason, and update
`checked_on:` on the ones you confirmed. `checked_on:` records when an entry was last known to hold,
not the release that has, or will have, a fix. An entry that names a merged fix which this release
includes, and yet still fails, is a finding: the fix did not work.

### 7. Read the other targets

With `ci` clear, the same triage on another target's file (`--target dev`) lists exactly where
that target differs from `ci`, in a single section, "Where dev differs from ci". It proposes no
entries and lists none to delete on any target but `ci`: entries apply on every target, so
an `expect: fail` entry for an ES bug fails as a strict XPASS on `dev`, and deleting it would turn
`ci` red. These are what to report instead: a fix that has not been promoted, a NodeNorm Redis or
NameRes ES discrepancy that needs an issue or a `by_issue/` test.

## When Retriever's knowledge graphs change

NodeNorm and NameRes serving a Babel release does not put it in Translator's results: those come
from knowledge graphs normalized when they were built, weeks or months later. `dev`, `ci`, `test`
and `prod` each have a Retriever that says which release each graph is on, and
`tests/retriever_graphs.yaml` records it. This is separate from a Babel release, and can happen at
any time, in one environment at a time.

```shell
uv run pytest tests/retriever --target dev --target ci --target test --target prod
```

- **`test_graphs_are_on_the_expected_babel_releases` fails**: new graphs were deployed. Read the
  differences before accepting them, because graphs can move to an *older* release, which takes
  away fixes that users could see. Then paste the entry the failure prints over that target's.
- **`test_graphs_are_all_on_one_babel_release` fails**: the graphs are on more than one release, so
  a node's name and equivalent identifiers depend on which graph it came from. Look for an issue
  about it (NCATSTranslator/translator-ingests#612 was the first), or draft one for the maintainer,
  and name it as that target's `known_mix`.
- **The same test reports an XPASS**: the mix is gone from that target. Delete its `known_mix`.
- **`test_every_graph_names_its_babel_release` fails**: Retriever is down, or its metadata has
  changed shape (`src/babel_validation/services/retriever.py` describes the shape it reads).

Graphs that are all on one release older than NodeNorm's fail nothing: that is the usual state
after a Babel release. The dashboard's Environments table shows it.

## When this goes wrong

- **Many "failed before they ran" rows at once**: someone inserted or deleted rows in the sheet.
  Each message names the entry and what the row now holds. Every entry below the change is off
  by the same amount, so work out which rows went or came and shift the entries by that, then
  let the run confirm each one. Don't move an entry to the first row its query matches: some
  rows repeat a neighbour's Query ID and Preferred ID, and an entry that carries only one of
  them matches both. Fix it on the branch the other open branches are stacked on, and merge
  that into them: the sheet is live, so every branch with the file fails until it has the fix.
- **`tests/test_environment/test_env.py::test_sheet_expectations_name_rows_with_tests` fails**:
  an entry names a row that has no test at all: a blank row, or one past the end of the sheet.
  Every other row gets a test in both services.
- **`test_issue_expectations_name_collected_issues` fails**: an entry names an issue the search
  no longer finds, for example because its BabelTests were removed from the body.
- **The triage command exits 2**: the JSONL has no results for that target; check `--target`.
