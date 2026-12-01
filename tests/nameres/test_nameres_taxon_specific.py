#!/usr/bin/env python3
#
# In https://github.com/NCATSTranslator/NameResolution/pull/214, NameRes added a taxon_specific flag, which
# can be used to ensure that non-taxon-specific results are not filtered out when only_taxa is applied
# (e.g. searching for `diabetes` should always return MONDO:0005015, even if `only_taxa=NCBITaxon:9606` is set.
# see https://github.com/NCATSTranslator/NameResolution/issues/193 for more details). These tests check this
# behavior.
#
# They assert what only_taxa does to the results, not which concept ranks first: the top hit for `diabetes` was
# once UMLS:C0011847, until a Babel release merged that CURIE into another clique. Nor do they name a concept
# with no taxa, since which concepts have taxa changes between Babel releases too
# (https://github.com/NCATSTranslator/Babel/issues/1168).
import re

import pytest
import requests

from babel_validation.services.service_checks import get_status, truncated_repr

DIABETES_MELLITUS = "MONDO:0005015"
HUMAN = "NCBITaxon:9606"
MOUSE = "NCBITaxon:10090"

# Enough results to reach the concepts from other species that only_taxa should remove.
LOOKUP_LIMIT = 200
LOOKUP_TIMEOUT_SECONDS = 30

# The first NameRes release that consults taxon_specific. Compare version numbers, not release dates: v1.5.2, which
# does not have the flag, was released after v1.6.x. And check the NameRes version rather than the Babel release:
# this is NameRes behaviour, and CI has served Babel 2026jul22 through NameRes v1.5.2.
FIRST_TAXON_SPECIFIC_VERSION = (1, 6, 0)
# A release number with an optional 'v', ignoring anything after it ('v1.7.0', '1.8.0-rc1', '1.8.0.dev3'), as
# nodenorm_version() does: a pre-release of the version that added a feature normally has it. A fourth number
# ('1.2.3.4') is not a suffix: rejected. Bounded, since int() refuses a string of more than 4300 digits.
NAMERES_VERSION_RE = re.compile(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})(?!\d|\.\d)")


class OnlyTaxaDropsConceptsWithNoTaxa(AssertionError):
    """
    Raised only when only_taxa returned results, none of them a concept with no taxa: NameRes ignoring taxon_specific
    (https://github.com/NCATSTranslator/NameResolution/issues/193).

    The Elasticsearch-backed NameRes still does this, so the tests are a strict xfail there for this class (see
    expect_known_bugs()): a NameRes that is down, returns nothing, or fails any other check still fails the test.
    """


class DiabetesTaggedWithOtherTaxa(AssertionError):
    """
    Raised only when only_taxa drops MONDO:0005015 because Babel tagged it with taxa that leave out the species asked
    for (https://github.com/NCATSTranslator/Babel/issues/1168).

    On a target whose Babel release tags MONDO:0005015 without mouse, and only there, the mouse test is a strict xfail
    for this class rather than AssertionError (see expect_known_bugs()), so a NameRes
    that is down, an only_taxa that drops every concept with no taxa, or a MONDO:0005015 dropped for any other reason
    fails the test as it would anywhere else, instead of reading as the bug we expected.
    """


def parse_nameres_version(nameres_version):
    """Return a NameRes /status nameres_version as a tuple of three ints, or None if it has no release number."""
    match = NAMERES_VERSION_RE.match(nameres_version) if isinstance(nameres_version, str) else None
    return tuple(map(int, match.groups())) if match else None


def is_elasticsearch(target_info):
    return target_info.get("NameResBackend", "solr") == "elasticsearch"


# The known bugs these tests run into, as (the exception that only that bug raises, the xfail reason).
CONCEPTS_WITH_NO_TAXA_DROPPED = (
    OnlyTaxaDropsConceptsWithNoTaxa,
    "The Elasticsearch-backed NameRes drops every concept with no taxa when only_taxa is set: "
    "https://github.com/NCATSTranslator/NameResolution/issues/193",
)
DIABETES_TAGGED_HUMAN_ONLY = (
    DiabetesTaggedWithOtherTaxa,
    "Babel tags MONDO:0005015 as human-only: https://github.com/NCATSTranslator/Babel/issues/1168",
)


def expect_known_bugs(request, target_info, *bugs):
    """
    Mark the calling test a strict xfail for the given known bugs, plus CONCEPTS_WITH_NO_TAXA_DROPPED on the
    Elasticsearch-backed NameRes, raised by any of their exceptions and by nothing else.

    One mark for all of them, added while the test runs: pytest settles which xfail mark applies before the test
    starts, so a mark added later is ignored if the test already had one, and a test cannot have one per backend.
    """
    if is_elasticsearch(target_info):
        bugs += (CONCEPTS_WITH_NO_TAXA_DROPPED,)
    if bugs:
        request.applymarker(
            pytest.mark.xfail(
                strict=True,
                raises=tuple(exception for exception, _ in bugs),
                reason="; ".join(reason for _, reason in bugs),
            )
        )


