"""Generate assertions/README.md from handler class attributes.

Run:
    uv run python -m babel_validation.assertions.gen_docs
"""

from pathlib import Path

from babel_validation.assertions import (
    ASSERTION_HANDLERS,
    AssertionHandler,
    NameResTest,
    NodeNormTest,
)

README_PATH = Path(__file__).parent / "README.md"

INTRO = """\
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
"""

ADDING_NEW = """\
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
"""

_GROUP_HEADERS: dict[str, str] = {
    "NodeNorm": (
        "## NodeNorm Assertions\n\nThese assertions test the [NodeNorm](https://nodenorm.transltr.io/docs) service."
    ),
    "NameRes": (
        "## NameRes Assertions\n\nThese assertions test the [NameRes](https://name-lookup.transltr.io/docs) service."
    ),
    "NodeNorm and NameRes": "## Special Assertions",
}


def _applies_to(h: AssertionHandler) -> str:
    """Which service(s) this handler tests; also the key into _GROUP_HEADERS.

    A handler that subclasses neither base overrides the test_with_* methods
    directly and so applies to both.
    """
    if isinstance(h, NodeNormTest):
        return "NodeNorm"
    if isinstance(h, NameResTest):
        return "NameRes"
    return "NodeNorm and NameRes"


def _render_handler(h: AssertionHandler) -> str:
    """Render one handler's README section from its documentation attributes.

    Reads them with getattr defaults so that a handler missing one still renders
    (as an empty section) instead of breaking the whole README.
    """
    name = h.display_name()
    service = _applies_to(h)
    description = getattr(h, "DESCRIPTION", "")
    parameters = getattr(h, "PARAMETERS", "")
    wiki_examples = getattr(h, "WIKI_EXAMPLES", [])
    yaml_params = getattr(h, "YAML_PARAMS", "")

    parts = []
    parts.append(f"### {name}\n")
    parts.append(f"**Applies to:** {service}\n")
    parts.append(f"{description}\n")

    if parameters:
        parts.append(f"**Parameters:** {parameters}\n")

    wiki_block = "\n".join(wiki_examples)
    parts.append(f"**Wiki syntax:**\n```\n{wiki_block}\n```\n")

    parts.append(f"**YAML syntax:**\n```yaml\nbabel_tests:\n  {name}:\n{yaml_params}\n```\n")

    parts.append("---\n")

    return "\n".join(parts)


def generate_readme() -> str:
    """Render the complete README.md content. Pure — writing it is the caller's job.

    Kept side-effect free so test_assertions_docs.py can compare the rendered
    output against the checked-in file without touching the filesystem.
    """
    sections = [INTRO]

    # Group by service rather than by registration order, so a handler added
    # anywhere in ASSERTION_HANDLERS still renders under the right heading.
    for service, header in _GROUP_HEADERS.items():
        handlers = [h for h in ASSERTION_HANDLERS.values() if _applies_to(h) == service]
        if not handlers:
            continue
        sections.append(header + "\n")
        sections.extend(_render_handler(h) for h in handlers)

    sections.append(ADDING_NEW)
    return "\n".join(sections)


if __name__ == "__main__":
    content = generate_readme()
    README_PATH.write_text(content, encoding="utf-8")
    print(f"Written to {README_PATH}")
