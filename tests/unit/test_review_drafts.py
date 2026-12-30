"""Unit tests for the tool that lists drafted assertions one statement at a time for a person to judge.
No network: the services and GitHub are stand-ins, and every issue is made up."""

import csv
import json

import pytest

from babel_validation.assertions import ASSERTION_HANDLERS
from babel_validation.services.nodenorm import CachedNodeNorm, ReleaseNodeNorm
from babel_validation.tools import review_drafts
from babel_validation.tools.babel_build import BuildNodeNorm
from babel_validation.tools.claims import claims, parse
from babel_validation.tools.review_drafts import (
    build_rows,
    fix_in_build,
    implied,
    issue_state,
    read_review,
    report_section,
    score,
    write_review,
)

pytestmark = pytest.mark.unit

RELEASES = ["2025sep1", "2026jul22"]
NOT_ASKED = {"issue_state": "", "fix_in_build": ""}


def _claims(*assertions):
    text = "\n".join(f"{{{{BabelTest|{assertion}}}}}" for assertion in assertions)
    return claims(parse(text, "test")["assertions"])


def _claim(assertion):
    [claim] = _claims(assertion)
    return claim


def _item(number=406, reference="ResolvesWith|A:1|A:2", report="A:1 and A:2 are the same", title="One drug"):
    return {
        "repository": "NCATSTranslator/Babel",
        "number": number,
        "url": f"https://github.com/NCATSTranslator/Babel/issues/{number}",
        "title": title,
        "report": report,
        "reference": [f"{{{{BabelTest|{reference}}}}}"],
        "draft": None,
    }


def _drafts(items=None, **models):
    """What load_drafts() returns: for each model, its text for each issue."""
    items = items or [_item()]
    return items, {
        model: {item["url"]: "\n".join(f"{{{{BabelTest|{a}}}}}" for a in assertions) for item in items}
        for model, assertions in models.items()
    }


def _build(items, drafts, earlier=(), results=None, labels=None):
    return build_rows(
        items,
        drafts,
        list(earlier),
        RELEASES,
        run=results or (lambda claim, release: "pass"),
        label=labels or (lambda claim: ""),
        states={item["url"]: NOT_ASKED for item in items},
    )


def _by_assertion(rows):
    return {row["assertion"].partition("|conflations")[0]: row for row in rows}


@pytest.mark.parametrize(
    "written, claim",
    [
        (["ResolvesWith|A:1|A:2", "ResolvesWith|A:1|A:3"], "ResolvesWith|A:1|A:2|A:3"),
        (["ResolvesWith|A:1|A:2", "ResolvesWith|a:1|A:3"], "ResolvesWith|A:2|A:3"),
        (["ResolvesWith|A:1|A:2|A:3"], "ResolvesWith|A:1|A:3"),
        (["ResolvesWith|A:1|A:2|conflations=none"], "ResolvesWith|A:1|A:2"),
        (["ResolvesWith|A:1|A:2|conflations=none"], "ResolvesWith|A:1|A:2|conflations=DrugChemical"),
        (["ResolvesWith|A:1|A:2"], "Resolves|A:1|conflations=none"),
        (["ResolvesWithType|biolink:Drug|A:1"], "Resolves|A:1"),
        (["HasLabel|A:1|a label"], "Resolves|A:1"),
        (["Resolves|A:1"], "Resolves|A:1|conflations=none"),
        (["DoesNotResolveWith|A:1|A:2"], "DoesNotResolveWith|A:1|A:2|conflations=none"),
    ],
)
def test_a_statement_follows_from_others(written, claim):
    assert implied(_claim(claim), _claims(*written))


@pytest.mark.parametrize(
    "written, claim",
    [
        (["ResolvesWith|A:1|A:2", "ResolvesWith|A:3|A:4"], "ResolvesWith|A:1|A:3"),
        # Cliques that a conflation joins can be separate without it, and the reverse for "not with".
        (["ResolvesWith|A:1|A:2"], "ResolvesWith|A:1|A:2|conflations=none"),
        (["ResolvesWith|A:1|A:2|conflations=GeneProtein"], "ResolvesWith|A:1|A:2|conflations=DrugChemical"),
        (["DoesNotResolveWith|A:1|A:2|conflations=none"], "DoesNotResolveWith|A:1|A:2"),
        # "Not all the same", so it says nothing about any two of the three.
        (["DoesNotResolveWith|A:1|A:2|A:3"], "DoesNotResolveWith|A:1|A:2"),
        (["Resolves|A:1", "Resolves|A:2"], "ResolvesWith|A:1|A:2"),
        (["ResolvesWithType|biolink:Drug|A:1|conflations=none"], "ResolvesWithType|biolink:Drug|A:1"),
        (["DoesNotResolve|A:1"], "Resolves|A:1"),
        (["SearchByName|a|A:1"], "Resolves|A:1"),
    ],
)
def test_a_statement_does_not_follow_from_others(written, claim):
    assert not implied(_claim(claim), _claims(*written))


