# Can a model draft a report's assertions? A run of 2026-12-22

This is a record of one run of [`draft_assertions`](../../../src/babel_validation/tools/draft_assertions.py)
(README, "Can a model draft the assertion from the report?"), with a coding agent's reading of each pair. The three JSON
files beside this page are its inputs and outputs, so the counts below can be checked against them, except
that they were written again a day later ([below](#the-later-files)).

## What was run

On 2026-12-22, at commit 4bc20e3, `assertion_authors` found 201 issues and pull requests that carry an
assertion (196 issues, 5 pull requests). In 44 of them someone other than the maintainer opened the report
and the maintainer wrote the assertions afterwards: those are the report-and-assertion pairs
([`assertion-authors.json`](./assertion-authors.json), `report_and_assertion_pairs`).
`draft_assertions` gave each of the 44 reports, with the title it was filed under and as it stood before
any assertion was added, to two models through `claude -p` (Claude Code 2.1.356) with every tool off, so
that neither could query NodeNorm or NameRes:

| Model | Output | Cost |
|---|---|---|
| Claude Opus 5.5 (`claude-opus-5-5`) | [`draft-assertions-opus.json`](./draft-assertions-opus.json) | $0.88 |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`) | [`draft-assertions-sonnet.json`](./draft-assertions-sonnet.json) | $0.44 |

```shell
$ uv run python -m babel_validation.tools.assertion_authors --out data/assertion-authors/assertion-authors.json
$ uv run python -m babel_validation.tools.draft_assertions \
    --authors data/assertion-authors/assertion-authors.json \
    --out data/draft-assertions/draft-assertions-opus.json --model claude-opus-5-5
```

Each of the 44 reports is its reporter's text alone. The first command above lists any that someone else edited
before the assertions were added (`pairs_edited_by_others`). Run on 2026-12-31, it found the same 44 pairs and listed none.

Every draft from both models parsed, and none used an assertion type the harness does not know. The
tool's own counts are exact matches only: every one of the maintainer's claims was matched on
15 pairs by Opus and 12 by Sonnet, and on a further 4 and 5 the only difference was the draft's
`conflations=none`. The classification below is a reading of each pair.

### The later files

All three files were written again on 2026-12-23, at commit 2b89027, without running the models again:

- `assertion-authors.json`, to add each issue's `assertion_history`. The 44 pairs are the same, with the same
  titles, reports and assertions. Elsewhere it is a day newer than the run: it has one more issue with an
  assertion (Babel#1569), so 202 in all, and later edits to the assertions on Babel#1352 and Babel#1554. It also
  has no report for Babel#308, which is not one of the pairs, because GitHub no longer returns that version of
  the issue.
- The two draft files, to compare the same drafts again after percent-encoded CURIEs in a report
  (`UMLS%3AC0027603`, in Babel#70 and Babel#382) were recognised as being in it. That lowered
  `drafts_using_curies_not_in_report` from 12 to 10 for Opus and from 10 to 8 for Sonnet, and raised
  `reference_curies_in_report` from 140 to 144. No other count changed.

The `assertion_history` entries in `assertion-authors.json` were worked out again on 2026-12-30, from the
assertions that each entry records, after two corrections to how assertions are split into claims: a Biolink
type keeps its case, and each synonym of a `ShouldNotHaveSynonym` is a claim of its own (Babel#738 and
Babel#1384). This changes only `added`, `removed` and `respelled`. The command below was run again on both draft
files with those corrections, and with CURIEs taken from the parsed assertions rather than their text. Every
comparison and count came out the same, so those files were not written again.

```shell
$ uv run python -m babel_validation.tools.draft_assertions \
    --authors docs/draft-assertions/2026dec22/assertion-authors.json \
    --rescore docs/draft-assertions/2026dec22/draft-assertions-opus.json \
    --out data/draft-assertions/draft-assertions-opus.json
```

The `assertion-authors.json` that the run used is in this repository's history, at commit 9852f66;
`SHEET-LINK-REMOVED` in it stands for a link to a Google Sheet.

## Judging each assertion

Agreeing with the maintainer does not make a draft right, so [`review.csv`](./review.csv) lists every separate
statement that the maintainer, Opus or Sonnet made about these reports, one row each (288 rows), for a person to
answer one question about: **does it follow from the report?** Two measures of a model come from the answers:
how many of the statements it wrote follow (*usable*), and how many of all those that follow it made
(*complete*).

To review:

1. Open `review.csv` in a spreadsheet application, with [`reports.md`](./reports.md), which has each report as the
   models were given it, beside it.
2. Read each `statement`, which gives the assertion with the names of its identifiers. In
   `follows_from_report`, put one of the answers below. Blank means no verdict yet. Judge from the report
   alone, before looking at who wrote the statement or whether it passes. "(no conflation)" asks a stricter
   question than the same assertion without it, so it has a row of its own.
3. If the report supports a statement that has no row, add one, with the `issue` and, in either the `statement` or the
   `assertion` column, the assertion as `Resolves|CHEBI:15377`. It counts against every model's completeness. Plain
   English counts too, but has no results. `reports.md` lists the identifiers in each report that no statement uses,
   which may be worth a row.
4. Save it as CSV, check that nothing else changed, and print the scores:

```shell
$ uv run python -m babel_validation.tools.review_drafts check docs/draft-assertions/2026dec22/review.csv
$ uv run python -m babel_validation.tools.review_drafts score docs/draft-assertions/2026dec22/review.csv
```

The answers, in capitals or not, are:

| Answer | When |
|---|---|
| `yes` | It follows from the original report. Only this counts as *usable* |
| `yes, from comment` | It does not, but a comment on the issue supports it |
| `yes for full text, but not the original report` | It does not, but text added to the issue later supports it |
| `opposite, might be right` | The reporter asked for the opposite, and may be the one who is wrong |
| `no` | Neither the report nor the rest of the issue supports it |
| `unsure` | Left out of every score |

`score` also prints *supported*, which counts the first three, and both measures without the rows that a rule marked
(below).

`check` compares the file with the last commit, so run it before committing. It lists every change except new verdicts and
notes, and fails if a column that is not the reviewer's changed or a row is gone. To put right anything but an `issue`
or `assertion`, run `build` ([below](#scoring-another-model)), which writes the other columns again. Correct those two by
hand first, because verdicts are matched on them. Sorting the rows or moving columns does no harm.

Only a person decides what goes in `follows_from_report`: a coding agent's verdicts would be a model marking its own
kind of work. The maintainer decided one thing for a whole group of rows: a statement that the maintainer and at
least one model both made is `yes`, with the note "same as the maintainer's", because the models had little but
the report to go on. Those 76 rows were not judged one by one, so a score takes the maintainer's assertions as
right wherever a model agrees with them. Statements that only the maintainer made are judged like any other: many
came from investigating, and a report that could not have led to one is a `no`, which is no fault in the assertion.

The other columns are:

| Column | Meaning |
|---|---|
| `not_in_original_report` | The identifiers in the statement that the original report does not mention, with or without their prefix. The original report is the issue as it stood before any assertion was added, which is what `reports.md` has and the models were given; `url` opens the issue as it is today, with whatever the maintainer has added since. It compares text and is not a verdict: a report can support a statement by naming the thing and not its identifier |
| `maintainer`, `opus`, `sonnet` | `yes` if they made this statement; `implied` if it must hold whenever what they did write holds, as a group of three CURIEs implies each pair |
| `result_2022dec2`, `result_2025mar31`, `result_2025sep1`, `result_2026jul22` | Whether it passes today on that Babel release's data: `pass`, `fail`, `invalid` (it never can), `n/a` (NameRes serves only one release) or `unclear` ([below](#results-on-an-older-release)) |
| `issue_state` | Whether the issue is open, and what closed it |
| `fix_in_build` | The first of those releases that contains the pull request that closed it. `none yet` means that nothing has been built since, so neither result shows the fix |
| `assertion` | The exact assertion, which `build` runs and matches verdicts on. Put `{{BabelTest\|` before it and `}}` after it to use it in an issue |

A name in a statement can be of something that Babel does not have, or no longer has: it is there to say what the
identifier is ([below](#names)).

A `fail` does not count against an assertion: one that describes a problem nobody has fixed should fail. Babel is
built for each release, not for each pull request, so there is no result from just before and just after a fix.

Reading the results from left to right shows more than any one of them. `fail` then `pass` is an assertion that
describes the problem, and a problem that has since been fixed. `pass` on every release, on a report that is older
than the first, is one that never showed the problem: it may guard something that should stay true, or it may not
be about the problem at all.

### When the maintainers decided against the report

Sometimes a model's statement asks for what the reporter wanted, and the maintainers then decided on something else. Such
statements had been answered `yes` on Babel#70 and Babel#532, `opposite, might be right` on Babel#547 and `no` on
Babel#558, which counts the same situation for the models on some issues and against them on others. So for these:

- **The verdict is left blank until the maintainer gives one**, and a blank is left out of every score.
- **`notes` has a coding agent's recommendation and its reason**, starting `Claude recommends`, after anything the
  maintainer had already written there. An agent adds one only where the maintainer asks for it.
- **The recommendation answers this column's question and no other:** does the statement follow from the original report?
  What the maintainers decided later is not in that report, so it is a reason against using the assertion and not
  against `yes`. `opposite, might be right` is for the other side: a statement, usually the maintainer's, whose opposite
  the reporter asked for.
- **Keep the note when filling in the verdict.** It marks the rows where the reviewer had seen a model's opinion first,
  so that they can be counted separately.

### Scoring another model

To score another model on the same reports, run `draft_assertions` with it and then this, with one more `--draft`.
Verdicts are kept, so only statements that nobody has judged are blank. Run it after a new Babel release too,
for a column of results on it.

```shell
$ uv run python -m babel_validation.tools.review_drafts build \
    --draft opus=docs/draft-assertions/2026dec22/draft-assertions-opus.json \
    --draft sonnet=docs/draft-assertions/2026dec22/draft-assertions-sonnet.json \
    --extract docs/draft-assertions/2026dec22/babel-2022dec2.json \
    --extract docs/draft-assertions/2026dec22/babel-2025mar31.json \
    --names docs/draft-assertions/2026dec22/names.json \
    --review docs/draft-assertions/2026dec22/review.csv --reports docs/draft-assertions/2026dec22/reports.md
```

### Names

The name after each identifier is its own, from the newest of these Babel releases that gives it one. Babel leaves some
identifiers out and lists others without a name, so for those the name is from [`names.json`](./names.json), which has
what Babel read rather than what it wrote: its label files for each vocabulary, Ubergraph's labels and the names in UMLS.
"(no name; in the "Abacavir" clique)" is an identifier with no name in any of them, such as a CHEBI ID that has been merged
into another, and which clique the newest release that has it puts it in.

`names.json` was made from the `babel_downloads/` directory of a Babel checkout, which running Babel fills, by this command.
Run it again if `review.csv` gains a CURIE:

```shell
$ uv run python -m babel_validation.tools.review_drafts names \
    --downloads path/to/Babel/babel_downloads \
    --review docs/draft-assertions/2026dec22/review.csv \
    --draft docs/draft-assertions/2026dec22/draft-assertions-opus.json --out docs/draft-assertions/2026dec22/names.json
```

Some names in UMLS are under a licence (MedDRA's and SNOMED CT's, for example). Those are used only where the report itself
gives that name for that identifier, so some MedDRA identifiers have no name here.

### Results on an older release

NodeNorm ES holds only the last few Babel releases. Results on an older one come from the build's own files:
[`babel-2022dec2.json`](./babel-2022dec2.json) and [`babel-2025mar31.json`](./babel-2025mar31.json) have every clique
from those releases that holds a CURIE in `review.csv`, and every clique conflated with one. They were taken from
backups of the builds' `compendia/` and `conflation/` directories (for 2022dec2, the one named 2022dec2-2, probably
its final version) by these commands. The first reads 11 GB in about two minutes, and the second 21 GB in about ten:

```shell
$ uv run python -m babel_validation.tools.review_drafts extract \
    --build data/babel-outputs/2022dec2-2 --release 2022dec2 \
    --review docs/draft-assertions/2026dec22/review.csv --out docs/draft-assertions/2026dec22/babel-2022dec2.json
$ uv run python -m babel_validation.tools.review_drafts extract \
    --build data/babel-outputs/2025mar31 --release 2025mar31 \
    --review docs/draft-assertions/2026dec22/review.csv --out docs/draft-assertions/2026dec22/babel-2025mar31.json
```

Run them again if `review.csv` gains a CURIE. Until then that CURIE's result is `n/a` and `build` prints a warning,
because a CURIE that nobody looked for is not one that Babel lacked.

[`babel_build`](../../../src/babel_validation/tools/babel_build.py) then answers as today's NodeNorm would with that
build loaded: the data is the build's, and how a label is chosen and what a type's ancestors are is today's.

Two things to know when reading these results:

- **`unclear`** means that the build put a CURIE in two cliques, and the result depends on which one NodeNorm
  used. The files do not say. Nine of the CURIEs in 2022dec2 are like that and 17 in 2025mar31, most of them in
  `Protein` and in a chemical compendium.
- **2022dec2 has no DrugChemical conflation,** which Babel first built in 2023. So an assertion that needs a drug and
  its ingredient to be conflated fails there for that reason alone. Babel#553 and Babel#554 may be examples: they fail
  on 2022dec2 and mostly pass on 2025mar31, which has it.

What they show about Babel#483, which closed Babel#86, Babel#406 and Babel#407: 35 of the statements about those
issues pass on 2025sep1, and all 35 fail on 2025mar31. So they do test the reported problems, and what fixed them came
between those two builds. The pull request merged two weeks after 2025sep1 was built but was open while it was being
built, so 2025sep1 probably included it. `fix_in_build` still says `unclear` there, because it goes by Babel's tags
and release notes, which disagree, and not by results.

## What it showed

[`curation.md`](./curation.md) summarises the maintainer's verdicts so far, on 208 of the 288 statements, and what to change
in the next run. Where the two differ, go by that.

What follows is a first reading of each pair as a whole, made by a coding agent.

| | Opus | Sonnet | What it means |
|---|---:|---:|---|
| same | 20 | 18 | The draft says what the maintainer's assertions say, sometimes with an extra claim that fits them or a stricter `conflations=none` |
| narrower | 13 | 11 | Consistent with the maintainer's, but checks less: the maintainer added what the report did not hold, from investigating |
| declined | 3 | 7 | The model wrote no assertion, saying why: the report asked a question, named no correct result or named no identifiers |
| opposite | 5 | 5 | The reporter asked for, or suggested, one thing and the maintainer decided the other; the draft followed the reporter |
| own answer | 2 | 1 | The report gave no answer, and the model supplied one of its own that differs from the maintainer's |
| different | 1 | 2 | The draft and the maintainer's assertions both follow from the report, and disagree |
| **total** | **44** | **44** | |

So Opus's draft agreed with the maintainer's assertions, the same or narrower, on 33 of 44
reports, and Sonnet's on 29.

**What this does not show.** Most of the maintainer's assertions were themselves drafted with a coding
agent, so agreement is not accuracy. Each model was run once. The classification is one reading: it was
made by a coding agent (Claude Opus 5.6), and the maintainer skimmed it on 2026-12-22 but has not checked it
pair by pair. `review.csv` judges the statements and not these labels, so finishing it would not check them either.

## Each pair

Which identifiers share a clique (Babel#1169) is what production NodeNorm (nodenorm-es.transltr.io, Babel
2026jul22) answered on 2026-12-22, with both conflations on.

| Report | Opus | Sonnet | Note |
|---|---|---|---|
| [Babel#70](https://github.com/NCATSTranslator/Babel/issues/70) | opposite | opposite | The report expected labels for three UMLS IDs. The maintainer decided they should not resolve at all; both drafts asked for the labels. |
| [Babel#71](https://github.com/NCATSTranslator/Babel/issues/71) | narrower | narrower | Both checked only that each ID resolves; the maintainer checked every label. |
| [Babel#86](https://github.com/NCATSTranslator/Babel/issues/86) | same | same | 23 ChEBI IDs that should resolve. |
| [Babel#101](https://github.com/NCATSTranslator/Babel/issues/101) | own answer | own answer | The report names no identifiers ("roles from CHEBI"). Each model supplied ChEBI roles from its own knowledge. One of Sonnet's two, CHEBI:35469, is also among the maintainer's, whose 25 claims came from investigating. |
| [Babel#259](https://github.com/NCATSTranslator/Babel/issues/259) | declined | declined | The report asks how obsolete GO terms should be handled and names two possible replacements. The maintainer chose one. |
| [Babel#280](https://github.com/NCATSTranslator/Babel/issues/280) | same | same |  |
| [Babel#367](https://github.com/NCATSTranslator/Babel/issues/367) | same | same |  |
| [Babel#382](https://github.com/NCATSTranslator/Babel/issues/382) | same | same |  |
| [Babel#387](https://github.com/NCATSTranslator/Babel/issues/387) | same | same |  |
| [Babel#389](https://github.com/NCATSTranslator/Babel/issues/389) | same | same | The report asks whether a GO-UMLS mapping should be included. Both wrote it as a merge, as the maintainer did. |
| [Babel#390](https://github.com/NCATSTranslator/Babel/issues/390) | narrower | narrower | Both drafted the merge the report names; the maintainer added a second pair. |
| [Babel#393](https://github.com/NCATSTranslator/Babel/issues/393) | narrower | narrower | Both drafted the neutrophil merges; the maintainer also tested the general cell concept. |
| [Babel#406](https://github.com/NCATSTranslator/Babel/issues/406) | same | same | The same merge, written as five pairs instead of one group. |
| [Babel#407](https://github.com/NCATSTranslator/Babel/issues/407) | same | same | Both drafts took paracetamol's ChEBI ID, which the report does not give, from their own knowledge; it is the maintainer's. |
| [Babel#520](https://github.com/NCATSTranslator/Babel/issues/520) | narrower | narrower | Both test that the ID resolves; the maintainer tests that it merges with UMLS and NCIT IDs. |
| [Babel#523](https://github.com/NCATSTranslator/Babel/issues/523) | narrower | narrower | The maintainer added a RHEA and an EC ID, and a type. |
| [Babel#526](https://github.com/NCATSTranslator/Babel/issues/526) | same | same | Both also test that it is a gene. |
| [Babel#527](https://github.com/NCATSTranslator/Babel/issues/527) | same | same |  |
| [Babel#528](https://github.com/NCATSTranslator/Babel/issues/528) | same | same | Both also test that the malformed OMIM ID is kept out. |
| [Babel#530](https://github.com/NCATSTranslator/Babel/issues/530) | narrower | declined | The report doubts the type `biolink:Protein` for two amino acids and names no correct one. Opus chose `biolink:ChemicalEntity`, which includes the maintainer's `biolink:SmallMolecule`; the maintainer also tested merges with ChEBI, MeSH and DrugBank IDs. |
| [Babel#532](https://github.com/NCATSTranslator/Babel/issues/532) | opposite | opposite | The drafts put the UMLS, ChEMBL and PubChem IDs in one clique, as the report asks; the maintainer's tests put the PubChem ID in a different one. |
| [Babel#538](https://github.com/NCATSTranslator/Babel/issues/538) | narrower | narrower | Both test that the ID resolves; the maintainer tests that it merges with a MeSH ID. |
| [Babel#541](https://github.com/NCATSTranslator/Babel/issues/541) | same | same | Both drafts also test levodopa, which the report names. An earlier run, on 2026-12-03, found an error in the maintainer's assertions here (ribavirin's UMLS ID paired with levodopa's MeSH ID), since corrected. |
| [Babel#547](https://github.com/NCATSTranslator/Babel/issues/547) | opposite | opposite | The report asks whether two Coenzyme A cliques should be merged. The maintainer decided not; both merged them. |
| [Babel#553](https://github.com/NCATSTranslator/Babel/issues/553) | same | same | Both also test Tylenol's RxNorm ID, and Opus a PubChem ID for acetaminophen from its own knowledge. |
| [Babel#554](https://github.com/NCATSTranslator/Babel/issues/554) | same | same |  |
| [Babel#555](https://github.com/NCATSTranslator/Babel/issues/555) | same | same |  |
| [Babel#558](https://github.com/NCATSTranslator/Babel/issues/558) | opposite | opposite | The report says two arginine IDs should merge; the maintainer decided they should not. |
| [Babel#559](https://github.com/NCATSTranslator/Babel/issues/559) | narrower | declined | Opus keeps esomeprazole apart from omeprazole and puts the omeprazole racemate with omeprazole's PubChem and DrugBank IDs; the maintainer makes ten claims. Sonnet found no stated answer in the report. |
| [Babel#566](https://github.com/NCATSTranslator/Babel/issues/566) | same | same | Opus also tests that the ChEMBL ID merges with the InChIKey in the report. |
| [Babel#567](https://github.com/NCATSTranslator/Babel/issues/567) | own answer | declined | The reporter was unsure which type is right. Opus chose `biolink:RNAProduct`, the maintainer `biolink:NucleicAcidEntity`. |
| [Babel#580](https://github.com/NCATSTranslator/Babel/issues/580) | same | declined | The report lists 25 IDs and three options; Opus chose the one the maintainer chose, that they resolve. |
| [Babel#581](https://github.com/NCATSTranslator/Babel/issues/581) | declined | declined | The report names no identifiers. |
| [Babel#595](https://github.com/NCATSTranslator/Babel/issues/595) | same | same |  |
| [Babel#637](https://github.com/NCATSTranslator/Babel/issues/637) | narrower | narrower | One brand name; the maintainer added seventeen more claims. |
| [Babel#681](https://github.com/NCATSTranslator/Babel/issues/681) | same | same |  |
| [Babel#708](https://github.com/NCATSTranslator/Babel/issues/708) | narrower | narrower | Opus typed the second ID as `biolink:ChemicalEntity` and Sonnet left it out; the maintainer chose `biolink:Drug`, the narrower type the reporter suggested. |
| [Babel#1165](https://github.com/NCATSTranslator/Babel/issues/1165) | narrower | narrower | Sirolimus only, with its type, and in Opus's draft its stereoisomer; the maintainer added temsirolimus. |
| [Babel#1169](https://github.com/NCATSTranslator/Babel/issues/1169) | narrower | different | Where the maintainer used UMLS IDs, the drafts mostly use the identifiers in the report's table. For four MedDRA IDs those are in the same NodeNorm clique as the maintainer's. For Swelling and Treatment failure they are not: Sonnet paired those with the report's NCIT IDs, and Opus tested only that they resolve. |
| [Babel#1215](https://github.com/NCATSTranslator/Babel/issues/1215) | opposite | opposite | The report lists five sets of duplicates and the drafts merge all five. The maintainer kept the erythromycin and azithromycin pairs, and omeprazole's combination product, apart. |
| [NameResolution#95](https://github.com/NCATSTranslator/NameResolution/issues/95) | declined | declined | A timeout, with no correct result named. |
| [NameResolution#125](https://github.com/NCATSTranslator/NameResolution/issues/125) | same | narrower | Sonnet tests only the plural, which is what the report says fails; the maintainer tests the singular too. |
| [NameResolution#127](https://github.com/NCATSTranslator/NameResolution/issues/127) | different | different | For "rats" both drafts expect *Rattus norvegicus* (NCBITaxon:10116), which the report names; the maintainer expects the genus *Rattus* (NCBITaxon:10114). |
| [NameResolution#140](https://github.com/NCATSTranslator/NameResolution/issues/140) | narrower | narrower | The maintainer also tests "diabetes" and "T2D". Both drafts add type 1 diabetes, which the report mentions. |
