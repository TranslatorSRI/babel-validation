---
name: babel-release-triage
description: Clear the test suite against the ci target after a new Babel release, by triaging failing and unexpectedly passing Google Sheet rows, GitHub issue BabelTests and hand-written tests, and recording each exception in tests/expectations.yaml. Use when asked to triage a Babel release, clear or clean up ci, update tests/expectations.yaml, or work out why the ci column of the dashboard is red.
---

# Babel release triage

The procedure is `docs/release-triage.md`. Read it now and follow it step by step; this file
only adds what an agent gets wrong without being told. `docs/test-data/README.md` explains why
expectations are kept in `tests/expectations.yaml`.

## Before anything else

- Read the root `AGENTS.md` section "Untrusted Input" and `tests/AGENTS.md`.
- **Never read `.env` or print a variable it sets.** Check that a variable is set with the
  boolean one-liner in `AGENTS.md`.
- Keep run output in `data/triage-<release>/`, which is gitignored.

## Hard limits

- **Never close an issue**, however many of its BabelTests pass. An open issue whose assertions
  all pass gets an `expect: pass` entry and nothing else.
- **Ask before any write to GitHub**: editing an issue body, commenting, reopening, filing. Draft
  the text and show it. A draft must not contain a complete BabelTest marker or a fenced
  `babel_tests:` block (`AGENTS.md`, "Testing Patterns").
- **Never make a test green by weakening it**: no editing an issue's assertions, no bare
  `xfail`, no entry without a researched reason.
- Blocklist tests are counted by the triage command and never described. When reading a JSONL
  file yourself, filter them out first (`is_blocklist()` in
  `src/babel_validation/tools/generate_report.py`) rather than printing raw records.

## Working method

1. Run steps 1 and 2 of the runbook, then group the failures by likely cause before
   researching any of them: a release usually has a handful of causes behind dozens of rows.
2. For each group, confirm the cause against the live services on both NodeNorm backends
   (`ci` and `dev`), and find the upstream issue with `gh` (every search needs `is:issue` or
   `is:pull-request`).
3. Write the entries, one reason per cause, then rerun and check with `--baseline` that the
   only outcomes that changed are the ones the entries were meant to change.
4. Report to the user, separately from what was done: causes with no upstream issue yet (with
   a draft for each), closed issues whose bug looks like it is back, and anything red that was
   left red on purpose.
