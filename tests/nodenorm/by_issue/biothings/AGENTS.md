# Investigating NodeNorm ES against NodeNorm Redis

Regression tests for bugs filed against the Elasticsearch-backed NodeNorm
(`biothings/NodeNormalizationAPI`, formerly `biothings/pending.api`) live here, one file per
issue. This file records what was learned while investigating them, so that the next
comparison starts from here rather than from scratch. The 2026-09-29 investigation (Evan's
ORION build on ITRB against ES normalized differently from his RENCI build against Redis;
issues #40 and #41) is the worked example.

**A test that passes while its issue is still open means the issue looks fixed.** That
includes a strict-xfail test reporting XPASS on an ES target. Recommend to the operator that
they close the issue, citing the passing run: the targets, their `/status` `version` and
`babel_version`, and the commit tested. Don't close it yourself; the issue belongs to the
biothings maintainers. Then take the marker out and keep the test as a regression guard, as
`test_issue_10.py` and `test_issue_14.py` are.

**Closing is not the same as deploying, so don't reopen a closed issue because its test still
fails.** A fix to the loader changes nothing until the data is loaded again, which can be months
after the issue closes. `/status` names the index each Babel release is served from, under
`babel.indices`, and the name carries a date: `nodenorm_20260809_qvdpis31` is from 2026-08-09.
Compare that with when the fix was merged. An xfail marker stays until its XPASS shows that the
fix has reached every ES target.

The worked example is #40, #41 and #62. On 2026-12-16 all three ES targets served 2026jul22 from
that August index, although the loader fixes had merged in `biothings/annotation-hub` in October
(#6 for #40, #7 for #41). Two fixes were made for #41: the loader now keeps one of the two cliques
whole, and the API (NodeNormalizationAPI#46) answers `null` for a document whose `type` is a list.
Only the API's was live, over an index that still held the merged documents, and that is #62. A new
load of 2026jul22 should clear all three. Reindexing the old MongoDB collection would not: the
plugin's `README.md` says it needs a new dump and upload.

**`test_issue_41.py`, `test_issue_62.py` and `test_issue_65.py` ask NodeNorm ES for 2026jul22 by
name**, with `babel_release_params()`, so they go on testing that data after a target's default moves
to a later release. NCATSTranslator/Babel#1124 stops Babel giving a CURIE two cliques from the release
after 2026jul22, so on a later release all three would pass on ES whatever the loader and the API do.
`test_issue_40.py` has no such catch and follows the default: its CURIEs resolve only if their
compendia were loaded.

**An XPASS in those three has two possible causes, so look at `babel` in `/status` first.**

- `available_versions` still lists 2026jul22: it was loaded again, and its index under `indices` has a
  new date. For #41 and #62, the loader fix works and the markers can come out.
- `available_versions` no longer lists it: the target has retired it, and the tests ran on its default,
  which has no duplicate leaders. That says nothing about either fix. The markers can come out, but
  only a release that still has duplicate leaders tests the fix.

**Neither cause shows that #65 is fixed.** #65 is about the API, which answers `null` for a whole
conflated group because of one document it refuses. Both causes take those documents away, and the
`null`s with them, whatever the API does. Before recommending that #65 be closed, check that
`_lookup_curie_metadata()` no longer gives up on the group.

**Give each xfail here the bug's own exception, never a bare strict xfail.** A fix can
replace one wrong answer with another, and a bare xfail absorbs both: after #41 was closed,
NodeNorm ES stopped merging a duplicate leader's types and started answering it with `null`
(#62), and `test_issue_41.py` went on reporting XFAIL "merged into a list-typed document"
for an answer that had no types at all. For a bug whose signature is a `null`, use
`raises=NotNormalizable`, which `get_normalized_node()` raises for a `null` answer and
nothing else.

## Which deployment is which

`/status` says everything you need: `backend`, `babel_version`, `version`. Check it first,
because the ES deployments do not always track the same Babel release: on 2026-11-06 `test`
and `prod` were still on 2025sep1, and `prod` on ES 1.0.0. On 2026-12-02:

| target | backend | Babel | notes |
|---|---|---|---|
| `ci` | elasticsearch 1.2.0 | 2026jul22 | the ES instance ORION builds against |
| `test` | elasticsearch 1.2.0 | 2026jul22 | |
| `prod` | elasticsearch 1.2.0 | 2026jul22 | moved from Redis in #154 |
| `dev`, `exp` | redis 2.5.1 | 2026jul22 | the Redis comparison point for `ci` |

So "same Babel release, different backend" is `ci` vs `dev`. Both backends' `/status`
report `backend`; ES's also reports the ES cluster.

## Where the ES code is

- **API**: `biothings/NodeNormalizationAPI`, `src/nodenorm/handlers/normalized_nodes.py`.
  `_lookup_equivalent_identifiers()` is one size-1 `msearch` per CURIE on `identifiers.i`;
  `_populate_biolink_type_ancestors()` expands the document's `type` with BMT.
- **Loader** (a BioThings data plugin): `plugins/nodenorm/{static,dumper,worker,uploader}.py`
  in *both* `biothings/pending.api` (last touched 2025-11) and `biothings/annotation-hub`
  (actively developed, with a `MEMORY_INVESTIGATION.md`). In `annotation-hub`, since October
  2026, the list of compendia comes from the Babel release (#40), and of two cliques with one
  leader `worker.py` keeps the one whose file name sorts first (#41), so `Gene.txt` wins over
  `Protein.txt`. Before that, `static.py` hard-coded the list and `merge_struct` merged the two,
  which is what turned `type` into a list. The plugin `README.md` documents their
  duplicate-CURIE handling ("case 1/2/3").
- Issues go to `biothings/NodeNormalizationAPI` even when the defect is in the plugin; the
  earlier pending.api ones (#338) were consolidated there.

The ES service exposes only `/status`, `/get_normalized_nodes`, `/get_setid`,
`/get_semantic_types` and `/get_allowed_conflations`: there is no raw-document or query
endpoint, so what the index holds has to be inferred from API output. Two signatures:

- **`null` on ES, a clique on Redis** for the same Babel release, one of three things. First ask
  again with `conflate=false&drug_chemical_conflate=false`. If the CURIE then resolves, another
  clique in its conflated group is a duplicate leader, and the API refuses the whole group because
  of it (#65): look the group's other members, which Redis lists, up in
  `duplicate_clique_leaders.tsv`, below. If it is still `null`, the CURIE's own clique is at fault. The
  compendium the clique lives in was not loaded (#40): confirm by finding which
  `compendia/*.txt` file holds the CURIE. Or the index holds a merged document for it, because
  it leads a clique in two compendia, and the API refuses its list-valued `type` (#62): look it
  up in `duplicate_clique_leaders.tsv`, below. From ES 1.2.0 every duplicate leader checked
  comes back `null`; `sample_duplicate_leaders.py` in this directory asks two
  targets about a seeded sample of that report and prints how many each answered with `null`.
- **`biolink:NamedThing` twice, or `biolink:Entity` anywhere, in `type`**: the document's
  `type` is a list, i.e. two compendia's documents were merged (#41, as ES answered a
  duplicate leader before 1.2.0). The order of the concatenated ancestor lists is the load
  order, so `type[0]` can flip category too.

## Babel's outputs are public

`https://stars.renci.org/var/babel_outputs/<release>/`:

- `compendia/*.txt` — one JSON clique per line. Sizes for 2026jul22: `Food.txt` 89 KB,
  `Cell.txt` 4 MB, `ChemicalEntity.txt` 91 MB, `AnatomicalEntity.txt` 40 MB, `umls.txt`
  322 MB, `OrganismTaxon.txt` 737 MB, `Protein.txt` 47 GB. Everything but Protein, Gene,
  SmallMolecule, MolecularMixture and Publication downloads in seconds;
  `grep '"i": "MESH:C469385"' ChemicalEntity.txt` then answers "is this CURIE in that
  compendium, and does it lead the clique".
- `reports/duckdb/duplicate_clique_leaders.tsv` (600 KB) — every CURIE that is the clique
  *leader* in two or more compendia, with `filenames`, `biolink_types` and the size of each
  clique. This is exactly the #41 case (a duplicate `_id` in the ES upload): 7,571 rows in
  2026jul22, 6,600 of them yeast ENSEMBL Gene+Protein and 891 MeSH ChemicalEntity+Protein.
  Start here, not with the wider file below. The Babel issues per slice: #276 is the
  umbrella, #39 the yeast ENSEMBL ids (singletons in both compendia), #308 protein versus
  chemical, #1123 taxon versus anatomy or chemical.
- `reports/duckdb/duplicate_curies.tsv` (2.4 MB) — every CURIE in more than one compendium,
  leader or not, with `clique_leaders` and `filenames` columns. A CURIE that is a member of
  two cliques but leads at most one becomes two ES documents, and the API returns the first
  hit. Note the `filenames` column in both files is an unquoted `[A, B]` list, so
  `ast.literal_eval` fails on it; split on commas.
- `reports/umls/duplicate-curies.csv` — the UMLS subset, analysed in Babel #308.
- The Babel repo's `releases/<release>/` keeps the release notes and summary tables, not
  the compendia or these reports.

The Redis loader (`NodeNormalization/node_normalizer/loader/loader.py`) writes each CURIE
with a plain `SET`, so for a duplicated CURIE the last compendium loaded wins: arbitrary,
but always one real clique.

## Finding example CURIEs

NameRes takes a type filter and a prefix filter, which is the quickest way to get a batch of
candidates of a given shape:

```
https://name-resolution-sri.renci.org/lookup?string=virus&biolink_type=biolink:OrganismTaxon&only_prefixes=MESH&limit=100
```

Two caveats. `limit` needs a real query string (`string=a` returns an error, not a list).
And for a duplicated CURIE NameRes's own `types` can disagree with NodeNorm Redis — Solr
also keeps whichever copy was indexed last — so a NameRes hit typed ChemicalEntity that
NodeNorm calls Protein is itself evidence of a duplicate, not a NameRes bug.

## Reading an ORION schema diff

Evan's comparison files (`data/nodenorm-discrepency-2026sep29/`, not committed) are ORION's
graph metadata for each build plus a `schema-diff` between them. `diff.nodes` is one entry
per *category combination* (the set of leaf Biolink categories ORION derived from NodeNorm's
`type` list) with old/new counts and `id_prefixes` deltas. A combination that is new in the
ES build and whose prefixes are all `MESH` is the #41 signature; a combination that dropped
to zero is a compendium that was not loaded (#40). The counts per combination matched the
compendium pairs in Babel's `duplicate_clique_leaders.tsv` almost one for one, which is what tied
the two together.
