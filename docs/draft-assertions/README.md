# Runs of draft_assertions

[`draft_assertions`](../../src/babel_validation/tools/draft_assertions.py) measures how well a language model
can turn a bug report into BabelTest assertions ([below](#can-a-model-draft-the-assertion-from-the-report)).
Each run worth keeping has a directory here, named for the date it ran, with a page saying what was run and
what it showed.

| Run | What it was |
|---|---|
| [2026dec22](./2026dec22/README.md) | Claude Opus 5.5 and Claude Sonnet 5.5, on 44 reports |

**Put a new run in a new directory, and don't replace an old run's inputs or drafts with newer ones.** A
run's counts can be checked only against the files it used, and `draft_assertions --rescore` stops if
`assertion-authors.json` has a report-and-assertion pair that the run never drafted.
What people and later Babel releases say about that run's drafts can still be added to its `review.csv`: new
verdicts, results on another release, or another model's drafts from the same reports.

That file is the run's input, as `assertion_authors` wrote it, and not a backup of the issues. It has only the
issues and pull requests that mention a BabelTest, and a report's text only where the assertion was added
later. [#264](https://github.com/TranslatorSRI/babel-validation/issues/264) considers a real backup.

## Who wrote each assertion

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
[`assertion_authors.py`](../../src/babel_validation/tools/assertion_authors.py) says what the fields
and counts do and do not mean.

## Can a model draft the assertion from the report?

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
[`draft_assertions.py`](../../src/babel_validation/tools/draft_assertions.py) says what else the
comparison does not show.

Whether a draft is any good, rather than whether it agrees with the maintainer, is for a person to judge.
`review_drafts` lists every statement that the maintainer or a model made about each report in one CSV, with
whether it passes on each Babel release that NodeNorm ES holds or that was restored from backup, and works out from the verdicts how many of a
model's assertions follow from the report and how many it missed. The page of the run of 2026-12-22 says
[how to review them](./2026dec22/README.md#judging-each-assertion) and how to add another model, and
[`curation.md`](./2026dec22/curation.md) summarises the verdicts so far.
