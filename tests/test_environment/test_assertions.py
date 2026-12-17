"""Unit tests for the assertion handlers, with NodeNorm's HTTP layer stubbed out.

These run against the real CachedNodeNorm so that the bulk-normalization contract
(one entry per requested CURIE) is exercised, not just re-stated by a fake.
"""

import pytest

from babel_validation.assertions import ASSERTION_HANDLERS, NodeNormTest, _register, split_conflations
from babel_validation.assertions.gen_docs import generate_readme
from babel_validation.assertions.nodenorm import (
    DoesNotResolveHandler,
    DoesNotResolveWithHandler,
    ResolvesHandler,
    ResolvesWithHandler,
)
from babel_validation.core.testrow import TestStatus
from babel_validation.services import nodenorm as nodenorm_service


def _node(identifier, label):
    return {"id": {"identifier": identifier, "label": label}, "type": ["biolink:SmallMolecule"]}


# A:1 and B:1 are equivalent; C:1 is a distinct entity; D:1 is dropped from the
# response entirely, which is what NodeNorm does for some unknown identifiers.
FAKE_NODENORM_DB = {
    "A:1": _node("A:1", "alpha"),
    "B:1": _node("A:1", "alpha"),
    "C:1": _node("C:1", "gamma"),
    # NodeNorm may leave out a node's label and its types.
    "E:1": {"id": {"identifier": "E:1"}},
    "F:1": _node("F:1", "phi"),
}

# What changes when NodeNorm is asked for DrugChemical conflation: F:1 is in a group led by A:1.
FAKE_DRUGCHEMICAL_CONFLATED = {"F:1": _node("A:1", "alpha")}


@pytest.fixture
def nodenorm(monkeypatch):
    """A CachedNodeNorm backed by FAKE_NODENORM_DB.

    Its .post_calls lists the CURIEs of each request and .post_params the other parameters.
    """
    calls = []
    params = []

    class FakeResponse:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    def fake_post(url, json=None, timeout=None):
        calls.append(json["curies"])
        params.append({k: v for k, v in json.items() if k != "curies"})
        db = FAKE_NODENORM_DB
        if json.get("drug_chemical_conflate"):
            db = db | FAKE_DRUGCHEMICAL_CONFLATED
        return FakeResponse({c: db[c] for c in json["curies"] if c in db})

    monkeypatch.setattr(nodenorm_service.requests, "post", fake_post)
    service = nodenorm_service.CachedNodeNorm("http://fake-nodenorm.example/")
    service.post_calls = calls
    service.post_params = params
    return service


def _messages(results):
    return [(r.status, r.message) for r in results]


@pytest.mark.unit
def test_normalize_curies_covers_every_requested_curie(nodenorm):
    """NodeNorm omitting a CURIE must surface as None, not as a missing key."""
    results = nodenorm.normalize_curies(["A:1", "D:1"])
    assert list(results) == ["A:1", "D:1"]
    assert results["D:1"] is None


@pytest.mark.unit
def test_resolves_with_fails_on_omitted_curie(nodenorm):
    results = list(ResolvesWithHandler().test_with_nodenorm([["A:1", "D:1"]], nodenorm, "test"))
    failures = [m for status, m in _messages(results) if status == TestStatus.Failed]
    assert any("D:1" in m for m in failures), _messages(results)


@pytest.mark.unit
def test_does_not_resolve_with_fails_on_omitted_curie(nodenorm):
    """The 'every CURIE must resolve' guard must see the dropped CURIE."""
    results = list(DoesNotResolveWithHandler().test_with_nodenorm([["A:1", "C:1", "D:1"]], nodenorm, "test"))
    assert all(status == TestStatus.Failed for status, _ in _messages(results)), _messages(results)
    assert any("D:1" in m for _, m in _messages(results))


@pytest.mark.unit
def test_resolves_with_blames_the_odd_curie_out(nodenorm):
    """The canonical identifier comes from the first param, so C:1 is the failure."""
    results = list(ResolvesWithHandler().test_with_nodenorm([["A:1", "B:1", "C:1"]], nodenorm, "test"))
    failures = [m for status, m in _messages(results) if status == TestStatus.Failed]
    assert len(failures) == 1 and failures[0].startswith("Resolved C:1"), _messages(results)


