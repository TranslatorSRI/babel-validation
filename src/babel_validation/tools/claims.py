#
# claims.py - what a set of BabelTest assertions says, one checkable statement at a time
#
# A "claim" is one CURIE that should resolve, one set of CURIEs that should share a clique, one
# (query, CURIE) search, with the conflations it runs with. Comparing claims rather than text means
# that the wiki and YAML syntaxes, or the same CURIEs in another order, compare equal, and that a
# one-line edit to a YAML block is a change to one claim.
#
# Claims keep each CURIE as it was written, but compare_claims() matches two that differ only in how
# their CURIEs are spelled, and lists them. CURIEs are case-sensitive by definition, but Translator
# mostly treats them as case-insensitive, so `mesh:d1` for `MESH:D1` is a test to correct, not a
# different test. So is a percent-encoded one (`MESH%3AD1`), usually pasted from a URL. A label, a
# synonym or a Biolink type is never matched loosely: the assertions compare those exactly, so a
# ResolvesWithType with its type in the wrong case can never pass.
#
# The text is untrusted (see AGENTS.md, "Untrusted Input"): it is only parsed here, never run.
#

import collections
import urllib.parse

from babel_validation.assertions import ASSERTION_HANDLERS, CONFLATIONS_KEY
from babel_validation.sources.github.github_issues_test_cases import parse_babel_tests


def parse(text: str | None, source_id: str) -> dict:
    """Parse assertions as the harness would. Never raises: a parse error is a result."""
    if not text:
        return {"assertions": [], "error": None, "unknown": []}
    try:
        assertions = parse_babel_tests(text, source_id=source_id)
    # Every Exception, as runner.py catches: besides ValueError and YAMLError, PyYAML's constructors
    # raise whatever they run into (IndexError for `!!int ""`, KeyError for `!!bool maybe`), and one
    # issue that did so would lose the whole run. The type is named as a KeyError's text is only the key.
    except Exception as error:
        return {"assertions": [], "error": repr(f"{type(error).__name__}: {error}"[:300]), "unknown": []}
    unknown = sorted({a.assertion for a in assertions if a.assertion.lower() not in ASSERTION_HANDLERS})
    return {"assertions": assertions, "error": None, "unknown": unknown}


def claims(assertions) -> set[tuple]:
    """
    Each assertion's param sets as the separate statements they make, in a comparable form.

    Each starts with the assertion's name and the conflations it runs with: the same CURIEs with
    and without a conflation are different statements, and naming the default changes nothing.
    """
    out = set()
    for assertion in assertions:
        name = assertion.assertion.lower()
        handler = ASSERTION_HANDLERS.get(name)
        for params in assertion.param_sets:
            # An unknown assertion has no default, and nothing has checked its options. Empty params
            # are dropped only afterwards: split_params() accepted these params as they were written
            # when the Assertion was made, and can raise ValueError on what is left without them.
            params, conflations = handler.split_params(params) if handler else (params, None)
            params = [p.strip() for p in params if p.strip()]
            key = (name, conflations)
            if name in ("resolves", "doesnotresolve"):
                out.update((*key, p) for p in params)
            elif name in ("resolveswith", "doesnotresolvewith"):
                out.add((*key, frozenset(params)))
            elif name in ("resolveswithtype", "shouldnothavesynonym") and len(params) > 1:
                # A type and the CURIEs that should have it, or a CURIE and the synonyms it should
                # not: the handlers check each of the later params on its own.
                out.update((*key, params[0], p) for p in params[1:])
            elif name == "searchbyname" and params:
                # The query. In HasLabel and ShouldNotHaveSynonym the first param is a CURIE.
                out.add((*key, params[0].lower(), *params[1:]))
            else:
                out.add((*key, *params))
    return out


def percent_decoded(text: str) -> str:
    """*text* with its percent-encoding undone, however many times (up to five) it was applied."""
    for _ in range(5):
        decoded = urllib.parse.unquote(text)
        if decoded == text:
            break
        text = decoded
    return text


def curie_key(curie: str) -> str:
    """What two spellings of one CURIE have in common: see the comment at the top of this file."""
    return percent_decoded(curie).casefold()


def _claim_key(claim: tuple) -> tuple:
    """A claim with curie_key() in place of each of its CURIEs, and everything else as it is."""
    name, conflations, *params = claim
    handler = ASSERTION_HANDLERS.get(name)
    if handler is None:
        return claim
    curies = handler.curie_params(params)

    def key(param):
        if isinstance(param, frozenset):  # only ever CURIEs: see claims()
            return frozenset(map(curie_key, param))
        return curie_key(param) if param in curies else param

    return (name, conflations, *map(key, params))


def compare_claims(before: set[tuple], after: set[tuple]) -> tuple[list[tuple], set[tuple], set[tuple]]:
    """
    How *after* differs from *before*: (respelled, removed, added).

    `respelled` pairs a claim of *before* with one of *after* that differs only in how its CURIEs are
    spelled; neither is in `removed` or `added`. Claims in both sets are in none of the three.
    """
    removed, added = before - after, after - before
    candidates = collections.defaultdict(list)
    for claim in sorted(added, key=claim_text, reverse=True):
        candidates[_claim_key(claim)].append(claim)
    respelled = []
    for claim in sorted(removed, key=claim_text):
        if candidates[_claim_key(claim)]:
            respelled.append((claim, candidates[_claim_key(claim)].pop()))
    return respelled, removed - {old for old, _ in respelled}, added - {new for _, new in respelled}


def claim_text(claim: tuple) -> str:
    """
    One of claims()'s tuples as a line of text, the same for equal claims.

    It reads like the wiki syntax with the conflations always named, as in
    ``ResolvesWith|CHEBI:1|CHEBI:2|conflations=DrugChemical+GeneProtein``, but it is for reading and
    counting, not for running: claims() has put a search query in lower case.
    """
    name, conflations, *params = claim
    handler = ASSERTION_HANDLERS.get(name)
    fields = [handler.display_name() if handler else name]
    for param in params:
        fields.extend(sorted(param) if isinstance(param, frozenset) else [param])
    if handler and handler.TAKES_CONFLATIONS:
        fields.append(f"{CONFLATIONS_KEY}={'+'.join(sorted(conflations)) or 'none'}")
    return "|".join(fields)
