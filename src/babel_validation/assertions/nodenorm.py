from collections.abc import Iterator

from babel_validation.assertions import NodeNormTest, ParamsList, in_words
from babel_validation.core.testrow import TestResult
from babel_validation.services.nodenorm import NodeNormService

# Ends every handler's DESCRIPTION, so that the README says it beside each assertion.
_CONFLATION = "Both conflations are on unless it [says otherwise](#choosing-conflations)."


class ResolvesHandler(NodeNormTest):
    """Test that every CURIE in every params_list resolves in NodeNorm."""

    NAME = "resolves"
    DESCRIPTION = f"Each CURIE in each params_list must resolve to a non-null result in NodeNorm. {_CONFLATION}"
    PARAMETERS = "One or more CURIEs per params_list."
    WIKI_EXAMPLES = [
        "{{BabelTest|Resolves|CHEBI:15365}}",
        "{{BabelTest|Resolves|MONDO:0005015|DOID:9351}}",
    ]
    YAML_PARAMS = "    - CHEBI:15365\n    - [MONDO:0005015, DOID:9351]"

    def describe(self, params: ParamsList) -> str:
        return f"{in_words(params)} {'resolves' if len(params) == 1 else 'each resolve'}"

    def test_params_list(self, params: ParamsList, nodenorm: NodeNormService, label: str = "") -> Iterator[TestResult]:
        for curie in params:
            result = nodenorm.normalize_curie(curie)
            if not result:
                yield self.failed(f"Could not resolve {curie} with NodeNormalization service {nodenorm}")
            else:
                yield self.passed(self.resolved_message(curie, result, nodenorm))


class DoesNotResolveHandler(NodeNormTest):
    """Test that every CURIE in every params_list does NOT resolve in NodeNorm."""

    NAME = "doesnotresolve"
    DESCRIPTION = (
        "Each CURIE in each params_list must fail to resolve (return null) in NodeNorm. "
        "Use this to confirm that an identifier is intentionally not normalizable. "
        "The identifier need not be a well-formed CURIE, but one without a colon fails. "
        f"{_CONFLATION}"
    )
    PARAMETERS = "One or more CURIEs per params_list."
    WIKI_EXAMPLES = ["{{BabelTest|DoesNotResolve|FAKENS:99999}}"]
    YAML_PARAMS = "    - FAKENS:99999"

    # A param that isn't even a well-formed CURIE trivially does not resolve, and
    # asserting that is the whole point of this assertion — so don't reject it.
    VALIDATE_CURIES = False

    def _rejection(self, index: int, params: ParamsList, label: str) -> TestResult | None:
        """Also reject a param with no colon. It is more likely a mistake (a prefix left out, a
        misspelled option) than an identifier, and it would pass whatever NodeNorm holds."""
        rejection = super()._rejection(index, params, label)
        if rejection:
            return rejection
        without_colon = [param for param in params if ":" not in param]
        if without_colon:
            return self.failed(
                f"{self.display_name()} requires identifiers with a prefix and a colon, "
                f"but params_list {index} in {label} has {without_colon}"
            )
        return None

    def describe(self, params: ParamsList) -> str:
        return f"{in_words(params)} {'does' if len(params) == 1 else 'do'} not resolve"

    def test_params_list(self, params: ParamsList, nodenorm: NodeNormService, label: str = "") -> Iterator[TestResult]:
        for curie in params:
            result = nodenorm.normalize_curie(curie)
            if not result:
                yield self.passed(f"Could not resolve {curie} with NodeNormalization service {nodenorm} as expected")
            else:
                yield self.failed(
                    f'Resolved {curie} to {result["id"]["identifier"]} ({self.first_type(result)}, "{result["id"].get("label", "")}") with NodeNormalization service {nodenorm}, but expected not to resolve'
                )


def _compare_resolutions(params: ParamsList, nodenorm: NodeNormService) -> tuple[dict | None, dict[str, dict | None]]:
    """Resolve all params; return (first_good_result, per_curie_results).

    Shared by ResolvesWith and DoesNotResolveWith, which ask the same question
    (do these CURIEs agree?) and differ only in which answer they expect.

    first_good_result is None if every CURIE failed to resolve; otherwise it is
    the result of the earliest param that resolved, and serves as the canonical
    result the others are compared against.
    per_curie_results maps each CURIE to its result (None if unresolvable).
    """
    # normalize_curies() guarantees one entry per requested CURIE, in the order
    # requested, so first_good is deterministically the first param that resolved.
    per_curie = nodenorm.normalize_curies(params)
    first_good = next((r for r in per_curie.values() if r is not None), None)
    return first_good, per_curie


