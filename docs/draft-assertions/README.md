# Can a model draft a report's assertions? A run of 2026-12-21

This is a record of one run of [`draft_assertions`](../../src/babel_validation/tools/draft_assertions.py)
(README, "Can a model draft the assertion from the report?"), with each pair read by hand. The three JSON
files beside this page are its inputs and outputs, so every count below can be checked against them.
One link to the Babel Validation Google Sheet, in the text of Babel#308, was replaced with
`SHEET-LINK-REMOVED` afterwards, because this repository must not hold the sheet's ID.

## What was run

On 2026-12-21, `assertion_authors` found 196 issues and pull requests that carry an assertion
(191 issues, 5 pull requests). In 43 of them someone other than the maintainer opened the report and
the maintainer wrote the assertions afterwards: those are the report-and-assertion pairs
([`assertion-authors.json`](./assertion-authors.json), `report_and_assertion_pairs`).
`draft_assertions` gave each of the 43 reports, as it stood before any assertion was added, to two
models through `claude -p` with every tool off, so that neither could query NodeNorm or NameRes:

| Model | Output | Cost |
|---|---|---|
| Claude Opus 5.5 (`claude-opus-5-5`) | [`draft-assertions-opus.json`](./draft-assertions-opus.json) | $1.13 |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`) | [`draft-assertions-sonnet.json`](./draft-assertions-sonnet.json) | $0.53 |

```shell
$ uv run python -m babel_validation.tools.assertion_authors --out data/assertion-authors/assertion-authors.json
$ uv run python -m babel_validation.tools.draft_assertions \
    --authors data/assertion-authors/assertion-authors.json \
    --out data/draft-assertions/draft-assertions-opus.json --model claude-opus-5-5
