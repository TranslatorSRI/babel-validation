"""
babel_validation.assertions
===========================

This package defines the assertion types that can be embedded in GitHub issue bodies
and evaluated against the NodeNorm and NameRes services.

Supported assertion types are registered in ASSERTION_HANDLERS. To see everything
that is currently supported, scan that dict or read assertions/README.md.

**Adding a new assertion type: see the "Adding a New Assertion Type" section of
assertions/README.md.**  That section is generated from gen_docs.ADDING_NEW, and is
the one place those instructions live — a second copy here would drift out of step
with it, which is exactly what happened to the copy this note replaced.

The layout, for orientation while reading the code:

- AssertionHandler — the base class, and the strip/validate/warm machinery every
  assertion shares (prepare_params_lists).
- NodeNormTest / NameResTest — specialize it per service; subclasses override
  test_params_list() and are handed one params_list at a time.
- nodenorm.py, nameres.py, common.py — the concrete handlers.
- gen_docs.py — renders README.md from the handler classes.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from babel_validation.core.testrow import TestResult, TestStatus
from babel_validation.services.nameres import NameResService
from babel_validation.services.nodenorm import CONFLATION_FLAGS, ConflatedNodeNorm, NodeNormService

# The parameters of a single assertion invocation, e.g. ["CHEBI:15365", "Acetylsalicylic acid"]
# for {{BabelTest|HasLabel|CHEBI:15365|Acetylsalicylic acid}}. What each element means depends
# on the assertion, and position is significant: ResolvesWithType takes its
# Biolink type first, HasLabel is [curie, label]. See the handler's PARAMETERS.
ParamsList = list[str]

# Small counts read better as words in a message ("exactly two parameters").
_COUNT_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}


def _count(n: int) -> str:
    """ "two" for small n, "17" for larger, plus the correctly pluralized noun."""
    return f"{_COUNT_WORDS.get(n, n)} parameter" + ("" if n == 1 else "s")


def in_words(items: list[str], conjunction: str = "and") -> str:
    """ "A", "A and B" or "A, B and C"."""
    *rest, last = items
    return f"{', '.join(rest)} {conjunction} {last}" if rest else last


CONFLATIONS_KEY = "conflations"
# How to write the option, for the end of an error message.
_CONFLATIONS_USAGE = (
    f"write {CONFLATIONS_KEY}=none, or name one or more of {', '.join(CONFLATION_FLAGS)} joined with '+', "
    f"as in {CONFLATIONS_KEY}={'+'.join(CONFLATION_FLAGS)}"
)


def _shown(param: str) -> str:
    """*param* for an error message: escaped, and cut short because it may be enormous."""
    return repr(param[:100] + "..." if len(param) > 100 else param)


def _named_like_the_option(param: str, separator: str) -> bool:
    """Whether *param* is one word that mentions conflation, then *separator*: "conflation=none"."""
    key, found, _ = param.partition(separator)
    return bool(found) and ":" not in key and "conflat" in key.lower() and len(key.split()) == 1


def split_conflations(params: ParamsList) -> tuple[ParamsList, frozenset[str] | None]:
    """Separate a ``conflations=`` option from the other params of a params_list.

    Returns the other params, unchanged and in order, and the conflations to turn on: an empty
    set for ``conflations=none``, or None if there is no such option and the assertion's default
    applies. assertions/README.md, "Choosing Conflations", describes the syntax.

    Raises ValueError for an option that is not valid. One with its name misspelled is left among
    the other params, because only the assertion knows which of them are free text that may say
    anything: AssertionHandler.split_params() refuses it when an Assertion with a known name is made.
    """
    others, chosen = [], None
    for param in params:
        key, separator, value = param.partition("=")
        if not separator or key.strip().lower() != CONFLATIONS_KEY:
            others.append(param)
            continue
        if chosen is not None:
            raise ValueError(f"{CONFLATIONS_KEY}= is given twice, the second time as {_shown(param)}")
        by_lowercase = {name.lower(): name for name in CONFLATION_FLAGS}
        names = [name.strip().lower() for name in value.split("+")]
        if names == ["none"]:
            chosen = frozenset()
        elif all(name in by_lowercase for name in names):
            chosen = frozenset(by_lowercase[name] for name in names)
        else:
            raise ValueError(f"Unknown conflations in {_shown(param)}: {_CONFLATIONS_USAGE}")
    if chosen is not None:
        if not others:
            raise ValueError(f"{CONFLATIONS_KEY}= applies to the params list it is in, and this one has nothing else")
        # YAML reads [A:1, conflations=GeneProtein,DrugChemical] as three params.
        for param in others:
            if param.strip().lower() in {name.lower() for name in CONFLATION_FLAGS}:
                raise ValueError(f"{_shown(param)} is on its own, apart from {CONFLATIONS_KEY}=: {_CONFLATIONS_USAGE}")
    return others, chosen


@dataclass(frozen=True)
class PreparedParamsList:
    """One params_list after stripping and validation, ready to be evaluated.

    *params* leaves out any ``conflations=`` option, and *conflations* is the set it chose, or the
    assertion's default.
    *failure* is None when the params_list is usable. When it is set, the
    params_list was rejected before reaching the service and *failure* is the
    TestResult to report in its place.
    """

    params: ParamsList
    conflations: frozenset[str]
    failure: TestResult | None = None


class AssertionHandler:
    """Base class for all BabelTest assertion handlers.

    A handler is a stateless singleton: one instance per assertion type lives in
    ASSERTION_HANDLERS and is shared by every issue being evaluated. Do not store
    per-evaluation state on ``self``.

    Every handler declares the five documentation attributes below; gen_docs.py
    renders README.md from them, so they are part of the handler's contract
    rather than optional commentary.
    """

    NAME: str  # lowercase assertion name as used in issue bodies
    DESCRIPTION: str  # one-line human-readable description
    PARAMETERS: str  # markdown describing what each param means
    WIKI_EXAMPLES: list[str]  # complete {{BabelTest|...}} lines, shown verbatim
    YAML_PARAMS: str  # indented YAML list entries for the babel_tests example

    # How many params a params_list must have. MAX_PARAMS None means no upper bound.
    # Checked during preparation: an assertion invoked with the wrong number of
    # params can never pass, so it is rejected before its CURIEs are looked up.
    MIN_PARAMS = 1
    MAX_PARAMS: int | None = None

    # Whether CURIE params should be rejected up front if they are not well-formed.
    # Assertions about deliberately-invalid identifiers turn this off.
    VALIDATE_CURIES = True

    _CURIE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]*:[^\s]+$")

    # Params can come from an unreviewed GitHub issue body, so they are checked before reaching
    # a service. 1000 characters is far past any real CURIE (under 100) or Biolink type (under
    # 60) while still leaving room for a long chemical label — IUPAC names run well past 255 —
    # and keeps a NameRes query string well inside what proxies accept.
    MAX_PARAM_LENGTH = 1000

    # The conflations this assertion's CURIEs are normalized with. The NodeNorm service that
    # test_params_list() is given already applies them, so a handler never names them itself.
    # Both are on because that is what Translator users generally mean by two concepts being
    # combined, and what NodeNorm is meant to do by default.
    CONFLATIONS: frozenset[str] = frozenset({"GeneProtein", "DrugChemical"})

    # Whether a params_list may choose other conflations with a conflations= option.
    TAKES_CONFLATIONS = False

    def passed(self, message: str) -> TestResult:
        """Build a passing TestResult. Handlers use this rather than TestResult directly."""
        return TestResult(status=TestStatus.Passed, message=message)

    def failed(self, message: str) -> TestResult:
        """Build a failing TestResult. Handlers use this rather than TestResult directly."""
        return TestResult(status=TestStatus.Failed, message=message)

    @classmethod
    def display_name(cls) -> str:
        """The assertion name as written in issues (ResolvesHandler -> "Resolves").

        Derived from the class name rather than NAME, which is lowercased for
        case-insensitive matching and so reads poorly in a message or a heading.
        """
        return cls.__name__.removesuffix("Handler")

    @classmethod
    def _describe_arity(cls) -> str:
        """How many params this assertion takes, phrased for a failure message."""
        low, high = cls.MIN_PARAMS, cls.MAX_PARAMS
        if high is None:
            return f"at least {_count(low)}"
        if low == high:
            return f"exactly {_count(low)}"
        return f"between {_COUNT_WORDS.get(low, low)} and {_count(high)}"

    def curie_params(self, params: ParamsList) -> ParamsList:
        """Return the subset of params that are CURIEs (for prewarming and validation).
        Default: all params are CURIEs. Subclasses override when some params are non-CURIEs."""
        return params

    def non_text_params(self, params: ParamsList) -> ParamsList:
        """Return the subset of params that are not free text, so cannot be just anything.
        Default: the CURIEs. Subclasses override when some other param is not free text either."""
        return self.curie_params(params)

    def split_params(self, params: ParamsList) -> tuple[ParamsList, frozenset[str]]:
        """Separate a params_list into its params and the conflations to run it with.

        Raises ValueError for a mistaken ``conflations=`` option, or one on an assertion that does
        not take it. Left as a param, a mistaken one would fail as a malformed CURIE, and in an open
        issue that failure is the expected result, so nobody would see the mistake. Assertion() calls
        this for every params_list it is created with, so it stops an issue from being parsed, as a
        malformed YAML block does.

        A ``conflation=none`` counts as a mistaken option anywhere. Free text such as a label is
        otherwise left alone, but where it does not belong, or past the last param, so does
        ``conflations:none``, which would pass for a CURIE, and any ``name=value``.
        """
        others, chosen = split_conflations(params)
        surplus = [] if self.MAX_PARAMS is None else others[self.MAX_PARAMS :]
        not_text = [*self.non_text_params(others), *surplus]
        # With a param too many, the option may be the one standing where the free text belongs.
        with_colon = others if surplus else not_text
        for param in others:
            if _named_like_the_option(param, "=") or (param in with_colon and _named_like_the_option(param, ":")):
                raise ValueError(f"Unknown option {_shown(param)}: {_CONFLATIONS_USAGE}")
        for param in not_text:
            if "=" in param and ":" not in param:
                raise ValueError(f"{_shown(param)} is neither a CURIE nor an option: {_CONFLATIONS_USAGE}")
        if chosen is None:
            return others, self.CONFLATIONS
        if not self.TAKES_CONFLATIONS:
            raise ValueError(f"{self.display_name()} does not take {CONFLATIONS_KEY}=: only NodeNorm assertions do")
        return others, chosen

    def prepare_params_lists(
        self, params_lists: list[ParamsList], nodenorm: NodeNormService, label: str = ""
    ) -> list[PreparedParamsList]:
        """Strip params, reject unusable params_lists, and warm the NodeNorm cache.

        :param params_lists: the params_lists to prepare, as parsed from the issue.
        :param nodenorm: service whose cache is warmed with every CURIE about to be
            looked up, so the per-params_list evaluation costs no further HTTP calls.
        :param label: human-readable identifier for the source being evaluated (an
            issue number, a test name); appears in failure messages so a reader can
            tell which assertion produced them.
        :returns: one PreparedParamsList per input params_list, in order, each either
            carrying stripped params or a failure explaining why it was rejected.

        Rejected params_lists are excluded from cache warming, so (unless
        VALIDATE_CURIES is off) malformed CURIEs are never sent to NodeNorm.

        Raises ValueError for a mistaken conflations= option: see split_params().
        """
        prepared = []
        for index, params in enumerate(params_lists):
            others, conflations = self.split_params(params)
            stripped = [param.strip() for param in others]
            prepared.append(PreparedParamsList(stripped, conflations, self._rejection(index, stripped, label)))

        # Warm the cache with a single request for each set of conflations in use, deduplicated.
        # Nothing is asked for a set with no CURIEs, which normalize_curies() would refuse.
        curies_to_warm: dict[frozenset[str], set[str]] = {}
        for p in prepared:
            if p.failure is None:
                curies_to_warm.setdefault(p.conflations, set()).update(self.curie_params(p.params))
        for conflations, curies in curies_to_warm.items():
            if curies:
                ConflatedNodeNorm(nodenorm, conflations).normalize_curies(list(curies))

        return prepared

    def describe(self, params: ParamsList) -> str:
        """What *params* asserts, in words for someone who does not know this assertion's syntax:
        "CHEBI:15365 resolves with PUBCHEM.COMPOUND:2244". The dashboard shows it beside an issue.

        Only call it with params that _rejection() accepts, as describe_params_list() does, and
        which leave out a ``conflations=`` option. The words are as untrusted as the params in them.
        The default names the assertion and lists its params; override it to say something better.
        """
        return f"{self.display_name()}: {', '.join(params)}"

    def describe_params_list(self, params: ParamsList) -> tuple[str, ParamsList]:
        """A params_list as it was written in an issue, in words, and the CURIEs it is about.

        One that can never be evaluated is shown as written, with no CURIEs, because describe()
        and curie_params() rely on params being in the right places. Raises ValueError for a
        mistaken ``conflations=`` option, as making an Assertion of it does.
        """
        others, conflations = self.split_params(params)
        others = [param.strip() for param in others]
        if self.why_rejected(params) is not None:
            return f"{self.display_name()}: {', '.join(others)} (cannot be tested as written)", []
        words = self.describe(others)
        if conflations != self.CONFLATIONS:
            words += f", with {in_words(sorted(conflations)) + ' conflation only' if conflations else 'no conflation'}"
        return words, self.curie_params(others)

    def _rejection(self, index: int, params: ParamsList, label: str) -> TestResult | None:
        """Why *params* cannot be evaluated, or None if it can be.

        Ordered cheapest-first, and arity before CURIE validation, because
        curie_params() slices by position and only means anything once the
        params_list is known to be the right length.
        """
        if not params:
            return self.failed(f"No parameters in params_list {index} in {label}")
        # Before the arity and CURIE checks, because both interpolate params into their message.
        # This is also the only check that sees *every* param: _CURIE_RE skips the non-CURIE
        # params that curie_params() excludes — notably SearchByName's free-text query, the one
        # value that reaches a URL query string — and handlers with VALIDATE_CURIES = False skip
        # it entirely.
        for param in params:
            if not param:
                problem = "is empty"
            elif len(param) > self.MAX_PARAM_LENGTH:
                problem = f"is {len(param):,} characters, over the limit of {self.MAX_PARAM_LENGTH:,}"
            elif not param.isprintable():
                # isprintable() rejects ANSI escapes, C0/C1 controls, bidi overrides and
                # zero-width characters, all of which would otherwise be echoed to an operator's
                # terminal, into pytest IDs and into the logs.
                problem = "contains non-printable characters"
            else:
                continue
            # Cut short: the point of the length check is that this param may be enormous, and this
            # message is kept in pytest's report.
            return self.failed(f"Parameter {_shown(param)} in params_list {index} in {label} {problem}")
        if len(params) < self.MIN_PARAMS or (self.MAX_PARAMS is not None and len(params) > self.MAX_PARAMS):
            return self.failed(
                f"{self.display_name()} requires {self._describe_arity()} "
                f"per params_list in {label}, but params_list {index} has "
                f"{len(params)}: {params}"
            )
        if not self.VALIDATE_CURIES:
            return None
        invalid = [c for c in self.curie_params(params) if not self._CURIE_RE.match(c)]
        if invalid:
            return self.failed(
                f"Malformed CURIE(s) {invalid} in params_list {index} in {label}: "
                f"expected format PREFIX:LOCAL_ID (e.g. CHEBI:15365)"
            )
        return None

    def why_rejected(self, params: ParamsList, label: str = "") -> str | None:
        """Why *params* can never be evaluated (too few, malformed, empty), or None if they can.

        A run reports such a params_list as an ordinary failure. This is for a caller that must
        tell a mistyped test from one that shows a problem, such as a tool about to file an
        issue because its test fails. It asks no service. Raises ValueError for a mistaken
        conflations= option, as parsing the test does.
        """
        others, _ = self.split_params(params)
        failure = self._rejection(0, [param.strip() for param in others], label)
        return failure.message if failure else None

    def test_with_nodenorm(
        self, params_lists: list[ParamsList], nodenorm: NodeNormService, label: str = ""
    ) -> Iterator[TestResult]:
        """Evaluate this assertion against NodeNorm, yielding one TestResult per check.

        The base implementation yields nothing, which is how an assertion declares
        it has no NodeNorm meaning: a caller runs every handler against both
        services and an empty iterator simply contributes no results.

        :param params_lists: every params_list this assertion was invoked with; each
            is evaluated independently, so one bad params_list does not sink the rest.
        :param nodenorm: the NodeNorm service to evaluate against. Typically a
            CachedNodeNorm for a specific deployment (dev, prod, ...), which is what
            makes the same assertion runnable against several environments.
        :param label: human-readable identifier for the source being evaluated; see
            prepare_params_lists().
        """
        return iter([])

    def test_with_nameres(
        self,
        params_lists: list[ParamsList],
        nodenorm: NodeNormService,
        nameres: NameResService,
        pass_if_found_in_top: int = 5,
        label: str = "",
    ) -> Iterator[TestResult]:
        """Evaluate this assertion against NameRes, yielding one TestResult per check.

        As with test_with_nodenorm(), yielding nothing means "not applicable".

        NameRes assertions get *both* services: NameRes answers the lookup, and
        NodeNorm normalizes the expected CURIE so that a lookup result can be
        compared against it by canonical identifier rather than by exact string.

        :param params_lists: every params_list this assertion was invoked with.
        :param nodenorm: used to normalize expected CURIEs before comparison.
        :param nameres: the NameRes service to evaluate against.
        :param pass_if_found_in_top: how far down the ranked results the expected
            CURIE may appear and still count as a pass. Also caps the number of
            results requested from NameRes.
        :param label: human-readable identifier for the source being evaluated.
        """
        return iter([])


class NodeNormTest(AssertionHandler):
    """Base class for assertions that test NodeNorm.

    Subclasses implement test_params_list() instead of test_with_nodenorm().
    """

    TAKES_CONFLATIONS = True

    def test_with_nodenorm(
        self, params_lists: list[ParamsList], nodenorm: NodeNormService, label: str = ""
    ) -> Iterator[TestResult]:
        if not params_lists:
            yield self.failed(f"No parameters provided in {label}")
            return
        results = []
        for prepared in self.prepare_params_lists(params_lists, nodenorm, label):
            if prepared.failure:
                results.append(prepared.failure)
                continue
            conflated = ConflatedNodeNorm(nodenorm, prepared.conflations)
            results.extend(self.test_params_list(prepared.params, conflated, label))
        if not results:
            yield self.failed(f"No test results returned in {label}")
            return
        yield from results

    def test_params_list(self, params: ParamsList, nodenorm: NodeNormService, label: str = "") -> Iterator[TestResult]:
        """Override this to implement the assertion. Called once per params_list.

        *params* leaves out a conflations= option, which *nodenorm* applies instead.
        It already satisfies everything declared on the class: its length is
        within MIN_PARAMS/MAX_PARAMS, it is stripped, and (unless VALIDATE_CURIES
        is off) every param that curie_params() selects is a well-formed CURIE.
        Implementations may index into it accordingly without re-checking. Every
        CURIE is also pre-warmed in *nodenorm*'s cache, so normalize_curie() calls
        here are free.

        Yield one TestResult per thing checked — usually one per CURIE — rather
        than a single aggregate, so a failure report names the CURIE that failed.

        :param params: this params_list's parameters; see the handler's PARAMETERS.
        :param nodenorm: the NodeNorm service to evaluate against, which applies this
            params_list's conflations to every request: do not pass conflation parameters.
        :param label: human-readable identifier for the source being evaluated.
        """
        raise NotImplementedError

    # Stand-in for the Biolink type in a message when NodeNorm returned none.
    # Deliberately unlike any real type: current ones are prefixed ("biolink:Gene")
    # and older ones were lowercase prose ("chemical entity"), so shouting it in
    # caps keeps a reader from mistaking the placeholder for a type Babel returned.
    NO_TYPE = "NO TYPE RETURNED"

    @staticmethod
    def first_type(result: dict) -> str:
        """First Biolink type of a resolved node, or NO_TYPE if the node has none.

        NodeNorm normally returns a non-empty `type` list, but guard against an empty
        (or missing) one so message formatting never raises IndexError/KeyError."""
        types = result.get("type") or []
        return types[0] if types else NodeNormTest.NO_TYPE

    def resolved_message(self, curie: str, result: dict, nodenorm: NodeNormService) -> str:
        """Standard pass-message when a CURIE resolves.

        *result* is one entry of a NodeNorm get_normalized_nodes response, i.e. a
        non-None value from normalize_curie()/normalize_curies().
        """
        return (
            f"Resolved {curie} to {result['id']['identifier']} "
            f'({self.first_type(result)}, "{result["id"].get("label", "")}") '
            f"with NodeNormalization service {nodenorm}"
        )


class NameResTest(AssertionHandler):
    """Base class for assertions that test NameRes.

    Subclasses implement test_params_list() instead of test_with_nameres().
    """

    # NameRes loads Babel's conflated synonym files, which merge each GeneProtein and
    # DrugChemical group into one record keyed on the group's first identifier, and that is
    # the identifier NodeNorm returns with both conflations on. So /lookup returns, and
    # /synonyms is keyed on, the conflated identifier. Without DrugChemical conflation,
    # CHEBI:31690 (imatinib mesylate) normalizes to itself, which /synonyms answers {} for
    # and /lookup never returns, while its names are under CHEBI:45783 (on every NameRes
    # target, Solr and Elasticsearch, in 2026-11). Set here as well as on the base class
    # because it follows from how NameRes is built, whatever NodeNorm assertions default to,
    # and TAKES_CONFLATIONS stays off because any other choice would look for an identifier that
    # NameRes never returns.
    CONFLATIONS = frozenset({"GeneProtein", "DrugChemical"})

    def test_with_nameres(
        self,
        params_lists: list[ParamsList],
        nodenorm: NodeNormService,
        nameres: NameResService,
        pass_if_found_in_top: int = 5,
        label: str = "",
    ) -> Iterator[TestResult]:
        if not params_lists:
            yield self.failed(f"No parameters provided in {label}")
            return
        results = []
        for prepared in self.prepare_params_lists(params_lists, nodenorm, label):
            if prepared.failure:
                results.append(prepared.failure)
                continue
            conflated = ConflatedNodeNorm(nodenorm, prepared.conflations)
            results.extend(self.test_params_list(prepared.params, conflated, nameres, pass_if_found_in_top, label))
        if not results:
            yield self.failed(f"No test results returned in {label}")
            return
        yield from results

    def test_params_list(
        self,
        params: ParamsList,
        nodenorm: NodeNormService,
        nameres: NameResService,
        pass_if_found_in_top: int,
        label: str = "",
    ) -> Iterator[TestResult]:
        """Override this to implement the assertion. Called once per params_list.

        *params* satisfies MIN_PARAMS/MAX_PARAMS and is stripped, with the params
        that curie_params() selects validated as CURIEs and pre-warmed in
        *nodenorm*'s cache. See NodeNormTest.test_params_list() for the shared
        contract; the arguments are documented on test_with_nameres().
        """
        raise NotImplementedError


# Registry — import submodules after base classes are defined to avoid circular imports.
from babel_validation.assertions.common import NeededHandler  # noqa: E402
from babel_validation.assertions.nameres import SearchByNameHandler, ShouldNotHaveSynonymHandler  # noqa: E402
from babel_validation.assertions.nodenorm import (  # noqa: E402
    DoesNotResolveHandler,
    DoesNotResolveWithHandler,
    HasLabelHandler,
    ResolvesHandler,
    ResolvesWithHandler,
    ResolvesWithTypeHandler,
)


def _register(handlers: list[AssertionHandler]) -> dict[str, AssertionHandler]:
    """Index *handlers* by NAME, rejecting what a dict comprehension would hide.

    Assertion names are matched case-insensitively by lowercasing the name used
    in the issue, so a NAME that is not already lowercase can never be looked up.
    A duplicate NAME would silently drop one of the two handlers.  Both are
    mistakes only made while adding an assertion, so fail loudly at import.
    """
    registry: dict[str, AssertionHandler] = {}
    for handler in handlers:
        name = handler.NAME
        if not name or name != name.lower():
            raise ValueError(f"{type(handler).__name__}.NAME must be a non-empty lowercase string, got {name!r}")
        if name in registry:
            raise ValueError(
                f"{type(handler).__name__}.NAME {name!r} is already registered by {type(registry[name]).__name__}"
            )
        registry[name] = handler
    return registry


# Every assertion type the parser will recognise, keyed by its lowercase NAME.
# Registration order is irrelevant — README.md groups handlers by the service they
# test, not by their position here.
ASSERTION_HANDLERS: dict[str, AssertionHandler] = _register(
    [
        ResolvesHandler(),
        DoesNotResolveHandler(),
        ResolvesWithHandler(),
        DoesNotResolveWithHandler(),
        HasLabelHandler(),
        ResolvesWithTypeHandler(),
        SearchByNameHandler(),
        ShouldNotHaveSynonymHandler(),
        NeededHandler(),
    ]
)