class ResolvesWithHandler(NodeNormTest):
    """Test that all CURIEs in a params_list resolve to the same normalized result in NodeNorm."""

    NAME = "resolveswith"
    DESCRIPTION = (
        "All CURIEs within each params_list must resolve to the identical normalized result. "
        "Use this to assert that two identifiers are equivalent. "
        f"{_CONFLATION} So identifiers in separate cliques that a conflation joins pass: add "
        "`conflations=none` to ask whether they share a clique."
    )
    PARAMETERS = "Two or more CURIEs per params_list. All must resolve to the same result."
    WIKI_EXAMPLES = [
        "{{BabelTest|ResolvesWith|CHEBI:15365|PUBCHEM.COMPOUND:2244}}",
        "{{BabelTest|ResolvesWith|CHEBI:15365|PUBCHEM.COMPOUND:2244|conflations=none}}",
    ]
    YAML_PARAMS = (
        "    - [CHEBI:15365, PUBCHEM.COMPOUND:2244]\n"
        "    - [MONDO:0005015, DOID:9351]\n"
        "    - [CHEBI:15365, PUBCHEM.COMPOUND:2244, conflations=none]"
    )

    MIN_PARAMS = 2  # comparing one CURIE against nothing would pass vacuously

    def describe(self, params: ParamsList) -> str:
        return f"{params[0]} resolves with {in_words(params[1:])}"

    def test_params_list(self, params: ParamsList, nodenorm: NodeNormService, label: str = "") -> Iterator[TestResult]:
        first_good, results = _compare_resolutions(params, nodenorm)

        if first_good is None:
            yield self.failed(f"None of the CURIEs {params} could be resolved on {nodenorm}")
            return

        canonical_id = first_good["id"]["identifier"]

        for curie, result in results.items():
            if result is None:
                yield self.failed(f"CURIE {curie} could not be resolved on {nodenorm}")
            elif result["id"]["identifier"] == canonical_id:
                yield self.passed(f"Resolved {curie} to the expected canonical identifier {canonical_id}")
            else:
                yield self.failed(
                    f"Resolved {curie} to {result['id']['identifier']} "
                    f'({self.first_type(result)}, "{result["id"].get("label", "")}"), but expected '
                    f"{canonical_id} "
                    f'({self.first_type(first_good)}, "{first_good["id"].get("label", "")}") on {nodenorm}'
                )


class DoesNotResolveWithHandler(NodeNormTest):
    """Test that not all CURIEs in a params_list resolve to the same result in NodeNorm."""

    NAME = "doesnotresolvewith"
    DESCRIPTION = (
        "The CURIEs within each params_list must NOT all resolve to the same normalized "
        "result. Use this to assert that two identifiers are intentionally distinct entities. "
        f"{_CONFLATION} So identifiers in separate cliques that a conflation joins fail: add "
        "`conflations=none` to ask only that they are separate cliques."
    )
    PARAMETERS = "Two or more CURIEs per params_list. They must not all resolve to the same result."
    WIKI_EXAMPLES = [
        "{{BabelTest|DoesNotResolveWith|CHEBI:15365|CHEBI:16856}}",
        "{{BabelTest|DoesNotResolveWith|CHEBI:5931|PUBCHEM.COMPOUND:16131098|conflations=none}}",
    ]
    YAML_PARAMS = "    - [CHEBI:15365, CHEBI:16856]\n    - [CHEBI:5931, PUBCHEM.COMPOUND:16131098, conflations=none]"

    MIN_PARAMS = 2  # comparing one CURIE against nothing would fail vacuously

    def describe(self, params: ParamsList) -> str:
        if len(params) == 2:
            return f"{params[0]} does not resolve with {params[1]}"
        # It passes as soon as two of them differ.
        return f"{in_words(params)} do not all resolve together"

    def test_params_list(self, params: ParamsList, nodenorm: NodeNormService, label: str = "") -> Iterator[TestResult]:
        first_good, results = _compare_resolutions(params, nodenorm)

        # Every CURIE must resolve — an unresolved CURIE is a configuration error.
        unresolved = [curie for curie, result in results.items() if result is None]
        if unresolved:
            yield self.failed(
                f"CURIEs {unresolved} could not be resolved on {nodenorm}; "
                f"all CURIEs in a DoesNotResolveWith params_list must resolve"
            )
            return

        # All resolved — check that they don't all map to the same canonical identifier.
        canonical_ids = {result["id"]["identifier"] for result in results.values()}

        if len(canonical_ids) == 1:
            # Every CURIE maps to the same result — assertion fails.
            shared = first_good
            yield self.failed(
                f"All CURIEs {params} resolved to the same result "
                f"{shared['id']['identifier']} "
                f'({self.first_type(shared)}, "{shared["id"].get("label", "")}") on {nodenorm}, '
                f"but expected them to resolve differently"
            )
        else:
            summary = ", ".join(f"{curie} → {result['id']['identifier']}" for curie, result in results.items())
            yield self.passed(f"CURIEs resolve to different results as expected: {summary} on {nodenorm}")