def test_each_statement_has_one_row_saying_who_wrote_it():
    items, drafts = _drafts([_item(reference="ResolvesWith|A:1|A:2|A:3")], opus=["ResolvesWith|A:1|A:2", "ResolvesWith|A:1|A:3"], sonnet=["Resolves|A:9"])  # fmt: skip
    rows = _by_assertion(_build(items, drafts))
    who = {assertion: (row["maintainer"], row["opus"], row["sonnet"]) for assertion, row in rows.items()}
    assert who == {
        "ResolvesWith|A:1|A:2|A:3": ("yes", "implied", ""),
        "ResolvesWith|A:1|A:2": ("implied", "yes", ""),
        "ResolvesWith|A:1|A:3": ("implied", "yes", ""),
        "Resolves|A:9": ("", "", "yes"),
    }


def test_a_curie_in_another_case_is_the_same_statement():
    items, drafts = _drafts(opus=["ResolvesWith|a:1|A:2"])
    [row] = _build(items, drafts)
    assert (row["maintainer"], row["opus"]) == ("yes", "yes")
    assert row["assertion"].startswith("ResolvesWith|A:1|A:2")


def test_nobody_but_the_reviewer_fills_in_a_verdict():
    items, drafts = _drafts(opus=["ResolvesWith|A:1|A:2"])
    [row] = _build(items, drafts)
    assert (row["follows_from_report"], row["notes"]) == ("", "")


def test_a_rebuild_keeps_verdicts_and_renews_the_rest():
    items, drafts = _drafts(opus=["Resolves|A:1"])
    rows = _build(items, drafts)
    for row in rows:
        row["follows_from_report"], row["notes"] = "yes", "- as reported,\nin the title"
    rebuilt = _build(items, drafts, rows, results=lambda claim, release: "fail")
    assert [(r["follows_from_report"], r["notes"]) for r in rebuilt] == [("yes", "- as reported,\nin the title")] * 2
    assert {r["result_2026jul22"] for r in rebuilt} == {"fail"}


def test_a_judged_statement_that_nobody_makes_any_more_is_kept_and_an_unjudged_one_is_not():
    items, drafts = _drafts(opus=["Resolves|A:1", "Resolves|A:2"])
    earlier = _build(items, drafts)
    _by_assertion(earlier)["Resolves|A:1"]["follows_from_report"] = "no"
    _, now = _drafts(opus=["Resolves|A:3"])
    rows = _by_assertion(_build(items, now, earlier))
    assert rows["Resolves|A:1"]["follows_from_report"] == "no"
    assert rows["Resolves|A:1"]["opus"] == ""
    assert "Resolves|A:2" not in rows


@pytest.mark.parametrize("typed", ["Resolves|A:9", "{{BabelTest|Resolves|A:9}}"])
def test_a_row_the_reviewer_added_is_kept_even_before_it_has_a_verdict(typed):
    items, drafts = _drafts(opus=["ResolvesWithType|biolink:Drug|A:9"])
    added = dict.fromkeys(_build(items, drafts)[0], "") | {"issue": "Babel#406", "assertion": typed}
    rows = _by_assertion(_build(items, drafts, [added]))
    assert rows[typed]["opus"] == "implied"
    assert rows[typed]["maintainer"] == ""
    assert rows[typed]["result_2026jul22"] == "pass"


def test_an_added_row_that_is_not_an_assertion_is_kept_without_results():
    items, drafts = _drafts(opus=[])
    added = dict.fromkeys(_build(items, drafts)[0], "") | {"issue": "Babel#406", "assertion": "=both should merge"}
    row = _by_assertion(_build(items, drafts, [added]))["=both should merge"]
    assert (row["opus"], row["result_2025sep1"]) == ("", "n/a")


