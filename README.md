# Babel Validator

This repository has several tools for validating the outputs from
[Babel](https://github.com/NCATSTranslator/Babel) runs, which are the
underlying data used for the Translator
[Node Normalization](https://nodenorm.transltr.io/docs) and
[Name Resolver](https://name-lookup.transltr.io/docs) services.

**[The dashboard](https://translatorsri.github.io/babel-validation/)** shows the latest results for every
environment, updated daily.

## PyTest

The tests are in [`tests/`](./tests/). Some check the library in this repository, and need no network:

```shell
$ uv run pytest -m unit
```

The rest ask a live NodeNorm and NameRes whether they give the right answers, in an environment you
choose. The cases come from a shared Google Sheet, from GitHub issues, and from tests written by hand.

```shell
$ uv run pytest --target dev
```

[Running the tests](./docs/running-tests.md) says what to install and configure, and how to choose
environments and tests.

<!-- Keep this heading's text exactly as it is. A submitted proposal links to #github-issue-tests, which
     GitHub makes from it. Its level can change. -->

### GitHub issue tests

When someone reports a problem with Babel's data as a GitHub issue, the issue can carry a test of it: a
line or two in its description saying what should be true. Every day we run the tests in every issue
against each NodeNorm and NameRes environment, so anyone can see whether a problem is fixed, and where,
and we find out if it comes back.

For example, [Babel#490](https://github.com/NCATSTranslator/Babel/issues/490) reported that water was no
longer a small molecule. Its description ends with this test:

```
{{BabelTest|ResolvesWithType|biolink:SmallMolecule|PUBCHEM.COMPOUND:962}}
```

While an issue is open its tests are expected to fail, and once it is closed they are expected to pass.

- **[See the results](https://translatorsri.github.io/babel-validation/results/?kinds=issue&all=1)** for every
  issue that has a test.
- **[Write a test](./src/babel_validation/assertions/README.md)**: the syntax, and what you can assert.
- **[Run them yourself](./docs/github-issue-tests.md)**, for all issues or one.

### After a Babel release

A new Babel release changes which tests pass. Where the `ci` environment does something other than what
the Google Sheet or an issue's state says, an entry in
[`tests/expectations.yaml`](./tests/expectations.yaml) gives the reason, so that anything else that fails is
new. [Clearing the suite on `ci`](./docs/release-triage.md) is the procedure, and
[Where test data lives](./docs/test-data/README.md) explains why expectations are kept here.

### Who wrote each assertion

`assertion_authors` reads each issue's edit history to find who turned the report into a test, and when.
[How to run it](./docs/draft-assertions/README.md#who-wrote-each-assertion).

### Can a model draft the assertion from the report?

`draft_assertions` gives each report to a language model and compares its tests with the ones people
wrote. [How it works, and the results so far](./docs/draft-assertions/README.md).

## Use as a library

Other repositories can install `babel_validation` to run the tests in GitHub issues against their own
services or data. [Using it as a library](./docs/library.md) has examples.

## Log Analysis

Two marimo notebooks analyse request logs: `log-analysis/nodenorm/analyze_nodenorm_logs.py` for
NodeNorm and `log-analysis/nameres/analyze_nameres_logs.py` for NameRes autocomplete lookups. Each
reads every log export in its service's directory under `data/log-analysis/`, which is gitignored,
and its first cell or the README beside it says how to get the logs. Open one with
`uv run marimo edit <notebook>`.

## The dashboard website

[The dashboard](https://translatorsri.github.io/babel-validation/) shows the results of running these tests
against every environment in [`tests/targets.ini`](./tests/targets.ini), beside what each one reports about
itself, such as its Babel version. Environments are not all expected to be green: the point is to show
*which* problems are visible in *which* environment. `.github/workflows/dashboard.yaml` rebuilds it daily
from the Astro site in `website/`. [`website/README.md`](./website/README.md) says how it works and how to
work on it.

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