@pytest.mark.unit
def test_does_not_resolve_accepts_a_malformed_identifier(nodenorm):
    """A junk identifier is exactly what DoesNotResolve exists to assert about."""
    results = list(DoesNotResolveHandler().test_with_nodenorm([["NOT A PREFIX: 1"]], nodenorm, "test"))
    assert [status for status, _ in _messages(results)] == [TestStatus.Passed], _messages(results)


@pytest.mark.unit
def test_does_not_resolve_fails_an_identifier_without_a_colon(nodenorm):
    """It could never resolve, so it would pass whatever NodeNorm holds."""
    results = list(DoesNotResolveHandler().test_with_nodenorm([["FAKENS:1", "15365"]], nodenorm, "test"))
    assert [status for status, _ in _messages(results)] == [TestStatus.Failed], _messages(results)
    assert "'15365'" in results[0].message and nodenorm.post_calls == []


@pytest.mark.unit
def test_surrounding_whitespace_is_stripped(nodenorm):
    results = list(ResolvesHandler().test_with_nodenorm([["  A:1  "]], nodenorm, "test"))
    assert [status for status, _ in _messages(results)] == [TestStatus.Passed], _messages(results)


@pytest.mark.unit
def test_search_by_name_validates_and_warms_before_calling_nodenorm(nodenorm):
    """The NameRes path gets the same CURIE validation as the NodeNorm path."""
    handler = ASSERTION_HANDLERS["searchbyname"]
    results = list(handler.test_with_nameres([["water", "not a curie"]], nodenorm, None, 5, "test"))
    assert [status for status, _ in _messages(results)] == [TestStatus.Failed], _messages(results)
    assert nodenorm.post_calls == []


@pytest.mark.unit
def test_search_by_name_survives_node_without_label(nodenorm):
    class FakeNameRes:
        def lookup(self, query, **params):
            return [{"curie": "E:1"}]

    handler = ASSERTION_HANDLERS["searchbyname"]
    results = list(handler.test_with_nameres([["something", "E:1"]], nodenorm, FakeNameRes(), 5, "test"))
    assert [status for status, _ in _messages(results)] == [TestStatus.Passed], _messages(results)


@pytest.mark.unit
def test_search_by_name_normalizes_as_nameres_conflates(nodenorm):
    """NameRes returns a DrugChemical group's leader, A:1, never the member F:1 an issue may name."""

    class ConflatedNameRes:
        def lookup(self, query, **params):
            return [{"curie": "A:1"}]

    handler = ASSERTION_HANDLERS["searchbyname"]
    results = list(handler.test_with_nameres([["phi", "F:1"]], nodenorm, ConflatedNameRes(), 5, "test"))
    assert [status for status, _ in _messages(results)] == [TestStatus.Passed], _messages(results)
    # One NodeNorm request: the cache warming used the same parameters as the lookup.
    assert nodenorm.post_params == [{"conflate": True, "drug_chemical_conflate": True}]


class FakeSynonymsNameRes:
    """Answers /synonyms for A:1 only, as NameRes answers for a clique's preferred CURIE."""

    def __init__(self):
        self.asked = []

    def synonyms(self, curies):
        self.asked.extend(curies)
        return {c: ({"curie": "A:1", "names": ["alpha", "''alpha"]} if c == "A:1" else {}) for c in curies}


@pytest.mark.unit
def test_should_not_have_synonym_checks_each_synonym_exactly(nodenorm):
    nameres = FakeSynonymsNameRes()
    handler = ASSERTION_HANDLERS["shouldnothavesynonym"]
    results = list(handler.test_with_nameres([["A:1", "''alpha", "beta", "Alpha"]], nodenorm, nameres, 5, "test"))
    # "Alpha" passes: the comparison is exact, so a case variant is not the synonym.
    assert [status for status, _ in _messages(results)] == [
        TestStatus.Failed,
        TestStatus.Passed,
        TestStatus.Passed,
    ], _messages(results)
    assert "\"''alpha\"" in results[0].message


