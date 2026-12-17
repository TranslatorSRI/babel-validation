# Where test data lives

Design notes on where this project's test cases and their expectations are kept, written when
`tests/expectations.yaml` was added. It describes the arrangement now, where it is expected to
go, and how we would tell that the current arrangement was a mistake. `docs/release-triage.md`
is the procedure that uses it.

## Two different kinds of statement

A test case mixes two claims that have different owners and change at different times:

1. **What should be true**: "MESH:D014867 and CHEBI:15377 are the same concept." This belongs
   to whoever reported or decided it, and changes only when they change their mind.
2. **What a deployment currently does**: "on `ci`, serving Babel 2026jul22 through NodeNorm ES
   1.2.0, that does not hold yet." This changes with every Babel release and every service
   deployment, and only this repository knows the deployments.

The Babel Validation Google Sheet's "expected to pass" cell per service holds the second kind
of statement inside a record of the first kind, with no reason beside it. An issue's open or
closed state is used the same way: open means "expected to fail". Neither can say "the
assertions pass, but nobody has checked the whole issue yet" or "closed, and the fix is merged,
but it is not in the release `ci` serves".

**A test case lives with whoever owns the claim; what currently passes where lives here.**

## Now

- Test cases stay where they are: rows in the Google Sheet, BabelTests in issue bodies, and
  hand-written tests under `tests/`.
- Where `ci` does something other than what a row's cell or an issue's state says, an entry in
  `tests/expectations.yaml` says so, with a reason and the Babel release it was recorded
  against. The sheet and the issues are not edited to match a release.
- Entries are keyed by what exists today: a sheet row by its number (plus its Query ID, Query
  Label or Preferred ID, checked on every run, because rows are numbered by position), an issue
  by `org/repo#number`.
- One file covers every target, with `ci` as the reference. Per-target entries were left out
  deliberately: a difference between `ci` and another target is the thing the suite is meant to
  show, not something to record away.
- The [dashboard](https://translatorsri.github.io/babel-validation/) shows the entries. Its
  first page lists the issues held open with passing assertions, which is the list of issues
  waiting to be verified and closed, and the closed issues expected to fail, each with its
  reason; the results page marks every overridden test and gives the reason beside it. So a
  reason is read by people who have never opened the file.

## Next

- **Sheet rows move out of the sheet**: into issue BabelTests (#184), into a YAML file in this
  repository (#149), or alongside test cases brought in from other teams (#151). When a row
  moves, its entry is re-keyed from `row` to whatever identifies the case there: `(source, id)`
  for a record in a file, or one assertion of an issue (#183) rather than the whole issue.
- **Babel carries a build-time copy** of the issue assertions (`tests/babel_tests/<issue>.yaml`,
  NCATSTranslator/Babel#1294). If each records the pull request that fixed it, then "the fix is
  merged but not built yet", which is five of the first nine issue entries here, could be
  computed from a target's `babel_version` instead of being written by hand.

## Later

- Checks over a whole compendium (no CURIE in two cliques, no two cliques with one leader)
  belong in Babel's own build (NCATSTranslator/Babel#1312), where they fail before a release
  exists. Many of the first entries in `tests/expectations.yaml` are single rows that such a
  check would have caught at once.
- This repository keeps what only a deployed service can show: differences between backends,
  ranking, API shape, and what has been promoted where.

## How we would know this was a bad way to do it

- **Entries keep failing their row match.** If the sheet is renumbered often, the fingerprint
  check turns every insertion into a round of fixing `row:` values, and the entries should be
  keyed by something stable sooner than planned (or the rows moved out of the sheet first).
- **Entries pile up with thin reasons.** A file that grows every release and is never pruned is
  a list of ignored failures. `checked_on:` is there so old entries can be found and re-examined.
- **People are misled by the sheet.** A row whose cell says "expected to pass" while an entry
  here says otherwise is confusing to someone who only reads the sheet. If that happens in
  practice, the sheet needs a column that says "overridden", or the cell has to be edited after
  all.
- **The reference drifts.** If `ci` stops being the system that is promoted to `test` and
  `prod`, entries recorded against it describe the wrong thing.
