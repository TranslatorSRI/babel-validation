"""
Check that NodeNorm ES answers from the Babel release a request asks for.

NodeNorm ES holds several Babel releases at once, and a request picks one with `babel_version`
(biothings/NodeNormalizationAPI#53). The releases on offer are in /status, the release a
response came from is in its X-Babel-Version header, and a release that is not on offer is
an HTTP 400: a request must never be answered from another release without saying so.

The header alone would not show that the data came from that release, so RELEASE_FACTS below
has answers that differ between releases. One of them differs only because of DrugChemical
conflation, which NodeNorm ES looks up separately.

NodeNorm Redis holds one release and ignores `babel_version`, so every test here skips on it.
"""

import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field

import pytest
import requests

from babel_validation.services.service_checks import get_status, offered_babel_releases, truncated_repr

REQUEST_TIMEOUT = 30

# "EXCESS LMW-DNA": a synonym of systemic lupus erythematosus in 2025sep1, its own clique in 2026jul22.
EXCESS_LMW_DNA = "UMLS:C1835309"
# Water O-15: conflated with water in 2025sep1, but not in 2026jul22.
WATER_O_15 = "PUBCHEM.COMPOUND:10129877"
CURIES = [EXCESS_LMW_DNA, WATER_O_15]

# What each Babel release answers, for the requests in REQUESTS. A published release does not
# change, so these stay true for as long as a target offers it. When one is retired, add
# another: test_the_facts_tell_a_release_from_the_default fails once none is left to check.
RELEASE_FACTS = {
    "2025sep1": {
        "conflated": {EXCESS_LMW_DNA: "MONDO:0007915", WATER_O_15: "CHEBI:15377"},
        "unconflated": {EXCESS_LMW_DNA: "MONDO:0007915", WATER_O_15: "UNII:63M8RYN44N"},
        "has_food": False,
    },
    "2026jul22": {
        "conflated": {EXCESS_LMW_DNA: EXCESS_LMW_DNA, WATER_O_15: "UNII:63M8RYN44N"},
        "unconflated": {EXCESS_LMW_DNA: EXCESS_LMW_DNA, WATER_O_15: "UNII:63M8RYN44N"},
        "has_food": True,
    },
}

# Well formed but never a release, and empty.
UNSUPPORTED_RELEASES = ["1999jan1", ""]


class BabelVersionIgnored(AssertionError):
    """
    Raised only when POST /get_normalized_nodes answers from its default release although the
    query string named another, which is the ``raises=`` of the strict xfail for
    biothings/NodeNormalizationAPI#66.
    """


def normalized_ids(body):
    """
    The preferred identifier of each CURIE in a get_normalized_nodes response, or None for a null
    node. A later Babel release may drop one of CURIES, and a test of which release answered
    should not fail for that: only RELEASE_FACTS says what a release has to contain.
    """
    assert isinstance(body, dict) and set(body) == set(CURIES), f"Expected a node per CURIE: {truncated_repr(body)}"
    ids = {}
    for curie, node in body.items():
        if node is None:
            ids[curie] = None
            continue
        node_id = node.get("id") if isinstance(node, dict) else None
        assert isinstance(node_id, dict), f"{curie} has no node with an id: {truncated_repr(node)}"
        ids[curie] = node_id.get("identifier")
    return ids


def setid_curies(body):
    """The normalized CURIEs in a get_setid response, from GET or for the one set we POST."""
    # POST answers with an object keyed by input index, where NodeNorm Redis sends a list
    # (biothings/NodeNormalizationAPI#48). test_nodenorm_endpoints.py tracks that, so take either.
    if isinstance(body, list) and len(body) == 1:
        body = body[0]
    elif isinstance(body, dict) and set(body) == {"0"}:
        body = body["0"]
    curies = body.get("normalized_curies") if isinstance(body, dict) else None
    assert isinstance(curies, list), f"Expected normalized_curies: {truncated_repr(body)}"
    return sorted(curies, key=repr)


def semantic_types(body):
    """The semantic types as a set: their order is not part of the answer."""
    types = body.get("semantic_types") if isinstance(body, dict) else None
    types = types.get("types") if isinstance(types, dict) else None
    assert isinstance(types, list) and all(isinstance(t, str) for t in types), (
        f"Expected a list of semantic types: {truncated_repr(body)}"
    )
    return set(types)