@pytest.mark.unit
def test_should_not_have_synonym_asks_nameres_for_the_normalized_curie(nodenorm):
    """NameRes answers {} for a non-preferred CURIE, which would make every synonym 'absent'."""
    nameres = FakeSynonymsNameRes()
    handler = ASSERTION_HANDLERS["shouldnothavesynonym"]
    results = list(handler.test_with_nameres([["B:1", "''alpha"]], nodenorm, nameres, 5, "test"))
    assert nameres.asked == ["A:1"]
    assert [status for status, _ in _messages(results)] == [TestStatus.Failed], _messages(results)
    assert "normalized to 'A:1'" in results[0].message


@pytest.mark.unit
@pytest.mark.parametrize(
    "curie, asks_nameres",
    [
        ("C:1", True),  # NodeNorm knows it, NameRes has no record: {}
        ("D:1", False),  # NodeNorm leaves it out, so there is nothing to ask NameRes about
    ],
)
def test_should_not_have_synonym_fails_rather_than_passing_on_nothing(nodenorm, curie, asks_nameres):
    nameres = FakeSynonymsNameRes()
    handler = ASSERTION_HANDLERS["shouldnothavesynonym"]
    results = list(handler.test_with_nameres([[curie, "anything"]], nodenorm, nameres, 5, "test"))
    assert [status for status, _ in _messages(results)] == [TestStatus.Failed], _messages(results)
    assert bool(nameres.asked) == asks_nameres


@pytest.mark.unit
def test_should_not_have_synonym_normalizes_as_nameres_conflates(nodenorm):
    """NameRes keys a DrugChemical group's record on the group's leader, as conflated NodeNorm does.

    Unconflated, F:1 normalizes to itself, which NameRes has no record for.
    """
    nameres = FakeSynonymsNameRes()
    handler = ASSERTION_HANDLERS["shouldnothavesynonym"]
    results = list(handler.test_with_nameres([["F:1", "beta"]], nodenorm, nameres, 5, "test"))
    assert nameres.asked == ["A:1"]
    assert [status for status, _ in _messages(results)] == [TestStatus.Passed], _messages(results)
    # One NodeNorm request: the cache warming used the same parameters as the lookup.
    assert nodenorm.post_params == [{"conflate": True, "drug_chemical_conflate": True}]


@pytest.mark.unit
def test_should_not_have_synonym_tells_a_dropped_curie_from_an_empty_record(nodenorm):
    """A CURIE left out of the response is a NameRes fault, not 'no record'."""

    class DroppingNameRes:
        def synonyms(self, curies):
            return {}

    handler = ASSERTION_HANDLERS["shouldnothavesynonym"]
    results = list(handler.test_with_nameres([["A:1", "beta"]], nodenorm, DroppingNameRes(), 5, "test"))
    assert [status for status, _ in _messages(results)] == [TestStatus.Failed], _messages(results)
    assert "left 'A:1' out of its /synonyms response" in results[0].message


@pytest.mark.unit
def test_should_not_have_synonym_accepts_a_pipe_but_refuses_a_non_printable_synonym(nodenorm):
    """Pins what PARAMETERS documents: '|' works from YAML, a non-breaking space never does."""
    nameres = FakeSynonymsNameRes()
    handler = ASSERTION_HANDLERS["shouldnothavesynonym"]
    results = list(handler.test_with_nameres([["A:1", "al|pha"], ["A:1", "al pha"]], nodenorm, nameres, 5, "test"))
    statuses = [status for status, _ in _messages(results)]
    assert statuses == [TestStatus.Passed, TestStatus.Failed], _messages(results)
    assert "non-printable" in results[1].message
    assert nameres.asked == ["A:1"], "the refused params_list must not reach NameRes"


@pytest.mark.unit
def test_resolves_with_type_survives_node_without_type(nodenorm):
    handler = ASSERTION_HANDLERS["resolveswithtype"]
    results = list(handler.test_with_nodenorm([["biolink:Gene", "E:1"]], nodenorm, "test"))
    assert [status for status, _ in _messages(results)] == [TestStatus.Failed], _messages(results)
    assert "biolink:Gene" in results[0].message