def test_an_added_row_for_an_unknown_issue_is_an_error():
    items, drafts = _drafts(opus=[])
    added = dict.fromkeys(_build(items, drafts)[0], "") | {"issue": "Babel#407", "assertion": "Resolves|A:1"}
    with pytest.raises(SystemExit, match="Babel#407"):
        _build(items, drafts, [added])


def test_a_generated_cell_cannot_run_as_a_formula_or_hide_a_character():
    items, drafts = _drafts(opus=[])
    [row] = _build(items, drafts, labels=lambda claim: "=HYPERLINK(1)\u202e")
    assert row["labels"] == "'=HYPERLINK(1)\\u202e"


def test_what_a_spreadsheet_application_saves_can_be_read_back(tmp_path):
    items, drafts = _drafts(opus=["Resolves|A:1"])
    rows = _build(items, drafts)
    rows[0]["follows_from_report"] = " Yes "
    path = tmp_path / "review.csv"
    write_review(path, rows)
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes().replace(b"\n", b"\r\n") + b",,,,,,,,,,,\r\n")
    read = read_review(path)
    assert len(read) == len(rows)
    assert read[0]["follows_from_report"] == "yes"
    assert [r["assertion"] for r in read] == [r["assertion"] for r in rows]


def test_a_verdict_that_is_not_one_of_the_three_is_an_error(tmp_path):
    items, drafts = _drafts(opus=[])
    rows = _build(items, drafts)
    rows[0]["follows_from_report"] = "maybe"
    write_review(tmp_path / "review.csv", rows)
    with pytest.raises(SystemExit, match="line 2.*'maybe'"):
        read_review(tmp_path / "review.csv")


def test_a_report_cannot_close_the_block_it_is_shown_in():
    item = _item(report="````\n# not a heading\r\n````\x1b[31m")
    section = report_section(item, "2020-03-26", [{"assertion": "Resolves|A:1", "labels": ""}])
    fence = section.split("text\n")[0].splitlines()[-1]
    assert fence == "`````"
    assert section.count(f"\n{fence}") == 4  # the report's and the assertions', each opened and closed
    assert "\x1b" not in section and "\r" not in section and "\\x1b" in section
    assert "One drug" in section and "2020-03-26" in section and item["url"] in section


class _GitHub:
    """Babel's manifest and tags: only 2025sep1 is in the manifest, and every tag lacks every commit."""

    def graphql(self, query, variables):
        if "releases.yaml" in query:
            return {"repository": {"object": {"text": "releases: [{id: 2025sep1, babel: v1.13}]"}}}
        return {"repository": {"ref": {"compare": {"status": "AHEAD"}}}}


@pytest.mark.parametrize(
    "release, opened, expected",
    [
        ("2022dec2", "2025-08-14T10:00:00Z", False),  # not in the manifest, but built years before
        ("2022dec2", "2022-11-30T10:00:00Z", None),
        ("2022dec2", "2022-12-02T10:00:00Z", None),  # the day it was built
        ("2025sep1", "2025-08-14T10:00:00Z", False),
    ],
)
def test_a_release_cannot_contain_what_was_opened_after_it(release, opened, expected):
    releases = review_drafts.Releases(_GitHub())
    assert releases.contains(release, {"createdAt": opened, "mergeCommit": {"oid": "abc"}}) is expected


@pytest.mark.parametrize(
    "in_releases, expected",
    [
        ({"2025sep1": True, "2026jul22": True}, "2025sep1"),
        ({"2025sep1": False, "2026jul22": True}, "2026jul22"),
        ({"2025sep1": False, "2026jul22": False}, "none yet"),
        ({"2025sep1": None, "2026jul22": True}, "2026jul22; unclear for 2025sep1"),
        ({"2025sep1": False, "2026jul22": None}, "unclear for 2026jul22"),
        # A release before one that lacks the fix lacks it too, whether or not Babel's manifest lists it.
        ({"2022dec2": None, "2025sep1": False, "2026jul22": True}, "2026jul22"),
        ({"2022dec2": None, "2025sep1": False, "2026jul22": False}, "none yet"),
        (
            {"2022dec2": None, "2025mar31": False, "2025sep1": None, "2026jul22": True},
            "2026jul22; unclear for 2025sep1",
        ),
    ],
)
def test_the_first_build_with_a_fix(in_releases, expected):
    assert fix_in_build(RELEASES, in_releases) == expected


