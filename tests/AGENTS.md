# AGENTS.md — writing tests

Rules for writing tests in this directory. The root `AGENTS.md` has the rest, including
some about writing tests that you could break without opening a file here: the marker a new
unit test needs, OpenAPI validation, and the `service_checks.py` helpers to use before writing
a `requests` call. It also covers running the suite, filing issues, and "Untrusted Input",
which applies to test code as much as library code.

When writing new tests:
- Use the `target_info` fixture to get NodeNorm/NameRes URLs from targets.ini
- For Google Sheet-based tests, parametrize with `gsheet.test_rows()` and use the `test_category` fixture for category filtering
- Use `pytest.mark.xfail(strict=True)` for known failures (strict=True means unexpected passes also fail)
- When a known failure is one check inside a test that also makes requests and checks shapes, give
  the xfail a narrow `raises=`: an `AssertionError` subclass raised only by that check, as
  `KnownElasticsearchDiscrepancy` does in `tests/nodenorm/test_nodenorm_endpoints.py`. A bare strict
  xfail — or `raises=AssertionError` — also absorbs a deployment that is down, a body that isn't
  JSON and every earlier assertion, so a new breakage reads as the old one. Raise it only on the
  bug's own signature, and use a plain assert for anything else that check could catch: only
  lower-cased `biolink:` classes, only an object keyed `"0"`..`"n-1"`, and a 500 only while the
  rest of the deployment still answers. "Not a list" or "any 500" would absorb an unrelated
  regression or an outage just the same. Don't swap the marker for
  an imperative `pytest.xfail()` plus `pytest.fail()` on a pass: that message starts with
  `Failed: `, so `generate_report.py` counts it as failed rather than xpassed
- **A Google Sheet row or an issue's BabelTests that fail for a known reason get an entry in
  `tests/expectations.yaml`, not an xfail in a test file** (`docs/release-triage.md`). The
  xfail patterns here are for hand-written tests.
- **For something fixed in a newer service version than a target runs, gate on the version**
  with `nodenorm_version()` or `nameres_version()` from `service_checks.py`. Apply the xfail
  only on the versions known to have the bug, so that another version with the same symptom
  fails plainly. Those two fail the test when a target reports no version they can read; when
  the version only decides whether to apply such an xfail, read it with
  `parse_nameres_version()` and treat `None`, or a `/status` that cannot be fetched, as a
  version without the bug, as `nameres_version_if_known()` in
  `tests/nameres/test_nameres_api.py` does, so the test still checks what it checks
  everywhere else. The Elasticsearch-backed NameRes reports no `nameres_version`, so check the
  backend first (biothings/NameResolutionAPI#24 asks it to report `version`, `nameres_version`
  and `backend`, as the Solr NameRes does from v1.8.0).
- **Give a test at most one xfail mark, however many known bugs it has.** pytest settles which
  xfail applies before the test runs, so a mark added during the test (`request.applymarker`,
  for one backend only, say) is silently ignored if the test already has an xfail decorator,
  whichever order the marks are in. Add a single mark at run time whose `raises=` is a tuple of
  every bug that applies on that target, as `expect_known_bugs()` in
  `tests/nameres/test_nameres_taxon_specific.py` does
- **A test of what Translator's knowledge graphs contain is about the Babel release they were built
  on, not the one NodeNorm serves**, so `require_babel_release()` is the wrong gate for it. Read
  the graphs' own releases with `get_graphs()` from `service_checks.py`, and skip a target with no
  `RetrieverURL`, as `tests/retriever/test_retriever_graphs.py` does
- Checks that an endpoint's *response shape* matches what NodeNorm's OpenAPI document and its Redis
  implementation promise go in `tests/nodenorm/test_nodenorm_endpoints.py`, which runs against every
  target; per-CURIE data regressions go in `by_issue/`
- **`tests/nodenorm/by_issue/` holds tests written for one particular bug**, each tied to the
  GitHub issue(s) that describe it, whoever or whatever wrote them. A test there catches the bug
  returning and shows when the specific problem in its issue has been fixed. If the bug turns
  out to be broader than its issue, the general check goes elsewhere in `tests/` (or into the
  GitHub issue tests); the per-issue test stays here.
- **A test whose expectations are only true from one Babel release on** (a compendium that
  did not exist before it, a clique it rearranged) calls
  `require_babel_release(target_info, "2026jul22")` from
  `src/babel_validation/services/service_checks.py` first. It
  skips targets serving an older release (prod and test were on 2025sep1 in 2026-11). Without
  it the test fails there for the wrong reason, and a strict xfail turns into an XPASS failure
  on an ES deployment that is simply one release behind. A target whose `/status` fails or
  reports no well-formed `babel_version` *fails* rather than skips: skipping would turn a
  broken `/status` into a green run that tested nothing.
- **A test of facts that a later Babel release will change asks NodeNorm ES for its release by
  name**: pass `**babel_release_params(target_info, "2026jul22")` to `get_normalized_node()` in
  place of calling `require_babel_release()`, as `by_issue/biothings/test_issue_62.py` does. ES keeps
  several releases loaded, so the test goes on testing the same data when the target's default moves
  on. Use `require_babel_release()` when the expectation should hold on every later release too,
  since holding such a test to an old release would hide a regression in the new one. NodeNorm Redis
  has one release and ignores `babel_version`, so the helper never sends it there.
- **A test of a node's Biolink ancestor types gates on the Biolink Model, not the Babel
  release.** Babel gives each clique one type; NodeNorm adds its ancestors at query time from
  the Biolink Model the deployment loads, so a Biolink upgrade changes the `type` list with
  Babel's data untouched. Call `require_biolink_model(target_info, "4.4.0")`, as
  `tests/nodenorm/test_nodenorm_types.py` does. To tell which of the two moved, ask the
  Elasticsearch NodeNorm for an older index with `babel_version` in the request: it serves
  every release it holds through one Biolink Model.
- **Don't pin clique sizes or identifier counts in a regression test.** Assert the property the
  bug broke (no duplicates, no HTTP 500, not null) instead. `test_issue_11` once asserted the 17/32
  identifiers from its issue, which were one Babel release's cliques, and failed on every target
  running the next release with nothing actually wrong.
- **Don't assert on `caplog.text` for anything about control characters**: it does not carry
  them through, so such a test passes whatever the code does. Read `caplog.records` and
  `getMessage()` instead.
- Import shared classes from `babel_validation.*` (e.g. `from babel_validation.services.nodenorm import CachedNodeNorm`)