@pytest.mark.unit
@pytest.mark.parametrize("name", [name for name, h in ASSERTION_HANDLERS.items() if isinstance(h, NodeNormTest)])
def test_nodenorm_assertions_state_both_conflations(nodenorm, name):
    """Every NodeNorm request names both conflations, so no server's default decides the result.

    Exactly one request: a lookup with other parameters than the warmed cache's would make a second.
    """
    params = {"haslabel": ["A:1", "alpha"], "resolveswithtype": ["biolink:SmallMolecule", "A:1", "C:1"]}
    list(ASSERTION_HANDLERS[name].test_with_nodenorm([params.get(name, ["A:1", "C:1"])], nodenorm, "test"))
    assert nodenorm.post_params == [{"conflate": True, "drug_chemical_conflate": True}]


@pytest.mark.unit
def test_a_message_says_which_conflations_were_asked_for(nodenorm):
    [result] = ResolvesHandler().test_with_nodenorm([["D:1"]], nodenorm, "test")
    assert "[conflations=GeneProtein+DrugChemical]" in result.message


@pytest.mark.unit
def test_an_unknown_conflation_is_refused_rather_than_left_off(nodenorm):
    with pytest.raises(ValueError, match="Unknown conflations"):
        nodenorm_service.ConflatedNodeNorm(nodenorm, {"drug_chemical"})


@pytest.mark.unit
def test_resolves_with_sees_a_drugchemical_group_as_one(nodenorm):
    """F:1 is only in A:1's group through DrugChemical conflation, so the pair resolves together."""
    for handler, expected in (
        (ResolvesWithHandler(), TestStatus.Passed),
        (DoesNotResolveWithHandler(), TestStatus.Failed),
    ):
        results = list(handler.test_with_nodenorm([["A:1", "F:1"]], nodenorm, "test"))
        assert {status for status, _ in _messages(results)} == {expected}, _messages(results)


@pytest.mark.unit
@pytest.mark.parametrize(
    "option, conflate, drug_chemical_conflate",
    [
        ("conflations=none", False, False),
        ("conflations=GeneProtein", True, False),
        ("conflations=DrugChemical", False, True),
        ("conflations=GeneProtein+DrugChemical", True, True),
        (" Conflations = drugchemical + GENEPROTEIN ", True, True),
    ],
)
@pytest.mark.parametrize("name", [name for name, h in ASSERTION_HANDLERS.items() if isinstance(h, NodeNormTest)])
def test_a_params_list_chooses_its_conflations(nodenorm, name, option, conflate, drug_chemical_conflate):
    """In any position, and without counting as one of the assertion's params."""
    params = {"haslabel": ["A:1", "alpha"], "resolveswithtype": ["biolink:SmallMolecule", "A:1", "C:1"]}
    params = params.get(name, ["A:1", "C:1"])
    for with_option in ([*params, option], [option, *params]):
        nodenorm.post_params.clear()
        nodenorm.cache.clear()
        results = list(ASSERTION_HANDLERS[name].test_with_nodenorm([with_option], nodenorm, "test"))
        assert nodenorm.post_params == [{"conflate": conflate, "drug_chemical_conflate": drug_chemical_conflate}], (
            _messages(results)
        )


@pytest.mark.unit
def test_params_lists_with_different_conflations_get_their_own_answers(nodenorm):
    """F:1 joins A:1 only through DrugChemical conflation, so an answer shared through the cache
    would change a result. One request per choice, however many params_lists make it."""
    pair = ["A:1", "F:1"]
    none, drug_chemical = [*pair, "conflations=none"], [*pair, "conflations=DrugChemical"]
    results = list(DoesNotResolveWithHandler().test_with_nodenorm([pair, none, drug_chemical, none], nodenorm, "test"))
    passed, failed = TestStatus.Passed, TestStatus.Failed
    assert [status for status, _ in _messages(results)] == [failed, passed, failed, passed], _messages(results)
    assert len(nodenorm.post_calls) == 3
    assert "[conflations=none]" in results[1].message


@pytest.mark.unit
@pytest.mark.parametrize(
    "params, message",
    [
        (["A:1", "conflations="], "Unknown conflations"),
        (["A:1", "conflations=drug_chemical"], "Unknown conflations"),
        (["A:1", "conflations=none+GeneProtein"], "Unknown conflations"),
        (["A:1", "conflations=GeneProtein,DrugChemical"], r"Unknown conflations .* joined with '\+'"),
        (["A:1", "conflations=GeneProtein", "DrugChemical"], "'DrugChemical' is on its own"),
        (["A:1", "conflations=none", "conflations=none"], "given twice"),
        (["conflations=none"], "nothing else"),
    ],
)
def test_a_mistaken_conflations_option_is_an_error(params, message):
    with pytest.raises(ValueError, match=message):
        split_conflations(params)