PR = {"number": 1504, "mergedAt": "2026-12-19T01:02:03Z", "repository": {"name": "Babel"}}


@pytest.mark.parametrize(
    "state, closer, expected",
    [
        ("OPEN", None, "open"),
        ("OPEN", {"closedAt": "2025-09-14T00:00:00Z", "pull_request": PR}, "open, reopened after Babel#1504, merged 2026-12-19"),
        ("CLOSED", {"closedAt": "2026-08-26T00:00:00Z", "pull_request": None}, "closed by hand 2026-08-26"),
        ("CLOSED", {"closedAt": "2026-12-19T00:00:00Z", "pull_request": PR}, "closed by Babel#1504, merged 2026-12-19"),
    ],
)  # fmt: skip
def test_how_an_issue_was_closed(state, closer, expected):
    assert issue_state(state, closer) == expected


def _scored(verdicts):
    """Rows of (issue, verdict, maintainer, opus)."""
    columns = ("issue", "follows_from_report", "maintainer", "opus")
    return [dict(zip(columns, row, strict=True)) | {"assertion": str(n), "notes": ""} for n, row in enumerate(verdicts)]


def test_scores_count_only_judged_rows():
    rows = _scored(
        [
            ("Babel#1", "yes", "yes", "yes"),
            ("Babel#1", "yes", "", "implied"),
            ("Babel#1", "yes", "yes", ""),
            ("Babel#1", "no", "", "yes"),
            ("Babel#1", "unsure", "", "yes"),
            ("Babel#1", "", "yes", "yes"),
            ("Babel#2", "yes", "", ""),  # added by the reviewer: nobody wrote it
        ]
    )
    result = score(rows)
    assert (result["rows"], result["judged"], result["unsure"], result["blank"]) == (7, 5, 1, 1)
    opus = result["writers"]["opus"]
    assert (opus["usable"], opus["complete"]) == ((1, 2), (2, 4))
    # Babel#2 has no row of Opus's to be usable, and none of its one supported statement.
    assert (opus["usable_by_issue"], opus["complete_by_issue"]) == (0.5, pytest.approx((2 / 3 + 0) / 2))
    assert result["writers"]["maintainer"]["complete"] == (2, 4)


def test_scores_of_an_unreviewed_file_are_absent_not_zero():
    opus = score(_scored([("Babel#1", "", "yes", "yes")]))["writers"]["opus"]
    assert opus["usable"] == (0, 0) and opus["usable_by_issue"] is None


def test_a_release_is_named_in_every_request(monkeypatch):
    seen = []
    nodenorm = CachedNodeNorm("https://nodenorm.example/")
    monkeypatch.setattr(
        nodenorm, "normalize_curies", lambda curies, **params: seen.append(params) or dict.fromkeys(curies)
    )
    release = ReleaseNodeNorm(nodenorm, "2025sep1")
    [result] = ASSERTION_HANDLERS["resolves"].test_with_nodenorm([["A:1", "conflations=none"]], release, "test")
    release.normalize_curie("A:1")
    assert {params["babel_version"] for params in seen} == {"2025sep1"}
    assert "2025sep1" in result.message


class _Nodes:
    """NodeNorm as run_claim() and label_of() use it: A:1 resolves only in the second release."""

    def __init__(self, fail=False):
        self.fail = fail

    def normalize_curies(self, curies, **params):
        if self.fail:
            raise ConnectionError("down")
        node = {"id": {"identifier": "B:1", "label": "best"}, "equivalent_identifiers": [{"identifier": "A:1", "label": "own"}, {"identifier": "B:1"}]}  # fmt: skip
        return {c: node if c in ("A:1", "B:1") and params["babel_version"] == "2026jul22" else None for c in curies}

    def normalize_curie(self, curie, **params):
        return self.normalize_curies([curie], **params)[curie]


@pytest.mark.parametrize(
    "assertion, release, expected",
    [
        ("Resolves|A:1", "2025sep1", "fail"),
        ("Resolves|A:1", "2026jul22", "pass"),
        ("Resolves|not a curie", "2026jul22", "invalid"),
        ("SearchByName|own|A:1", "2025sep1", "n/a"),  # NameRes serves only the other release
    ],
)
def test_a_statement_is_run_on_one_release(assertion, release, expected):
    runner = review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22")
    assert runner.run(_claim(assertion), release) == expected
    assert runner.errors == []


