#
# issue_assertions.py - what a GitHub issue's assertions say, for the dashboard to show
#
# The issue tests record this for each issue (--report-jsonl), and generate_report.py publishes it
# beside the issue's results, so that a reader can see what was tested without opening the issue.
#
# It is written to the raw JSONL once per target and into a public page, and an issue may hold a
# thousand params lists of thousand-character params, so everything here has a limit, which
# generate_report.py sets.
#

from babel_validation.assertions import ASSERTION_HANDLERS, ParamsList
from babel_validation.tools.generate_report import (
    MAX_CURIE_CHARS,
    MAX_CURIES_PER_STATEMENT,
    MAX_STATEMENT_CHARS,
    MAX_STATEMENTS,
)


def recorded_assertions(assertions) -> dict:
    """
    An issue's assertions as {"total": N, "statements": [{"text": ..., "curies": [...]}, ...]}, one
    statement for each params list, in the order the issue has them.

    `total` counts them all, so that a list that was cut short can say so. The text and the CURIEs
    come from the issue and are as untrusted as it is: generate_report.py checks and escapes them.

    :param assertions: Assertion objects, or anything else with an `assertion` and `param_sets`.
    """
    statements = []
    total = 0
    for assertion in assertions:
        # A params list is optional for an assertion that ignores its params, such as Needed.
        for params in assertion.param_sets or [[]]:
            total += 1
            if len(statements) < MAX_STATEMENTS:
                statements.append(_statement(assertion.assertion, params))
    return {"total": total, "statements": statements}


def _statement(name: str, params: ParamsList) -> dict:
    handler = ASSERTION_HANDLERS.get(name.lower())
    if handler is None:
        # The issue's test fails for this by itself, naming the assertion.
        text, curies = f"{name}: {', '.join(params)} (unknown assertion)", []
    else:
        text, curies = handler.describe_params_list(params)
    if len(text) > MAX_STATEMENT_CHARS:
        text = text[:MAX_STATEMENT_CHARS] + "…"
    # A CURIE is left out rather than cut short, because part of one is a different CURIE.
    curies = [curie for curie in dict.fromkeys(curies) if len(curie) <= MAX_CURIE_CHARS]
    return {"text": text, "curies": curies[:MAX_CURIES_PER_STATEMENT]}
