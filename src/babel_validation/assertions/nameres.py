import json
import logging
from collections.abc import Iterator

from babel_validation.assertions import NameResTest, ParamsList
from babel_validation.core.testrow import TestResult
from babel_validation.services.nameres import NameResService
from babel_validation.services.nodenorm import NodeNormService


class SearchByNameHandler(NameResTest):
    """Test that a name search returns an expected CURIE in the top-N results in NameRes."""

    NAME = "searchbyname"
    DESCRIPTION = (
        "Each params_list must have exactly two elements: a search query string and an expected CURIE. "
        "The test passes if the CURIE's normalized identifier appears within the top N results "
        "(default N=5) when NameRes looks up the search query."
    )
    PARAMETERS = (
        "Each params_list: the **search query string** and the **expected CURIE**. "
        "The CURIE is normalized via NodeNorm before matching."
    )
    WIKI_EXAMPLES = ["{{BabelTest|SearchByName|water|CHEBI:15377}}"]
    YAML_PARAMS = "    - [water, CHEBI:15377]\n    - [diabetes, MONDO:0005015]"

    MIN_PARAMS = MAX_PARAMS = 2  # [search query, expected CURIE]

    def curie_params(self, params: ParamsList) -> ParamsList:
        # params[0] is a free-text search query; only the expected CURIE is a CURIE.
        return params[1:2]

    def test_params_list(
        self,
        params: ParamsList,
        nodenorm: NodeNormService,
        nameres: NameResService,
        pass_if_found_in_top: int = 5,
        label: str = "",
    ) -> Iterator[TestResult]:
        [search_query, expected_curie_from_test] = params
        expected_curie_result = nodenorm.normalize_curie(expected_curie_from_test)
        if not expected_curie_result:
            yield self.failed(f"Unable to normalize CURIE {expected_curie_from_test} in {label}")
            return

        expected_curie = expected_curie_result["id"]["identifier"]
        expected_curie_label = expected_curie_result["id"].get("label", "")
        expected_curie_string = (
            f"Expected CURIE {expected_curie_from_test}, normalized to {expected_curie} '{expected_curie_label}'"
        )

        results = nameres.lookup(search_query, autocomplete="false", limit=pass_if_found_in_top)
        if not results:
            yield self.failed(f"No results found for '{search_query}' on NameRes {nameres} ({expected_curie_string})")
            return

        curies = [result["curie"] for result in results]
        if expected_curie not in curies:
            logging.getLogger(__name__).debug(
                "%s not found in top %d results for '%s' in NameRes %s: %s",
                expected_curie_string,
                pass_if_found_in_top,
                search_query,
                nameres,
                json.dumps(results, indent=2, sort_keys=True),
            )
            yield self.failed(
                f"{expected_curie_string} not found in top {pass_if_found_in_top} results for '{search_query}' in NameRes {nameres}"
            )
            return

        yield self.passed(
            f"{expected_curie_string} found at index {curies.index(expected_curie) + 1} on NameRes {nameres}"
        )


class ShouldNotHaveSynonymHandler(NameResTest):
    """Test that NameRes does not list a given synonym for a CURIE's clique."""

    NAME = "shouldnothavesynonym"
    DESCRIPTION = (
        "Each params_list must have a CURIE followed by one or more synonyms. The CURIE is "
        "normalized via NodeNorm with GeneProtein and DrugChemical conflation on, as NameRes "
        "indexes its cliques, and each synonym passes if it is not among the names NameRes "
        "lists for that clique on `/synonyms`. The comparison is exact, including case."
    )
    PARAMETERS = (
        "Each params_list: a **CURIE**, then one or more **synonyms** it should not have. The "
        "CURIE need not be the preferred identifier; it is normalized via NodeNorm first, and the "
        "test fails if NameRes has no record for the result rather than passing on nothing. "
        "A synonym containing `|` must use the YAML syntax, since the wiki syntax splits on it. "
        "A synonym containing a character Python does not count as printable, such as a "
        "non-breaking space or a control character, is refused in either syntax, so such a "
        "name cannot be asserted against."
    )
    WIKI_EXAMPLES = ["{{BabelTest|ShouldNotHaveSynonym|NCBIGene:828367|''cytochrome P450}}"]
    YAML_PARAMS = "    - [NCBIGene:828367, \"''cytochrome P450\"]"

    MIN_PARAMS = 2  # [CURIE, synonym, ...]

    # NameRes loads Babel's conflated synonym files, which merge each GeneProtein and
    # DrugChemical group into one record keyed on the group's first identifier, and that is
    # the identifier NodeNorm returns with both conflations on. NodeNorm's own default leaves
    # DrugChemical off, so e.g. CHEBI:31690 (imatinib mesylate) normalized to itself, which
    # /synonyms answers {} for, while its names are under CHEBI:45783 (checked on dev in
    # 2026-11).
    NODENORM_PARAMS = {"conflate": True, "drug_chemical_conflate": True}

    def curie_params(self, params: ParamsList) -> ParamsList:
        # Only the first param is a CURIE; the rest are synonyms, which are free text.
        return params[:1]

    def test_params_list(
        self,
        params: ParamsList,
        nodenorm: NodeNormService,
        nameres: NameResService,
        pass_if_found_in_top: int = 5,
        label: str = "",
    ) -> Iterator[TestResult]:
        [curie, *synonyms] = params
        normalized = nodenorm.normalize_curie(curie, **self.NODENORM_PARAMS)
        if not normalized:
            yield self.failed(f"Unable to normalize CURIE {curie!r} in {label}")
            return
        preferred = normalized["id"]["identifier"]
        clique = f"{curie!r}" if preferred == curie else f"{curie!r} (normalized to {preferred!r})"

        # An empty list of names would make every synonym "absent", so both ways of getting no
        # names fail rather than pass. They are worded apart because they mean different things:
        # a CURIE left out of the response is a NameRes fault, while {} is NameRes's answer for
        # a CURIE it has no clique under, which is a finding about Babel (or the normalization).
        response = nameres.synonyms([preferred])
        if preferred not in response:
            yield self.failed(f"NameRes {nameres} left {clique} out of its /synonyms response in {label}")
            return
        record = response[preferred]
        if not record:
            yield self.failed(f"NameRes {nameres} has no /synonyms record for {clique} in {label}")
            return

        # synonyms() has checked that names, if present, is a list of strings.
        names = set(record.get("names") or [])
        for synonym in synonyms:
            if synonym in names:
                yield self.failed(f"NameRes {nameres} lists synonym {synonym!r} for {clique} in {label}")
            else:
                yield self.passed(
                    f"NameRes {nameres} does not list synonym {synonym!r} among the {len(names):,} names for {clique}"
                )