def _build_of(release, *looked_for):
    clique = {"type": "biolink:Drug", "identifiers": [{"i": "A:1", "l": "old name"}, {"i": "Z:1", "l": "gone since"}]}
    return BuildNodeNorm(
        {"release": release, "looked_for": looked_for, "cliques": [clique], "conflations": {}, "ancestors": {}}
    )


@pytest.mark.parametrize(
    "assertion, expected",
    [
        ("ResolvesWith|A:1|Z:1", "pass"),
        ("Resolves|Q:1", "fail"),
        ("Resolves|A:1|Q:2", "n/a"),  # Q:2 was never looked for, so nothing says that Babel lacked it
        ("SearchByName|own|A:1", "n/a"),
    ],
)
def test_a_statement_is_run_on_a_restored_build(assertion, expected):
    builds = {"2022dec2": _build_of("2022dec2", "A:1", "Z:1", "Q:1")}
    runner = review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22", builds=builds)
    claims_made = _claims(assertion)
    results = {runner.run(claim, "2022dec2") for claim in claims_made}
    assert expected in results and results <= {expected, "pass"}
    assert runner.errors == []
    assert runner.not_extracted == ({"Q:2"} if "Q:2" in assertion else set())


@pytest.mark.parametrize(
    "assertion, expected",
    [
        ("Resolves|B:1", "pass"),  # in either clique
        ("ResolvesWith|A:1|B:1", "unclear"),
        ("ResolvesWithType|biolink:Protein|B:1", "unclear"),
        ("ResolvesWithType|biolink:Gene|B:1", "fail"),
    ],
)
def test_a_result_that_depends_on_which_of_two_cliques_nodenorm_used_is_unclear(assertion, expected):
    cliques = [
        {"type": "biolink:Drug", "identifiers": [{"i": "A:1"}, {"i": "B:1"}]},
        {"type": "biolink:Protein", "identifiers": [{"i": "B:1"}]},
    ]
    build = BuildNodeNorm(
        {"release": "2022dec2", "looked_for": ["A:1", "B:1"], "cliques": cliques, "conflations": {}, "ancestors": {}}
    )
    runner = review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22", builds={"2022dec2": build})
    assert runner.run(_claim(assertion), "2022dec2") == expected


def test_a_restored_build_names_what_the_live_releases_have_lost():
    builds = {"2022dec2": _build_of("2022dec2", "A:1", "Z:1")}
    runner = review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22", builds=builds)
    releases = ["2022dec2", *RELEASES]
    assert runner.label(_claim("ResolvesWith|A:1|Z:1"), releases) == "A:1 = own; Z:1 = gone since"
    assert runner.label(_claim("Resolves|Q:1"), releases) == "Q:1 = (not found)"


def test_a_service_that_is_down_is_an_error_not_a_failure():
    runner = review_drafts.Runner(_Nodes(fail=True), nameres=None, nameres_release="2026jul22")
    assert runner.run(_claim("Resolves|A:1"), "2026jul22") == "error"
    assert len(runner.errors) == 1


def test_labels_are_the_identifiers_own_or_say_whose_they_are():
    runner = review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22")
    assert runner.label(_claim("ResolvesWith|A:1|C:1"), RELEASES) == "A:1 = own; C:1 = (not found)"
    assert runner.label(_claim("Resolves|B:1"), RELEASES) == "B:1 = (in a clique called best)"