@pytest.mark.unit
@pytest.mark.parametrize(
    "name, params",
    [
        ("resolves", ["A:1", "conflation=none"]),
        ("resolves", ["A:1", "drug_chemical_conflate=false"]),
        # These two pass for CURIEs, so they would otherwise be looked up.
        ("resolves", ["A:1", "conflations:none"]),
        ("resolves", ["A:1", "conflations:x=none"]),
        ("haslabel", ["A:1", "conflation=none"]),
        ("shouldnothavesynonym", ["A:1", "x", "conflation=none"]),
        ("searchbyname", ["water", "conflations:none"]),
        # A Biolink type is not a CURIE to look up, but it is not free text either.
        ("resolveswithtype", ["conflations:none", "biolink:Gene", "A:1"]),
        # One param too many, so the option may be the one standing where the free text belongs.
        ("haslabel", ["A:1", "alpha", "conflations:none"]),
        ("haslabel", ["A:1", "conflations:none", "alpha"]),
        ("searchbyname", ["conflations:none", "water", "A:1"]),
    ],
)
def test_an_option_named_almost_like_conflations_is_an_error(name, params):
    with pytest.raises(ValueError, match="Unknown option"):
        ASSERTION_HANDLERS[name].split_params(params)


@pytest.mark.unit
@pytest.mark.parametrize(
    "name, params",
    [
        ("resolves", ["A:1", "conlfations=none"]),
        ("doesnotresolve", ["A:1", "conlfations=none"]),
        ("resolveswithtype", ["biolink:Gene", "A:1", "gene_protein=false"]),
        ("haslabel", ["A:1", "alpha", "conlfations=none"]),
        ("searchbyname", ["water", "A:1", "conlfations=none"]),
    ],
)
def test_a_misspelled_option_is_an_error_where_a_curie_belongs(name, params):
    with pytest.raises(ValueError, match="neither a CURIE nor an option"):
        ASSERTION_HANDLERS[name].split_params(params)


@pytest.mark.unit
@pytest.mark.parametrize(
    "note", ["which label, x=y?", "conflation: which should be on?", "conflation=none or both?", "Conflations: none"]
)
def test_needed_may_say_anything(note):
    """split_conflations() too, which another repository's executor calls on what was parsed."""
    assert ASSERTION_HANDLERS["needed"].split_params([note])[0] == [note]
    assert split_conflations([note]) == ([note], None)


@pytest.mark.unit
@pytest.mark.parametrize("option", ["conflations=none", "Conflations = GeneProtein", "conflations=which?"])
def test_needed_refuses_the_option_itself(option):
    for params in ([option], ["a note", option]):
        with pytest.raises(ValueError, match="Needed does not take"):
            ASSERTION_HANDLERS["needed"].split_params(params)


@pytest.mark.unit
def test_a_mistaken_conflations_option_is_quoted_escaped_and_cut_short():
    with pytest.raises(ValueError) as excinfo:
        split_conflations(["A:1", "conflations=\x1b[2J" + "x" * 5000])
    assert "\x1b" not in str(excinfo.value) and "\\x1b" in str(excinfo.value)
    assert len(str(excinfo.value)) < 500


@pytest.mark.unit
def test_free_text_is_not_an_option(nodenorm):
    """A label or a search can be any text, such as a SMILES string or a "topic: subtopic" title."""
    for text in ("CC(=O)O", "a theory of conflation: x = y", "conflations", "conflation: x", "Conflation:foo"):
        assert split_conflations(["A:1", text]) == (["A:1", text], None)
        assert ASSERTION_HANDLERS["haslabel"].split_params(["A:1", text])[0] == ["A:1", text]
        assert ASSERTION_HANDLERS["searchbyname"].split_params([text, "A:1"])[0] == [text, "A:1"]
        assert ASSERTION_HANDLERS["shouldnothavesynonym"].split_params(["A:1", text])[0] == ["A:1", text]
    [result] = ASSERTION_HANDLERS["haslabel"].test_with_nodenorm([["A:1", "CC(=O)O"]], nodenorm, "test")
    assert "expected 'CC(=O)O'" in result.message


