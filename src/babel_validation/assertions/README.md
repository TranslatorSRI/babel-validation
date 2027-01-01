<!-- AUTO-GENERATED — do not edit by hand.
     Regenerate with: uv run python -m babel_validation.assertions.gen_docs -->

# BabelTest Assertion Types

This package defines the assertion types that can be embedded in GitHub issue bodies and evaluated against the NodeNorm and NameRes services.

## Embedding Tests in Issues

Two syntaxes are supported:

**Wiki syntax** (one assertion per line):
```
{{BabelTest|AssertionType|param1|param2|...}}
```

**YAML syntax** (multiple assertions, multiple params lists):
````
```yaml
babel_tests:
  AssertionType:
    - param1
    - [param1, param2]
```
````

Assertion names are case-insensitive, as is the `{{BabelTest|...}}` marker itself.

Only an issue's description is read: an assertion in a comment never runs
([#229](https://github.com/TranslatorSRI/babel-validation/issues/229) asks whether it should),
so add or correct one by editing the description. An open issue's assertions are expected to
fail and a closed issue's to pass, whatever the reason it was closed
([#228](https://github.com/TranslatorSRI/babel-validation/issues/228)), so move or delete an
issue's assertions before closing it as a duplicate or as not planned.

To add assertions to an issue that someone else filed, append them below its text, as Babel's
[Tests added to someone else's issue](https://github.com/NCATSTranslator/Babel/blob/main/docs/Triage.md#tests-added-to-someone-elses-issue)
describes.

## Params Lists

Each assertion can be invoked with one or more **params lists** — independent groups of
parameters that are each evaluated separately.

- **Wiki syntax** — each `{{BabelTest|...}}` line is one params list.
- **YAML syntax** — each list entry under an assertion key is one params list; a bare string
  is a single-element params list, a YAML list is a multi-element params list.

The meaning of each element in a params list depends on the assertion type (see below).
For most assertions the elements are CURIEs; for `HasLabel` the second element is a
label string; for `ResolvesWithType` the first element is a Biolink type.

## Choosing Conflations

Babel keeps some closely related concepts in separate cliques, and NodeNorm can be asked to
combine them into one result: **GeneProtein** conflation combines a protein-coding gene with the
proteins it encodes, and **DrugChemical** conflation combines a drug with its active ingredient.
NodeNorm assertions run with both on, because that is what Translator users generally mean by
"these two concepts should be combined". **Most tests need nothing more.**

What DrugChemical conflation does with a drug that has several active ingredients is less settled.
Babel [means to join it to none of them](https://github.com/NCATSTranslator/Babel/blob/main/src/createcompendia/drugchemical.py),
since it would otherwise join its ingredients to each other, but some get through
([Babel#1459](https://github.com/NCATSTranslator/Babel/issues/1459)): in Babel 2026jul22, an
omeprazole / sodium bicarbonate capsule (`UMLS:C1704026`) is kept apart from omeprazole, while an
acetaminophen / codeine tablet (`UMLS:C1244781`) normalizes to codeine. So check what NodeNorm
returns for such a drug before writing a test that depends on it.

To ask about the cliques themselves, or about one conflation, add a `conflations=` parameter. It
lists the conflations to turn on, and any it does not name is turned off:

| Parameter | GeneProtein | DrugChemical |
| --- | --- | --- |
| *(left out)* | on | on |
| `conflations=none` | off | off |
| `conflations=GeneProtein` | on | off |
| `conflations=DrugChemical` | off | on |
| `conflations=GeneProtein+DrugChemical` | on | on |

It applies only to the params list it is in, and is written the same way in both syntaxes:

```
{{BabelTest|ResolvesWith|CHEBI:31941|PUBCHEM.COMPOUND:43805|conflations=none}}
```

````
```yaml
babel_tests:
  ResolvesWith:
    - [CHEBI:31941, PUBCHEM.COMPOUND:43805]
    - [CHEBI:31941, PUBCHEM.COMPOUND:43805, conflations=none]
```
````

Those two YAML entries ask different questions. With both conflations on, the two oxaliplatin
identifiers give one result if anything joins them; with `conflations=none`, only if Babel puts
them in the same clique.

| To test that… | Write |
| --- | --- |
| Translator users see these as one concept | `ResolvesWith` |
| these are in the same clique | `ResolvesWith` with `conflations=none` |
| DrugChemical conflation is what joins these | `ResolvesWith` with `conflations=DrugChemical`, and `DoesNotResolveWith` with `conflations=none` |
| these are different concepts, even when conflated | `DoesNotResolveWith` |
| these are separate cliques, whether or not a conflation joins them | `DoesNotResolveWith` with `conflations=none` |
| this CURIE's own clique has this label or type, whatever it is conflated with | `HasLabel` or `ResolvesWithType` with `conflations=none` |

The names are case-insensitive. Put the parameter last, so that it is easy to see, though it is
accepted anywhere in the params list. Join two conflations with `+`, not a comma, which YAML would
read as the start of another parameter.

A mistake in it (a misspelling such as `conflation=none`, an unknown conflation, the parameter
twice or on its own) is an error for the whole issue, as an unknown assertion name is, and so is
`conflations:none` or any other `name=value` where a CURIE belongs. As an ordinary failure it would
look like the failure an open issue is expected to have, and nobody would notice. Labels, searches
and synonyms are free text, so one such as `conflation: a review` is left alone; only a single word
like `conflation=` is refused there. NameRes assertions and `Needed` refuse the parameter in the
same way: NameRes indexes its names under the conflated identifier, so there is nothing to choose.
A note in `Needed` can otherwise say anything.

## Limits

Issue bodies are untrusted input — anyone can write one, and nothing reviews it before the
harness parses it and turns it into live NodeNorm and NameRes calls. These caps bound what
one issue can cost. They sit far above anything a real issue contains:

| Limit | Value |
| --- | --- |
| Assertions per issue | 100 |
| Params lists per issue | 1,000 |
| Parameters per issue | 1,000 |
| Characters per parameter | 1,000 |

Exceeding one of the first three fails the whole issue rather than running part of it — split
the assertions across several issues. An individual parameter that is too long, empty, or
contains non-printable characters fails only its own params list; the rest of the issue still
runs.

YAML anchors and aliases (`&name` / `*name`, including merge keys) are rejected: they let a few
hundred bytes expand into megabytes. Duplicate keys in a `babel_tests` block are rejected too,
since YAML would silently keep only the last one — and then the block a reviewer reads would
not be the one that runs.

---

## NodeNorm Assertions

These assertions test the [NodeNorm](https://nodenorm.transltr.io/docs) service.

### Resolves

**Applies to:** NodeNorm

Each CURIE in each params_list must resolve to a non-null result in NodeNorm. Both conflations are on unless it [says otherwise](#choosing-conflations).

**Parameters:** One or more CURIEs per params_list.

**Wiki syntax:**
```
{{BabelTest|Resolves|CHEBI:15365}}
{{BabelTest|Resolves|MONDO:0005015|DOID:9351}}
```

**YAML syntax:**
```yaml
babel_tests:
  Resolves:
    - CHEBI:15365
    - [MONDO:0005015, DOID:9351]
```

---

### DoesNotResolve

**Applies to:** NodeNorm

Each CURIE in each params_list must fail to resolve (return null) in NodeNorm. Use this to confirm that an identifier is intentionally not normalizable. The identifier need not be a well-formed CURIE, but one without a colon fails. Both conflations are on unless it [says otherwise](#choosing-conflations).

**Parameters:** One or more CURIEs per params_list.

**Wiki syntax:**
```
{{BabelTest|DoesNotResolve|FAKENS:99999}}
```

**YAML syntax:**
```yaml
babel_tests:
  DoesNotResolve:
    - FAKENS:99999
```

---

### ResolvesWith

**Applies to:** NodeNorm

All CURIEs within each params_list must resolve to the identical normalized result. Use this to assert that two identifiers are equivalent. Both conflations are on unless it [says otherwise](#choosing-conflations). So identifiers in separate cliques that a conflation joins pass: add `conflations=none` to ask whether they share a clique.

**Parameters:** Two or more CURIEs per params_list. All must resolve to the same result.

**Wiki syntax:**
```
{{BabelTest|ResolvesWith|CHEBI:15365|PUBCHEM.COMPOUND:2244}}
{{BabelTest|ResolvesWith|CHEBI:15365|PUBCHEM.COMPOUND:2244|conflations=none}}
```

**YAML syntax:**
```yaml
babel_tests:
  ResolvesWith:
    - [CHEBI:15365, PUBCHEM.COMPOUND:2244]
    - [MONDO:0005015, DOID:9351]
    - [CHEBI:15365, PUBCHEM.COMPOUND:2244, conflations=none]
```

---

### DoesNotResolveWith

**Applies to:** NodeNorm

The CURIEs within each params_list must NOT all resolve to the same normalized result. Use this to assert that two identifiers are intentionally distinct entities. Both conflations are on unless it [says otherwise](#choosing-conflations). So identifiers in separate cliques that a conflation joins fail: add `conflations=none` to ask only that they are separate cliques.

**Parameters:** Two or more CURIEs per params_list. They must not all resolve to the same result.

**Wiki syntax:**
```
{{BabelTest|DoesNotResolveWith|CHEBI:15365|CHEBI:16856}}
{{BabelTest|DoesNotResolveWith|CHEBI:5931|PUBCHEM.COMPOUND:16131098|conflations=none}}
```

**YAML syntax:**
```yaml
babel_tests:
  DoesNotResolveWith:
    - [CHEBI:15365, CHEBI:16856]
    - [CHEBI:5931, PUBCHEM.COMPOUND:16131098, conflations=none]
```

---

### HasLabel

**Applies to:** NodeNorm

The CURIE must resolve in NodeNorm and its primary label (id.label) must match the expected label exactly (case-sensitive). Both conflations are on unless it [says otherwise](#choosing-conflations). So the label is the one for the whole conflated group: add `conflations=none` to test the label of the CURIE's own clique.

**Parameters:** Exactly two elements per params_list: a CURIE, then the expected label string.

**Wiki syntax:**
```
{{BabelTest|HasLabel|CHEBI:15365|Acetylsalicylic acid}}
{{BabelTest|HasLabel|CHEBI:31690|imatinib methanesulfonate|conflations=none}}
```

**YAML syntax:**
```yaml
babel_tests:
  HasLabel:
    - [CHEBI:15365, Acetylsalicylic acid]
    - [CHEBI:31690, imatinib methanesulfonate, conflations=none]
```

---

### ResolvesWithType

**Applies to:** NodeNorm

Each params_list must have at least two elements: the first is the expected Biolink type (e.g. 'biolink:Gene'), and the remainder are CURIEs that must resolve with that type. Both conflations are on unless it [says otherwise](#choosing-conflations). So a protein conflated with its gene has the types of both: add `conflations=none` to test the types of the CURIE's own clique.

**Parameters:** Each params_list: first element is the expected Biolink type (e.g. `biolink:Gene`), remaining elements are CURIEs.

**Wiki syntax:**
```
{{BabelTest|ResolvesWithType|biolink:Gene|NCBIGene:1}}
{{BabelTest|ResolvesWithType|biolink:Protein|UniProtKB:P04217|conflations=none}}
```

**YAML syntax:**
```yaml
babel_tests:
  ResolvesWithType:
    - [biolink:Gene, NCBIGene:1, HGNC:5]
    - [biolink:Protein, UniProtKB:P04217, conflations=none]
```

---

## NameRes Assertions

These assertions test the [NameRes](https://name-lookup.transltr.io/docs) service.

### SearchByName

**Applies to:** NameRes

Each params_list must have exactly two elements: a search query string and an expected CURIE. The test passes if the CURIE's normalized identifier appears within the top N results (default N=5) when NameRes looks up the search query.

**Parameters:** Each params_list: the **search query string** and the **expected CURIE**. The CURIE is normalized via NodeNorm before matching, with GeneProtein and DrugChemical conflation on, as NameRes indexes its cliques.

**Wiki syntax:**
```
{{BabelTest|SearchByName|water|CHEBI:15377}}
```

**YAML syntax:**
```yaml
babel_tests:
  SearchByName:
    - [water, CHEBI:15377]
    - [diabetes, MONDO:0005015]
```

---

### ShouldNotHaveSynonym

**Applies to:** NameRes

Each params_list must have a CURIE followed by one or more synonyms. The CURIE is normalized via NodeNorm with GeneProtein and DrugChemical conflation on, as NameRes indexes its cliques, and each synonym passes if it is not among the names NameRes lists for that clique on `/synonyms`. The comparison is exact, including case.

**Parameters:** Each params_list: a **CURIE**, then one or more **synonyms** it should not have. The CURIE need not be the preferred identifier; it is normalized via NodeNorm first, and the test fails if NameRes has no record for the result rather than passing on nothing. A synonym containing `|` must use the YAML syntax, since the wiki syntax splits on it. A synonym containing a character Python does not count as printable, such as a non-breaking space or a control character, is refused in either syntax, so such a name cannot be asserted against.

**Wiki syntax:**
```
{{BabelTest|ShouldNotHaveSynonym|NCBIGene:828367|''cytochrome P450}}
```

**YAML syntax:**
```yaml
babel_tests:
  ShouldNotHaveSynonym:
    - [NCBIGene:828367, "''cytochrome P450"]
```

---

## Special Assertions

### Needed

**Applies to:** NodeNorm and NameRes

Marks an issue as needing a test — always fails as a reminder to add real assertions.

**Wiki syntax:**
```
{{BabelTest|Needed}}
```

**YAML syntax:**
```yaml
babel_tests:
  Needed:
    - placeholder
```

---

## Adding a New Assertion Type

1. Choose the right module:
   - `nodenorm.py` — for NodeNorm-only assertions (subclass `NodeNormTest`, override `test_params_list`)
   - `nameres.py` — for NameRes-only assertions (subclass `NameResTest`, override `test_params_list`)
   - `common.py` — for assertions that apply to both services (subclass `AssertionHandler`, override `test_with_nodenorm` and/or `test_with_nameres`)

2. Give the class its five documentation attributes:
   - `NAME` — **must be all lowercase.** Assertions are matched case-insensitively by
     lowercasing whatever the issue wrote, so a `NAME` containing any uppercase could
     never be matched. Registration rejects it rather than letting it fail silently.
   - `DESCRIPTION` — one line, shown under the heading here.
   - `PARAMETERS` — what each element of a params_list means, and how many are expected.
   - `WIKI_EXAMPLES` — complete `{{BabelTest|...}}` lines, reproduced verbatim.
   - `YAML_PARAMS` — indented list entries for the YAML example.

   Every example must pass, since readers copy them to try the syntax:
   `tests/test_environment/test_assertion_examples.py` runs them against each target.

   These are rendered into this file, so write them for someone reading this README
   rather than for someone reading the class.

3. Declare how many params a params_list may have with `MIN_PARAMS` and `MAX_PARAMS`
   (default: one or more). Arity is checked during preparation, so a params_list of the
   wrong length is rejected before any CURIE is looked up and `test_params_list()` never
   sees it — do not re-check it by hand.

4. Implement `test_params_list()` (or both `test_with_*` methods for `AssertionHandler`
   subclasses). It receives one params_list at a time, of a length you declared, already
   stripped and — unless the handler sets `VALIDATE_CURIES = False` — with its CURIEs
   validated and pre-warmed in the NodeNorm cache, so you can index into it directly.
   The NodeNorm service it is given already applies the conflations, including any the
   params_list chose, so call `normalize_curie()` and `normalize_curies()` without any
   conflation parameters. A `conflations=` parameter is taken out before the params are
   counted or passed on.
   Yield one result per thing checked, usually one per CURIE, so a failure names the CURIE
   that failed. Override `curie_params()` if some params are not CURIEs; see `HasLabel`
   and `SearchByName`. The others are taken for free text, in which a mistaken
   `conflations=` is mostly let through: if they are not, override `non_text_params()`
   too, as `ResolvesWithType` does.

5. Implement `describe()`, which says in words what one params_list asserts ("`CHEBI:15365`
   resolves with `PUBCHEM.COMPOUND:2244`"). The dashboard shows it beside the issue's results, to
   readers who may not know the syntax. It gets params of the right number, with any
   `conflations=` taken out, which is described for it.

6. Import it in `__init__.py` and add an instance to `ASSERTION_HANDLERS`. Order does not
   matter — this file groups handlers by the service they test.

7. Run `uv run python -m babel_validation.assertions.gen_docs` to regenerate `README.md`,
   and `uv run pytest -m unit` to confirm the checked-in copy is in sync.
