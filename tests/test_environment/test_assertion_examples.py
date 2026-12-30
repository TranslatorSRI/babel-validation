"""The examples in assertions/README.md, which readers copy into an issue to try the syntax.

An example that fails teaches its reader that the syntax is broken, so each has to be valid and
to pass on every target. They are read from the rendered README section, as a reader copies them.
"""

import pytest

from babel_validation import CachedNameRes, CachedNodeNorm, parse_babel_tests, run_assertions
from babel_validation.assertions import ASSERTION_HANDLERS
from babel_validation.assertions.gen_docs import _render_handler


def _examples(name):
    """Every example of one assertion: its wiki lines, then its YAML block."""
    handler = ASSERTION_HANDLERS[name]
    examples = parse_babel_tests(_render_handler(handler), source_id="assertions/README.md")
    assert len(examples) == len(handler.WIKI_EXAMPLES) + 1, "an example was not read as a BabelTest"
    return examples


@pytest.mark.unit
@pytest.mark.parametrize("name", ASSERTION_HANDLERS)
def test_examples_are_valid(name):
    for example in _examples(name):
        for param_set in example.param_sets:
            assert ASSERTION_HANDLERS[name].why_rejected(param_set) is None


# Needed always fails: it marks a test that has not been written.
@pytest.mark.parametrize("name", [name for name in ASSERTION_HANDLERS if name != "needed"])
def test_examples_pass(target_info, name):
    report = run_assertions(
        "assertions/README.md",
        "",
        "closed",
        _examples(name),
        nodenorm=CachedNodeNorm.from_url(target_info["NodeNormURL"]),
        nameres=CachedNameRes.from_url(target_info["NameResURL"]),
    )
    if report.error is not None:
        raise report.error
    assert report.all_passed, f"Examples that fail: {[result.message for result in report.failed_results]!r}"
