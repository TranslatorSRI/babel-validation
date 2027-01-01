# Runs of draft_assertions

[`draft_assertions`](../../src/babel_validation/tools/draft_assertions.py) measures how well a language model
can turn a bug report into BabelTest assertions (README, "Can a model draft the assertion from the report?").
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
