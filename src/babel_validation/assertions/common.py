from collections.abc import Iterator

from babel_validation.assertions import AssertionHandler, ParamsList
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

    def why_rejected(self, params: ParamsList, label: str = "") -> str | None:
        return None  # its params are ignored, so none can be wrong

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