```

Every draft from both models parsed, and none used an assertion type the harness does not know. The
tool's own counts are exact matches only; the classification below is a reading of each pair.

## What it showed

| | Opus | Sonnet | What it means |
|---|---:|---:|---|
| same | 20 | 18 | The draft says what the maintainer's assertions say, sometimes with an extra claim that is also true or a stricter `conflations=none` |
| narrower | 11 | 11 | Consistent with the maintainer's, but checks less: the maintainer added what the report did not hold, from investigating |
| declined | 3 | 7 | The model wrote no assertion, saying why: the report asked a question, named no correct result or named no identifiers |
| opposite | 5 | 4 | The reporter asked for one thing and the maintainer decided the other; the draft followed the reporter |
| own answer | 2 | 1 | The report gave no answer, and the model supplied one of its own that differs from the maintainer's |
| different | 2 | 2 | The draft and the maintainer's assertions both follow from the report, and disagree |
| **total** | **43** | **43** | |

So Opus's draft agreed with the maintainer's assertions, the same or narrower, on 31 of 43
reports, and Sonnet's on 29.

**What this does not show.** Most of the maintainer's assertions were themselves drafted with a coding
agent, so agreement is not accuracy. Each model was run once. The classification is one reading: it was
made by a coding agent (Claude Opus 5.5) and is to be checked by the maintainer
[DATE CHECKED: fill in before merging].

## Each pair

| Report | Opus | Sonnet | Note |
|---|---|---|---|
| [Babel#70#70](https://github.com/NCATSTranslator/Babel/issues/70) | opposite | opposite | The report expected labels for three UMLS IDs. The maintainer decided they should not resolve at all; both drafts asked for the labels. |
| [Babel#71#71](https://github.com/NCATSTranslator/Babel/issues/71) | narrower | narrower | Opus checked only that each ID resolves, Sonnet four of the five labels; the maintainer checked every label. |
| [Babel#86#86](https://github.com/NCATSTranslator/Babel/issues/86) | same | same | 23 ChEBI IDs that should resolve. |
| [Babel#101#101](https://github.com/NCATSTranslator/Babel/issues/101) | own answer | own answer | The report names no identifiers ("roles from CHEBI"). Each model supplied ChEBI roles from its own knowledge; the maintainer's 28 claims came from investigating. |
| [Babel#259#259](https://github.com/NCATSTranslator/Babel/issues/259) | declined | declined | The report asks how obsolete GO terms should be handled and names two possible replacements. |
| [Babel#280#280](https://github.com/NCATSTranslator/Babel/issues/280) | same | same |  |
| [Babel#367#367](https://github.com/NCATSTranslator/Babel/issues/367) | same | same |  |
| [Babel#382#382](https://github.com/NCATSTranslator/Babel/issues/382) | same | same |  |
| [Babel#387#387](https://github.com/NCATSTranslator/Babel/issues/387) | same | same |  |
| [Babel#389#389](https://github.com/NCATSTranslator/Babel/issues/389) | same | declined | The report asks whether a GO-UMLS mapping should be included. Opus wrote it as a merge, as the maintainer did. |
| [Babel#390#390](https://github.com/NCATSTranslator/Babel/issues/390) | narrower | narrower | Both drafted the merge the report names; the maintainer added a second pair. |
| [Babel#393#393](https://github.com/NCATSTranslator/Babel/issues/393) | narrower | narrower | Both drafted the neutrophil merges; the maintainer also tested the general cell concept. |
| [Babel#406#406](https://github.com/NCATSTranslator/Babel/issues/406) | same | same | The same merge, written as five pairs instead of one group. |
| [Babel#407#407](https://github.com/NCATSTranslator/Babel/issues/407) | same | same | Both drafts took paracetamol's ChEBI ID, which the report does not give, from their own knowledge; it is the maintainer's. |
| [Babel#520#520](https://github.com/NCATSTranslator/Babel/issues/520) | narrower | narrower | Both test that the ID resolves; the maintainer tests that it merges with UMLS and NCIT IDs. |
| [Babel#523#523](https://github.com/NCATSTranslator/Babel/issues/523) | narrower | narrower | The maintainer added a RHEA and an EC ID, and a type. |
| [Babel#526#526](https://github.com/NCATSTranslator/Babel/issues/526) | same | same |  |
| [Babel#527#527](https://github.com/NCATSTranslator/Babel/issues/527) | same | same |  |
| [Babel#528#528](https://github.com/NCATSTranslator/Babel/issues/528) | same | same | Both also test that the malformed OMIM ID is kept out. |
| [Babel#532#532](https://github.com/NCATSTranslator/Babel/issues/532) | opposite | opposite | The drafts put the UMLS, ChEMBL and PubChem IDs in one clique, as the report asks; the maintainer's tests put the PubChem ID in a different one. |
| [Babel#538#538](https://github.com/NCATSTranslator/Babel/issues/538) | narrower | narrower | Both test that the ID resolves; the maintainer tests that it merges with a MeSH ID. |
| [Babel#541#541](https://github.com/NCATSTranslator/Babel/issues/541) | same | same | Both drafts also test levodopa, which the report names. The run of 2026-12-03 found an error in the maintainer's assertions here (ribavirin's UMLS ID paired with levodopa's MeSH ID), since corrected. |
| [Babel#547#547](https://github.com/NCATSTranslator/Babel/issues/547) | opposite | declined | The report asks whether two Coenzyme A cliques should be merged. The maintainer decided not; Opus merged them. |
| [Babel#553#553](https://github.com/NCATSTranslator/Babel/issues/553) | same | same |  |
| [Babel#554#554](https://github.com/NCATSTranslator/Babel/issues/554) | same | same |  |
| [Babel#555#555](https://github.com/NCATSTranslator/Babel/issues/555) | same | same |  |
| [Babel#558#558](https://github.com/NCATSTranslator/Babel/issues/558) | opposite | opposite | The report says two arginine IDs should merge; the maintainer decided they should not. |
| [Babel#559#559](https://github.com/NCATSTranslator/Babel/issues/559) | narrower | narrower | Both keep esomeprazole apart from omeprazole, as the maintainer does in ten claims. |
| [Babel#566#566](https://github.com/NCATSTranslator/Babel/issues/566) | same | same |  |
| [Babel#567#567](https://github.com/NCATSTranslator/Babel/issues/567) | own answer | declined | The reporter was unsure which type is right. Opus chose `biolink:RNAProduct`, the maintainer `biolink:NucleicAcidEntity`. |
| [Babel#580#580](https://github.com/NCATSTranslator/Babel/issues/580) | same | declined | The report lists 25 IDs and three options; Opus chose the one the maintainer chose, that they resolve. |
| [Babel#581#581](https://github.com/NCATSTranslator/Babel/issues/581) | declined | declined | The report names no identifiers. |
| [Babel#595#595](https://github.com/NCATSTranslator/Babel/issues/595) | same | same |  |
| [Babel#637#637](https://github.com/NCATSTranslator/Babel/issues/637) | narrower | narrower | One brand name; the maintainer added seventeen more. |
| [Babel#681#681](https://github.com/NCATSTranslator/Babel/issues/681) | same | same |  |
| [Babel#708#708](https://github.com/NCATSTranslator/Babel/issues/708) | narrower | narrower | Both typed the second ID as `biolink:ChemicalEntity`; the maintainer chose `biolink:Drug`, the narrower type the reporter suggested. |
| [Babel#1165#1165](https://github.com/NCATSTranslator/Babel/issues/1165) | narrower | narrower | Sirolimus only; the maintainer added temsirolimus and a stereoisomer. |
| [Babel#1169#1169](https://github.com/NCATSTranslator/Babel/issues/1169) | different | different | Both drafts pair each MedDRA ID with the identifier in the report's table, where the maintainer used UMLS IDs. In production NodeNorm on 2026-12-21, four of those six pairs are in the same clique; for Swelling and Treatment failure the report's NCIT IDs and the maintainer's UMLS IDs are separate cliques. |
| [Babel#1215#1215](https://github.com/NCATSTranslator/Babel/issues/1215) | opposite | opposite | The report lists five sets of duplicates and the drafts merge all five. The maintainer kept the erythromycin and azithromycin pairs, and omeprazole's combination product, apart. |
| [NameResolution#95#95](https://github.com/NCATSTranslator/NameResolution/issues/95) | declined | declined | A timeout, with no correct result named. |
| [NameResolution#125#125](https://github.com/NCATSTranslator/NameResolution/issues/125) | same | same |  |
| [NameResolution#127#127](https://github.com/NCATSTranslator/NameResolution/issues/127) | different | different | For "rats" both drafts expect *Rattus norvegicus* (NCBITaxon:10116), which the report names; the maintainer expects the genus *Rattus* (NCBITaxon:10114). |
| [NameResolution#140#140](https://github.com/NCATSTranslator/NameResolution/issues/140) | narrower | narrower | The maintainer also tests "diabetes" and "T2D". |
