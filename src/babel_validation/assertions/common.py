from collections.abc import Iterator

from babel_validation.assertions import CONFLATIONS_KEY, AssertionHandler, ParamsList
from babel_validation.core.testrow import TestResult
from babel_validation.services.nameres import NameResService
from babel_validation.services.nodenorm import NodeNormService


class NeededHandler(AssertionHandler):
    """Placeholder assertion indicating that a test still needs to be written for this issue."""

    NAME = "needed"
    DESCRIPTION = "Marks an issue as needing a test — always fails as a reminder to add real assertions."
    PARAMETERS = ""
    WIKI_EXAMPLES = ["{{BabelTest|Needed}}"]
    YAML_PARAMS = "    - placeholder"

    def curie_params(self, params: ParamsList) -> ParamsList:
        return []  # nor do they have to be CURIEs

    def split_params(self, params: ParamsList) -> tuple[ParamsList, frozenset[str]]:
        # They may be a note about conflation, so only the option itself is refused, not what
        # resembles it: "conflation=none or both?" must not stop the issue's other tests.
        for param in params:
            key, separator, _ = param.partition("=")
            if separator and key.strip().lower() == CONFLATIONS_KEY:
                raise ValueError(f"{self.display_name()} does not take {CONFLATIONS_KEY}=: only NodeNorm assertions do")
        return params, self.CONFLATIONS

    def why_rejected(self, params: ParamsList, label: str = "") -> str | None:
        return None  # its params are ignored, so none can be wrong

    def describe(self, params: ParamsList) -> str:
        return "a test still has to be written for this issue"

    # Applies to both services, and ignores its params entirely: the assertion
    # records that a test is missing, so there is nothing to evaluate.
    def test_with_nodenorm(
        self, params_lists: list[ParamsList], nodenorm: NodeNormService, label: str = ""
    ) -> Iterator[TestResult]:
        yield self.failed("Test needed for issue")

    def test_with_nameres(
        self,
        params_lists: list[ParamsList],
        nodenorm: NodeNormService,
        nameres: NameResService,
        pass_if_found_in_top: int = 5,
        label: str = "",
    ) -> Iterator[TestResult]:
        yield self.failed("Test needed for issue")