class TempGroupingHandler(NodeNormTest):
    """Registered last, after the NameRes handlers, only by test_docs_group_handlers_*."""

    NAME = "tempgrouping"
    DESCRIPTION = "Temporary handler used to check README grouping."
    PARAMETERS = ""
    WIKI_EXAMPLES = ["{{BabelTest|TempGrouping|A:1}}"]
    YAML_PARAMS = "    - A:1"


@pytest.mark.unit
def test_docs_group_handlers_by_service_not_registration_order():
    """A NodeNorm handler registered last must still render under NodeNorm."""
    ASSERTION_HANDLERS[TempGroupingHandler.NAME] = TempGroupingHandler()
    try:
        readme = generate_readme()
    finally:
        del ASSERTION_HANDLERS[TempGroupingHandler.NAME]
    assert "### TempGrouping" in readme
    assert readme.index("### TempGrouping") < readme.index("## NameRes Assertions")


@pytest.mark.unit
def test_missing_biolink_type_placeholder_cannot_pass_for_a_real_type():
    """Nodes do carry types normally, but the stand-in must not read as one of them."""
    assert NodeNormTest.first_type({"type": ["biolink:Gene"]}) == "biolink:Gene"
    for typeless in ({}, {"type": []}, {"type": None}):
        placeholder = NodeNormTest.first_type(typeless)
        assert placeholder == NodeNormTest.NO_TYPE
        # Unlike a current type (biolink:Gene) or a legacy one (chemical entity).
        assert not placeholder.startswith("biolink:")
        assert placeholder.isupper()


@pytest.mark.unit
def test_registration_rejects_names_that_could_never_be_matched():
    """Assertion lookup lowercases the issue's name, so an uppercase NAME is unreachable."""

    class UppercaseHandler(TempGroupingHandler):
        NAME = "Resolves"

    with pytest.raises(ValueError, match="lowercase"):
        _register([UppercaseHandler()])


@pytest.mark.unit
def test_registration_rejects_a_duplicate_name():
    """A dict comprehension would silently drop one of the two handlers."""
    with pytest.raises(ValueError, match="already registered"):
        _register([TempGroupingHandler(), TempGroupingHandler()])


@pytest.mark.unit
def test_registered_handlers_satisfy_those_rules():
    assert all(name == name.lower() for name in ASSERTION_HANDLERS)
    assert len(ASSERTION_HANDLERS) == 9


@pytest.mark.unit
@pytest.mark.parametrize(
    "handler_name,params",
    [
        ("searchbyname", ["water", "CHEBI:15377", "unexpected"]),  # exactly two
        ("haslabel", ["CHEBI:15365"]),  # exactly two
        ("resolveswith", ["A:1"]),  # at least two
        ("resolveswithtype", ["biolink:Gene"]),  # at least two
        ("shouldnothavesynonym", ["A:1"]),  # at least two
    ],
)
def test_wrong_arity_is_rejected_without_calling_nodenorm(nodenorm, handler_name, params):
    """A params_list that can never pass must not cost a NodeNorm lookup first."""
    handler = ASSERTION_HANDLERS[handler_name]
    if handler_name in ("searchbyname", "shouldnothavesynonym"):
        results = list(handler.test_with_nameres([params], nodenorm, None, 5, "test"))
    else:
        results = list(handler.test_with_nodenorm([params], nodenorm, "test"))

    assert [status for status, _ in _messages(results)] == [TestStatus.Failed], _messages(results)
    assert handler.display_name() in results[0].message
    assert nodenorm.post_calls == [], "rejected params_list should not have been looked up"


@pytest.mark.unit
def test_a_good_params_list_still_gets_warmed(nodenorm):
    """The arity guard must not stop legitimate params_lists from being pre-warmed."""
    list(ASSERTION_HANDLERS["resolveswith"].test_with_nodenorm([["A:1", "B:1"]], nodenorm, "test"))
    assert nodenorm.post_calls == [["A:1", "B:1"]] or nodenorm.post_calls == [["B:1", "A:1"]]