@dataclass(frozen=True)
class NodeNormRequest:
    """A request that takes babel_version, and how to read and check what it answers."""

    name: str
    method: str
    path: str
    # Reads the part of the response that depends on the Babel release.
    read: Callable
    # Whether what `read` returned is what a release's RELEASE_FACTS say.
    matches: Callable
    params: dict = field(default_factory=dict)
    json: object = None
    # POST /get_normalized_nodes takes babel_version in its body, and the others, POST /get_setid
    # included, in the query string.
    release_in_body: bool = False

    def send(self, target_info, release=None):
        """Send the request, naming a Babel release unless it is None."""
        params, json = self.params, self.json
        if release is not None:
            if self.release_in_body:
                json = {**json, "babel_version": release}
            else:
                params = {**params, "babel_version": release}
        url = urllib.parse.urljoin(target_info["NodeNormURL"], self.path)
        return requests.request(self.method, url, params=params, json=json, timeout=REQUEST_TIMEOUT)

    def answer(self, target_info, release=None):
        """Send the request, and return the release it was answered from and what `read` makes of it."""
        response = self.send(target_info, release)
        assert response.ok, (
            f"{self.name} for Babel {release!r} returned HTTP {response.status_code}: {truncated_repr(response.text)}"
        )
        return response.headers.get("X-Babel-Version"), self.read(response.json())


def matches_ids(conflation):
    return lambda ids, facts: ids == facts[conflation]


def matches_setid(curies, facts):
    return curies == sorted(facts["conflated"].values())


def matches_food(types, facts):
    return ("biolink:Food" in types) == facts["has_food"]


POST_NORMALIZED_NODES = NodeNormRequest(
    "POST get_normalized_nodes",
    "POST",
    "get_normalized_nodes",
    normalized_ids,
    matches_ids("conflated"),
    json={"curies": CURIES, "conflate": False, "drug_chemical_conflate": True},
    release_in_body=True,
)

# Every endpoint that takes babel_version, by each method.
REQUESTS = [
    NodeNormRequest(
        "GET get_normalized_nodes",
        "GET",
        "get_normalized_nodes",
        normalized_ids,
        matches_ids("conflated"),
        params={"curie": CURIES, "conflate": "false", "drug_chemical_conflate": "true"},
    ),
    POST_NORMALIZED_NODES,
    NodeNormRequest(
        "GET get_setid",
        "GET",
        "get_setid",
        setid_curies,
        matches_setid,
        params={"curie": CURIES, "conflation": ["DrugChemical"]},
    ),
    NodeNormRequest(
        "POST get_setid",
        "POST",
        "get_setid",
        setid_curies,
        matches_setid,
        json=[{"curies": CURIES, "conflations": ["DrugChemical"]}],
    ),
    NodeNormRequest("GET get_semantic_types", "GET", "get_semantic_types", semantic_types, matches_food),
]

# Water O-15 has the same identifier in both releases without conflation, so this is the
# control that its conflated answer differs because of the conflation.
UNCONFLATED = NodeNormRequest(
    "POST get_normalized_nodes without conflation",
    "POST",
    "get_normalized_nodes",
    normalized_ids,
    matches_ids("unconflated"),
    json={"curies": CURIES, "conflate": False, "drug_chemical_conflate": False},
    release_in_body=True,
)


def each_request(nodenorm_requests):
    return pytest.mark.parametrize("nodenorm_request", nodenorm_requests, ids=lambda r: r.name.replace(" ", "-"))


@pytest.fixture
def releases(target_info):
    """The target's default Babel release, and the set of every release it offers."""
    if target_info["NodeNormBackend"] != "elasticsearch":
        pytest.skip("NodeNorm Redis holds one Babel release and ignores babel_version")
    return offered_babel_releases(target_info)


def test_status_agrees_on_the_default_release(target_info, releases):
    """Clients read the default release from babel_version (ORION does) or from babel.default_version."""
    default, _ = releases  # offered_babel_releases() checks that it is one of those on offer.
    status_url, status_json = get_status(target_info)
    assert status_json.get("babel_version") == default, (
        f"{status_url} reports babel_version {truncated_repr(status_json.get('babel_version'))}, but "
        f"babel.default_version {default!r}"
    )


@each_request(REQUESTS)
def test_every_offered_release_can_be_asked_for(target_info, releases, nodenorm_request):
    _, offered = releases
    answered_from = {release: nodenorm_request.answer(target_info, release)[0] for release in sorted(offered)}
    wrong = {asked: answered for asked, answered in answered_from.items() if answered != asked}
    assert not wrong, f"{nodenorm_request.name} answered from another Babel release: {truncated_repr(wrong)}"