class HasLabelHandler(NodeNormTest):
    """Test that a CURIE resolves to a specific primary label in NodeNorm."""

    NAME = "haslabel"
    DESCRIPTION = (
        "The CURIE must resolve in NodeNorm and its primary label (id.label) must "
        "match the expected label exactly (case-sensitive). "
        f"{_CONFLATION} So the label is the one for the whole conflated group: add "
        "`conflations=none` to test the label of the CURIE's own clique."
    )
    PARAMETERS = "Exactly two elements per params_list: a CURIE, then the expected label string."
    WIKI_EXAMPLES = [
        "{{BabelTest|HasLabel|CHEBI:15365|Acetylsalicylic acid}}",
        "{{BabelTest|HasLabel|CHEBI:31690|imatinib methanesulfonate|conflations=none}}",
    ]
    YAML_PARAMS = (
        "    - [CHEBI:15365, Acetylsalicylic acid]\n    - [CHEBI:31690, imatinib methanesulfonate, conflations=none]"
    )

    MIN_PARAMS = MAX_PARAMS = 2  # [curie, expected label]

    def curie_params(self, params: ParamsList) -> ParamsList:
        return params[:1]

    def describe(self, params: ParamsList) -> str:
        return f'{params[0]} has the label "{params[1]}"'

    def test_params_list(self, params: ParamsList, nodenorm: NodeNormService, label: str = "") -> Iterator[TestResult]:
        curie = params[0]
        expected_label = params[1].strip()

        result = nodenorm.normalize_curie(curie)
        if not result:
            yield self.failed(f"Could not resolve {curie} on {nodenorm}")
            return

        if "label" not in result["id"]:
            yield self.failed(f"CURIE {curie} has no label but expected '{expected_label}' on {nodenorm}")
            return

        actual_label = result["id"]["label"]
        if actual_label == expected_label:
            yield self.passed(f"CURIE {curie} has expected label '{actual_label}' on {nodenorm}")
        else:
            yield self.failed(
                f"CURIE {curie} has label '{actual_label}', but expected '{expected_label}' on {nodenorm}"
            )


class ResolvesWithTypeHandler(NodeNormTest):
    """Test that CURIEs resolve with a specific Biolink type in NodeNorm."""

    NAME = "resolveswithtype"
    DESCRIPTION = (
        "Each params_list must have at least two elements: the first is the expected Biolink type "
        "(e.g. 'biolink:Gene'), and the remainder are CURIEs that must resolve with that type. "
        f"{_CONFLATION} So a protein conflated with its gene has the types of both: add "
        "`conflations=none` to test the types of the CURIE's own clique."
    )
    PARAMETERS = (
        "Each params_list: first element is the expected Biolink type (e.g. `biolink:Gene`), "
        "remaining elements are CURIEs."
    )
    WIKI_EXAMPLES = [
        "{{BabelTest|ResolvesWithType|biolink:Gene|NCBIGene:1}}",
        "{{BabelTest|ResolvesWithType|biolink:Protein|UniProtKB:P04217|conflations=none}}",
    ]
    YAML_PARAMS = (
        "    - [biolink:Gene, NCBIGene:1, HGNC:5]\n    - [biolink:Protein, UniProtKB:P04217, conflations=none]"
    )

    MIN_PARAMS = 2  # a Biolink type, then at least one CURIE to check against it

    def curie_params(self, params: ParamsList) -> ParamsList:
        return params[1:]

    def non_text_params(self, params: ParamsList) -> ParamsList:
        return params  # the Biolink type is not free text either

    def _rejection(self, index: int, params: ParamsList, label: str) -> TestResult | None:
        """Also reject a type that is not first or has no prefix. A Biolink type looks like a CURIE,
        so the base class's checks accept it anywhere, and the test then fails whatever is true."""
        rejection = super()._rejection(index, params, label)
        if rejection:
            return rejection
        if not params[0].startswith("biolink:") or any(param.startswith("biolink:") for param in params[1:]):
            return self.failed(
                f"{self.display_name()} requires a Biolink type like 'biolink:Gene' and then only CURIEs "
                f"in {label}, but params_list {index} is {params}"
            )
        return None

    def describe(self, params: ParamsList) -> str:
        biolink_type, *curies = params
        return f"{in_words(curies)} {'has' if len(curies) == 1 else 'each have'} the type {biolink_type}"

    def test_params_list(self, params: ParamsList, nodenorm: NodeNormService, label: str = "") -> Iterator[TestResult]:
        expected_biolink_type = params[0]
        curies = params[1:]

        results = nodenorm.normalize_curies(curies)
        for curie in curies:
            node = results.get(curie)
            if not node:
                yield self.failed(f"Could not resolve {curie} with NodeNormalization service {nodenorm}")
                continue
            biolink_types = node.get("type") or []
            if expected_biolink_type in biolink_types:
                yield self.passed(
                    f"Biolink types {biolink_types} for CURIE {curie} includes expected Biolink type {expected_biolink_type}"
                )
            else:
                yield self.failed(
                    f"Biolink types {biolink_types} for CURIE {curie} does not include expected Biolink type {expected_biolink_type}"
                )
