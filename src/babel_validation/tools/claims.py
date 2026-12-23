#
# claims.py - what a set of BabelTest assertions says, one checkable statement at a time
#
# A "claim" is one CURIE that should resolve, one set of CURIEs that should share a clique, one
# (query, CURIE) search, with the conflations it runs with. Comparing claims rather than text means
# that the wiki and YAML syntaxes, or the same CURIEs in another order, compare equal, and that a
# one-line edit to a YAML block is a change to one claim.
#
# The text is untrusted (see AGENTS.md, "Untrusted Input"): it is only parsed here, never run.
#

import yaml

from babel_validation.assertions import ASSERTION_HANDLERS
from babel_validation.sources.github.github_issues_test_cases import parse_babel_tests


def parse(text: str | None, source_id: str) -> dict:
    """Parse assertions as the harness would. Never raises: a parse error is a result."""
    if not text:
        return {"assertions": [], "error": None, "unknown": []}
    try:
        assertions = parse_babel_tests(text, source_id=source_id)
    # Malformed YAML is a YAMLError, which is not a ValueError; a list as a mapping key, a TypeError.
    except (ValueError, TypeError, yaml.YAMLError) as error:
        return {"assertions": [], "error": repr(str(error)[:300]), "unknown": []}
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
            params = [p.strip() for p in params if p.strip()]
            # An unknown assertion has no default, and nothing has checked its options.
            params, conflations = handler.split_params(params) if handler else (params, None)
            key = (name, conflations)
            if name in ("resolves", "doesnotresolve"):
                out.update((*key, p) for p in params)
            elif name in ("resolveswith", "doesnotresolvewith"):
                out.add((*key, frozenset(params)))
            elif name == "resolveswithtype" and params:
                out.update((*key, params[0].lower(), p) for p in params[1:])
            elif name in ("haslabel", "searchbyname", "shouldnothavesynonym") and params:
                out.add((*key, params[0].lower(), *params[1:]))
            else:
                out.add((*key, tuple(params)))
    return out