def test_build_cleans_google_links_and_reports_other_domains(monkeypatch, tmp_path, capsys):
    link = "https://docs.google.com/spreadsheets/d/FAKE_ID"
    item = _item(report=f"See {link} and https://example.org/x") | {
        "draft": {"text": f"{{{{BabelTest|HasLabel|A:1|{link}}}}}"}
    }
    draft = tmp_path / "opus.json"
    draft.write_text(json.dumps({"items": [item]}))
    runner = review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22")
    monkeypatch.setattr(review_drafts, "connect", lambda *args: (runner, RELEASES))
    monkeypatch.setattr(
        review_drafts, "issue_facts", lambda items, releases: {item["url"]: NOT_ASKED | {"filed": "2020-03-26"}}
    )
    review, reports = tmp_path / "review.csv", tmp_path / "reports.md"
    arguments = ["build", "--draft", f"opus={draft}", "--review", str(review), "--reports", str(reports)]
    assert review_drafts.main(arguments) == 0
    printed = capsys.readouterr()
    everything = review.read_text() + reports.read_text() + printed.out + printed.err
    assert "FAKE_ID" not in everything and "GOOGLE-LINK-REMOVED" in reports.read_text()
    assert "links to example.org" in printed.err
    # A verdict typed into the file is still there after another build.
    rows = list(csv.DictReader(review.open()))
    rows[0]["follows_from_report"] = "yes"
    write_review(review, rows)
    assert review_drafts.main(arguments) == 0
    assert [r["follows_from_report"] for r in csv.DictReader(review.open())][0] == "yes"


def test_a_restored_build_is_extracted_and_becomes_a_column(monkeypatch, tmp_path, capsys):
    item = _item(reference="ResolvesWith|A:1|Z:1") | {"draft": {"text": "{{BabelTest|Resolves|Q:1}}"}}
    draft, review, extracted = tmp_path / "opus.json", tmp_path / "review.csv", tmp_path / "2022dec2.json"
    draft.write_text(json.dumps({"items": [item]}))
    monkeypatch.setattr(
        review_drafts,
        "connect",
        lambda *args: (review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22"), RELEASES),
    )
    monkeypatch.setattr(
        review_drafts, "issue_facts", lambda items, releases: {item["url"]: NOT_ASKED | {"filed": "2020-03-26"}}
    )
    monkeypatch.setattr(review_drafts, "biolink_model", lambda *args: ("v1.2.3", {"classes": {"drug": None}}))
    build = ["build", "--draft", f"opus={draft}", "--review", str(review), "--reports", str(tmp_path / "reports.md")]
    assert review_drafts.main(build) == 0

    for directory in ("compendia", "conflation"):
        (tmp_path / "old" / directory).mkdir(parents=True)
    clique = {"type": "biolink:Drug", "identifiers": [{"i": "A:1"}, {"i": "Z:1", "l": "gone since"}]}
    (tmp_path / "old/compendia/Drug.txt").write_text(json.dumps(clique))
    (tmp_path / "old/conflation/GeneProtein.txt").write_text("")
    command = ["extract", "--build", str(tmp_path / "old"), "--release", "2022dec2", "--review", str(review)]
    assert review_drafts.main([*command, "--out", str(extracted)]) == 0
    saved = json.loads(extracted.read_text())
    assert saved["release"] == "2022dec2" and saved["biolink_model"] == "v1.2.3"
    assert saved["looked_for"] == ["A:1", "Q:1", "Z:1"]
    assert "Q:1" in capsys.readouterr().out  # what the build has no clique for

    assert review_drafts.main([*build, "--extract", str(extracted)]) == 0
    rows = _by_assertion(csv.DictReader(review.open()))
    assert [c for c in rows["Resolves|Q:1"] if c.startswith("result_")] == [
        "result_2022dec2",
        "result_2025sep1",
        "result_2026jul22",
    ]
    assert rows["ResolvesWith|A:1|Z:1"]["result_2022dec2"] == "pass"
    assert rows["ResolvesWith|A:1|Z:1"]["result_2026jul22"] == "fail"
    assert rows["Resolves|Q:1"]["result_2022dec2"] == "fail"


@pytest.mark.parametrize("release", ["2022dec2/../x", "latest", "2022feb30"])
def test_an_extract_must_name_a_release(tmp_path, release):
    review = tmp_path / "review.csv"
    write_review(review, _build(*_drafts(opus=[])))
    with pytest.raises(SystemExit, match="not a Babel release"):
        review_drafts.main(
            ["extract", "--build", str(tmp_path), "--release", release, "--review", str(review), "--out", "x.json"]
        )


def test_drafts_of_different_assertions_are_refused(tmp_path):
    for name, reference in (("opus", "Resolves|A:1"), ("sonnet", "Resolves|A:2")):
        (tmp_path / name).write_text(json.dumps({"items": [_item(reference=reference) | {"draft": {"text": "NONE"}}]}))
    with pytest.raises(SystemExit, match="--rescore"):
        review_drafts.load_drafts({name: tmp_path / name for name in ("opus", "sonnet")})