def require_taxon_specific(target_info):
    """
    Skip the calling test on a Solr-backed NameRes too old to have the taxon_specific behaviour.

    A NameRes that reports no recognizable version fails rather than skips: skipping would make a broken /status
    look like an old deployment, and a run look green that had tested nothing. The Elasticsearch-backed NameRes
    reports no nameres_version at all, so it always runs, under expect_known_bugs().
    """
    if is_elasticsearch(target_info):
        return
    status_url, status_json = get_status(target_info, "NameResURL")
    nameres_version = status_json.get("nameres_version")
    version = parse_nameres_version(nameres_version)
    assert version is not None, (
        f"{status_url} reports no NameRes release number such as 'v1.7.0': {truncated_repr(nameres_version)}"
    )
    if version < FIRST_TAXON_SPECIFIC_VERSION:
        pytest.skip(
            f"NameRes reports nameres_version {truncated_repr(nameres_version)}; "
            f"only_taxa needs v{'.'.join(map(str, FIRST_TAXON_SPECIFIC_VERSION))} or later to keep concepts with no taxa"
        )


def lookup_diabetes(target_info, **params):
    """
    Look up `diabetes` with the given parameters, check that the response is a list of results each with a 'curie'
    and, if it has 'taxa', a list of them, and return the results.

    The taxa must be a list because the tests check membership in them: in a string, `HUMAN in 'NCBITaxon:96060'`
    would be a substring match.
    """
    response = requests.get(
        target_info["NameResURL"] + "lookup",
        params={"string": "diabetes", **params},
        timeout=LOOKUP_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    results = response.json()
    assert isinstance(results, list), f"NameRes /lookup did not return a list: {truncated_repr(results)}"
    malformed = [
        result
        for result in results
        if not isinstance(result, dict)
        or not isinstance(result.get("curie"), str)
        or not isinstance(result.get("taxa", []), list)
    ]
    assert not malformed, (
        f"NameRes /lookup results without a string 'curie' or with a 'taxa' that is not a list: "
        f"{truncated_repr(malformed)}"
    )
    return results


def lookup_diabetes_with_only_taxa(target_info, taxon):
    """
    Look up `diabetes` with only_taxa=taxon, check that every result says what its taxa are and that some have none,
    and return the results.
    """
    results = lookup_diabetes(target_info, only_taxa=taxon, limit=LOOKUP_LIMIT)
    assert results, f"only_taxa={taxon} returned no results"
    without_taxa_key = [result for result in results if "taxa" not in result]
    assert not without_taxa_key, f"NameRes /lookup results with no 'taxa' key: {truncated_repr(without_taxa_key)}"
    # This is what taxon_specific is for: before it, only_taxa returned nothing but genes and proteins.
    if all(result["taxa"] for result in results):
        raise OnlyTaxaDropsConceptsWithNoTaxa(
            f"only_taxa={taxon} removed every concept with no taxa: all {len(results)} results have taxa"
        )
    return results


@pytest.mark.unit
@pytest.mark.parametrize(
    "nameres_version,expected",
    [
        ("v1.6.0", (1, 6, 0)),
        ("1.6.0", (1, 6, 0)),
        ("v1.10.0", (1, 10, 0)),
        ("v1.5.2", (1, 5, 2)),
        ("v1.7.0-rc1", (1, 7, 0)),
        ("1.8.0.dev3", (1, 8, 0)),
        ("v1.7.0+abc123", (1, 7, 0)),
        ("1.2.3.4", None),
        ("1.6", None),
        ("latest", None),
        ("", None),
        # An explicit id, or pytest would put all 5000 digits in the test's node ID.
        pytest.param("1" * 5000 + ".0.0", None, id="overlong-number"),
        (None, None),
        (1.7, None),
    ],
)
def test_parse_nameres_version(nameres_version, expected):
    assert parse_nameres_version(nameres_version) == expected


@pytest.mark.unit
class TestRequireTaxonSpecific:
    """A Solr NameRes below v1.6.0 skips, one with no readable version fails, and the ES NameRes always runs."""

    SOLR = {"NameResURL": "https://example.org/"}
    ES = {"NameResURL": "https://example.org/", "NameResBackend": "elasticsearch"}

    def _status(self, monkeypatch, status_json):
        calls = []

        def fake_get_status(target_info, url_key="NodeNormURL"):
            calls.append(url_key)
            return "https://example.org/status", status_json

        # require_taxon_specific() looks get_status up in this module's globals when it runs.
        monkeypatch.setitem(globals(), "get_status", fake_get_status)
        return calls

    @pytest.mark.parametrize("nameres_version", ["v1.6.0", "v1.7.1", "v1.8.0-rc1"])
    def test_a_new_enough_nameres_runs(self, monkeypatch, nameres_version):
        calls = self._status(monkeypatch, {"nameres_version": nameres_version})
        require_taxon_specific(self.SOLR)
        assert calls == ["NameResURL"]

    def test_an_older_nameres_skips(self, monkeypatch):
        self._status(monkeypatch, {"nameres_version": "v1.5.2"})
        with pytest.raises(pytest.skip.Exception, match="v1.5.2"):
            require_taxon_specific(self.SOLR)

    @pytest.mark.parametrize("status_json", [{}, {"nameres_version": None}, {"nameres_version": "latest"}])
    def test_an_unreadable_version_fails(self, monkeypatch, status_json):
        self._status(monkeypatch, status_json)
        with pytest.raises(AssertionError, match="reports no NameRes release number"):
            require_taxon_specific(self.SOLR)

    def test_the_elasticsearch_nameres_runs_without_asking(self, monkeypatch):
        calls = self._status(monkeypatch, {})
        require_taxon_specific(self.ES)
        assert calls == []

    def test_a_long_version_is_truncated_in_the_skip_message(self, monkeypatch):
        # The pattern anchors only at the start, so this still parses as v1.5.2 and skips.
        self._status(monkeypatch, {"nameres_version": "v1.5.2" + "x" * 100_000})
        with pytest.raises(pytest.skip.Exception) as skipped:
            require_taxon_specific(self.SOLR)
        assert "truncated" in skipped.value.msg
        assert len(skipped.value.msg) < 1000


@pytest.mark.unit
class TestLookupDiabetes:
    """/lookup results must be dicts with a string 'curie' and, if they have 'taxa', a list of taxa."""

    TARGET = {"NameResURL": "https://example.org/"}

    def _respond_with(self, monkeypatch, results):
        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                return results

        monkeypatch.setattr(requests, "get", lambda *args, **kwargs: FakeResponse())

    def _lookup(self, monkeypatch, results):
        self._respond_with(monkeypatch, results)
        return lookup_diabetes(self.TARGET)

    def test_well_formed_results_are_returned(self, monkeypatch):
        results = [
            {"curie": DIABETES_MELLITUS, "taxa": []},
            {"curie": "NCBIGene:3630", "taxa": [HUMAN]},
            {"curie": "X:1"},
        ]
        assert self._lookup(monkeypatch, results) == results

    @pytest.mark.parametrize(
        "result",
        [
            DIABETES_MELLITUS,
            {"label": "diabetes mellitus"},
            {"curie": None},
            # A string, so 'NCBITaxon:9606' in it would be a substring match.
            {"curie": "NCBIGene:1", "taxa": "NCBITaxon:96060"},
        ],
    )
    def test_a_malformed_result_fails_with_the_response(self, monkeypatch, result):
        with pytest.raises(AssertionError, match="results without a string") as failure:
            self._lookup(monkeypatch, [{"curie": DIABETES_MELLITUS}, result])
        assert repr(result) in str(failure.value)

    def test_a_result_without_taxa_fails_under_only_taxa(self, monkeypatch):
        self._respond_with(monkeypatch, [{"curie": DIABETES_MELLITUS}])
        with pytest.raises(AssertionError, match="no 'taxa' key"):
            lookup_diabetes_with_only_taxa(self.TARGET, HUMAN)


@pytest.mark.unit
class TestBabel1168IsExpectedOnlyWhereItApplies:
    """
    The mouse test expects Babel#1168 only on a target whose Babel release tags MONDO:0005015 with taxa that leave out
    mouse; elsewhere it passes if only_taxa keeps MONDO:0005015 and fails with a plain AssertionError if it drops it.
    """

    TARGET = {"NameResURL": "https://example.org/"}

    def _run(self, monkeypatch, diabetes_taxa, kept_by_only_taxa):
        """Run the mouse test against a fake Solr NameRes v1.7.0, and return what it raised and its xfail's raises=."""
        monkeypatch.setitem(
            globals(),
            "get_status",
            lambda target_info, url_key="NodeNormURL": ("https://example.org/status", {"nameres_version": "v1.7.0"}),
        )
        diabetes = {"curie": DIABETES_MELLITUS, "taxa": diabetes_taxa}
        no_taxa = {"curie": "MONDO:0000001", "taxa": []}
        mouse_gene = {"curie": "NCBIGene:1", "taxa": [MOUSE]}

        class FakeResponse:
            def __init__(self, results):
                self.results = results

            def raise_for_status(self):
                pass

            def json(self):
                return self.results

        def fake_get(url, params, timeout):
            if "only_taxa" in params:
                return FakeResponse([no_taxa, mouse_gene] + ([diabetes] if kept_by_only_taxa else []))
            return FakeResponse([diabetes, no_taxa, mouse_gene])

        monkeypatch.setattr(requests, "get", fake_get)

        marks = []

        class FakeRequest:
            def applymarker(self, mark):
                marks.append(mark)

        raised = None
        try:
            test_taxon_specific_diabetes_with_only_taxa_for_another_species(FakeRequest(), self.TARGET)
        except AssertionError as error:
            raised = error
        assert len(marks) <= 1
        return raised, (marks[0].kwargs["raises"] if marks else ())

    def test_an_untagged_concept_kept_passes_with_no_xfail(self, monkeypatch):
        assert self._run(monkeypatch, [], kept_by_only_taxa=True) == (None, ())

    def test_a_human_only_concept_dropped_is_the_expected_bug(self, monkeypatch):
        raised, raises = self._run(monkeypatch, [HUMAN], kept_by_only_taxa=False)
        assert isinstance(raised, DiabetesTaggedWithOtherTaxa)
        assert raises == (DiabetesTaggedWithOtherTaxa,)

    @pytest.mark.parametrize("diabetes_taxa", [[], [HUMAN, MOUSE]])
    def test_a_concept_dropped_without_the_signature_fails_outright(self, monkeypatch, diabetes_taxa):
        raised, raises = self._run(monkeypatch, diabetes_taxa, kept_by_only_taxa=False)
        assert type(raised) is AssertionError
        assert "although its taxa are" in str(raised)
        assert raises == ()


def test_taxon_specific_diabetes_without_only_taxa(target_info):
    curies = [result["curie"] for result in lookup_diabetes(target_info)]
    assert DIABETES_MELLITUS in curies


def test_taxon_specific_diabetes_with_only_taxa(request, target_info):
    expect_known_bugs(request, target_info)
    require_taxon_specific(target_info)

    results = lookup_diabetes_with_only_taxa(target_info, HUMAN)

    assert DIABETES_MELLITUS in [result["curie"] for result in results]
    # ...and only_taxa must still filter. Truncated: up to LOOKUP_LIMIT CURIEs would otherwise reach the report,
    # which pytest does not shorten on CI.
    other_species = [result["curie"] for result in results if result["taxa"] and HUMAN not in result["taxa"]]
    assert not other_species, f"only_taxa={HUMAN} returned concepts from other species: {truncated_repr(other_species)}"


def diabetes_mellitus_taxa(target_info):
    """
    Return the taxa NameRes reports for MONDO:0005015 when `diabetes` is looked up without only_taxa, failing the
    calling test if it is not among the results.
    """
    # The same limit as the only_taxa lookup, so that a MONDO:0005015 ranked below NameRes's default page of 10 is
    # still found here.
    unfiltered = [
        result for result in lookup_diabetes(target_info, limit=LOOKUP_LIMIT) if result["curie"] == DIABETES_MELLITUS
    ]
    assert unfiltered, f"{DIABETES_MELLITUS} is missing even without only_taxa"
    return unfiltered[0].get("taxa", [])


def test_taxon_specific_diabetes_with_only_taxa_for_another_species(request, target_info):
    require_taxon_specific(target_info)

    # Expect Babel#1168 only where its signature is present: this target's Babel release tags MONDO:0005015 with taxa,
    # and mouse is not among them. Which concepts have taxa changes between releases, so on a target whose release
    # never tagged it the test passes, and a strict xfail would turn that into an XPASS failure that reads as
    # Babel#1168 being fixed.
    taxa = diabetes_mellitus_taxa(target_info)
    tagged_without_mouse = bool(taxa) and MOUSE not in taxa
    expect_known_bugs(request, target_info, *([DIABETES_TAGGED_HUMAN_ONLY] if tagged_without_mouse else []))

    results = lookup_diabetes_with_only_taxa(target_info, MOUSE)
    if DIABETES_MELLITUS in [result["curie"] for result in results]:
        return

    assert tagged_without_mouse, (
        f"only_taxa={MOUSE} dropped {DIABETES_MELLITUS}, although its taxa are {truncated_repr(taxa)}"
    )
    raise DiabetesTaggedWithOtherTaxa(
        f"only_taxa={MOUSE} dropped {DIABETES_MELLITUS}, which is tagged with taxa {truncated_repr(taxa)}"
    )