@each_request(REQUESTS)
def test_the_default_release_is_used_when_none_is_named(target_info, releases, nodenorm_request):
    default, _ = releases
    answered_from, answer = nodenorm_request.answer(target_info)
    assert answered_from == default, (
        f"{nodenorm_request.name} without babel_version answered from {truncated_repr(answered_from)}, "
        f"not the default release {default!r}"
    )
    _, named_answer = nodenorm_request.answer(target_info, default)
    assert answer == named_answer, (
        f"{nodenorm_request.name} answered {truncated_repr(answer)} without babel_version, but "
        f"{truncated_repr(named_answer)} for babel_version={default}"
    )


@pytest.mark.parametrize("release", sorted(RELEASE_FACTS))
@each_request([*REQUESTS, UNCONFLATED])
def test_the_answer_comes_from_the_release_asked_for(target_info, releases, nodenorm_request, release):
    _, offered = releases
    if release not in offered:
        pytest.skip(f"This target does not offer Babel {release}, only {', '.join(sorted(offered))}")
    _, answer = nodenorm_request.answer(target_info, release)
    assert nodenorm_request.matches(answer, RELEASE_FACTS[release]), (
        f"{nodenorm_request.name} for Babel {release} answered {truncated_repr(answer)}, which is not what "
        f"that release says: {RELEASE_FACTS[release]}"
    )


@each_request(REQUESTS)
def test_the_facts_tell_a_release_from_the_default(target_info, releases, nodenorm_request):
    """Otherwise the test above could pass, or skip, on a NodeNorm ES that always used its default."""
    default, offered = releases
    others = offered - {default}
    if not others:
        pytest.skip(f"This target offers only its default Babel release, {default}")
    _, default_answer = nodenorm_request.answer(target_info, default)
    # Having facts is not enough: the default release may give the same answer.
    assert any(
        not nodenorm_request.matches(default_answer, RELEASE_FACTS[release])
        for release in others & RELEASE_FACTS.keys()
    ), (
        f"RELEASE_FACTS has nothing that tells {', '.join(sorted(others))} from the default release {default} in "
        f"{nodenorm_request.name}, so nothing checks that its answer comes from a release other than the "
        f"default. Add answers that do."
    )


@pytest.mark.parametrize("release", UNSUPPORTED_RELEASES, ids=repr)
@each_request(REQUESTS)
def test_an_unsupported_release_is_refused(target_info, releases, nodenorm_request, release):
    assert_refused(nodenorm_request, nodenorm_request.send(target_info, release), release, releases)


def test_a_release_that_is_not_a_string_is_refused(target_info, releases):
    """Only a JSON body can hold one: in a query string everything is a string."""
    assert_refused(POST_NORMALIZED_NODES, POST_NORMALIZED_NODES.send(target_info, 20250901), 20250901, releases)


def assert_refused(nodenorm_request, response, release, releases):
    """Assert an HTTP 400 that lists the releases on offer, whatever format the error is in."""
    _, offered = releases
    assert response.status_code == 400, (
        f"{nodenorm_request.name} for Babel {release!r} should be an HTTP 400, got HTTP {response.status_code} "
        f"from Babel {truncated_repr(response.headers.get('X-Babel-Version'))}: {truncated_repr(response.text)}"
    )
    unlisted = sorted(name for name in offered if name not in response.text)
    assert not unlisted, (
        f"{nodenorm_request.name} refused Babel {release!r} without saying that {', '.join(unlisted)} "
        f"is on offer: {truncated_repr(response.text)}"
    )


@pytest.mark.xfail(
    strict=True,
    raises=BabelVersionIgnored,
    reason="POST /get_normalized_nodes ignores babel_version in the query string (biothings/NodeNormalizationAPI#66)",
)
def test_post_does_not_ignore_a_release_in_the_query_string(target_info, releases):
    """
    POST /get_normalized_nodes reads babel_version from its body, but POST /get_setid from the
    query string, so a client can easily put it in the wrong place. Using it or refusing it are
    both fine; answering from the default release as if it had not been sent is not.
    """
    default, offered = releases
    others = sorted(offered - {default})
    if not others:
        pytest.skip(f"This target offers only its default Babel release, {default}")

    url = urllib.parse.urljoin(target_info["NodeNormURL"], "get_normalized_nodes")
    response = requests.post(
        url, params={"babel_version": others[0]}, json=POST_NORMALIZED_NODES.json, timeout=REQUEST_TIMEOUT
    )
    if response.status_code == 400:
        return
    assert response.ok, f"POST {url} returned HTTP {response.status_code}: {truncated_repr(response.text)}"
    answered_from = response.headers.get("X-Babel-Version")
    if answered_from == default:
        raise BabelVersionIgnored(f"POST {url}?babel_version={others[0]} answered from Babel {default}")
    assert answered_from == others[0], (
        f"POST {url}?babel_version={others[0]} answered from Babel {truncated_repr(answered_from)}"
    )
