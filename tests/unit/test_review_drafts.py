"""Unit tests for the tool that lists drafted assertions one statement at a time for a person to judge.
No network: the services and GitHub are stand-ins, and every issue is made up."""

import csv
import json
import subprocess

import pytest

from babel_validation.assertions import ASSERTION_HANDLERS
from babel_validation.services.nodenorm import CachedNodeNorm, ReleaseNodeNorm
from babel_validation.tools import review_drafts
from babel_validation.tools.babel_build import BuildNodeNorm
from babel_validation.tools.claims import claims, parse
from babel_validation.tools.review_drafts import (
    STATEMENT,
    build_rows,
    edits,
    fix_in_build,
    implied,
    issue_state,
    read_review,
    report_section,
    score,
    statement,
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


def _build(items, drafts, earlier=(), results=None, describe=None):
    return build_rows(
        items,
        drafts,
        list(earlier),
        RELEASES,
        run=results or (lambda claim, release: "pass"),
        describe=describe or (lambda curie: "(no name)"),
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
    rows = _by_assertion(_build(items, drafts, [added], describe=lambda curie: '"nine"'))
    assert rows[typed][STATEMENT] == 'Resolves A:9 "nine"'
    assert rows[typed]["opus"] == "implied"
    assert rows[typed]["maintainer"] == ""
    assert rows[typed]["result_2026jul22"] == "pass"


def test_an_added_row_that_is_not_an_assertion_is_kept_without_results():
    items, drafts = _drafts(opus=[])
    added = dict.fromkeys(_build(items, drafts)[0], "") | {"issue": "Babel#406", "assertion": "=both should merge"}
    [_, row] = _build(items, drafts, [added])
    assert (row[STATEMENT], row["assertion"]) == ("=both should merge", "")
    assert (row["opus"], row["result_2025sep1"]) == ("", "n/a")


@pytest.mark.parametrize(
    "statement_typed, assertion_typed, expected",
    [
        ("Resolves|A:9", "", ('Resolves A:9 "nine"', "Resolves|A:9")),
        ("", "Resolves|A:9", ('Resolves A:9 "nine"', "Resolves|A:9")),
        ("both should merge", "", ("both should merge", "")),
        ("both should merge", "Resolves A:9", ("both should merge", "Resolves A:9")),
    ],
)
def test_an_assertion_can_be_added_in_either_column(tmp_path, statement_typed, assertion_typed, expected):
    items, drafts = _drafts(opus=[])
    rows = _build(items, drafts)
    typed = {"issue": "Babel#406", STATEMENT: statement_typed, "assertion": assertion_typed}
    path = tmp_path / "review.csv"
    write_review(path, [*rows, dict.fromkeys(rows[0], "") | typed])
    for _ in range(2):  # a rebuilt file can be rebuilt
        rebuilt = _build(items, drafts, read_review(path), describe=lambda curie: '"nine"')
        assert (rebuilt[1][STATEMENT], rebuilt[1]["assertion"]) == expected
        write_review(path, rebuilt)


def test_a_verdict_survives_a_change_of_name(tmp_path):
    items, drafts = _drafts(opus=[])
    rows = _build(items, drafts, describe=lambda curie: '"old name"')
    rows[0]["follows_from_report"] = "yes"
    write_review(tmp_path / "review.csv", rows)
    [row] = _build(items, drafts, read_review(tmp_path / "review.csv"), describe=lambda curie: '"new name"')
    assert row["follows_from_report"] == "yes" and "new name" in row[STATEMENT]


def test_a_review_from_before_it_had_statements_can_be_read(tmp_path):
    path = tmp_path / "review.csv"
    path.write_text(
        "issue,url,assertion,labels,follows_from_report,notes,maintainer,opus,result_2025sep1,issue_state,fix_in_build\n"
        "Babel#406,u,ResolvesWith|A:1|A:2|conflations=DrugChemical+GeneProtein,A:1 = x,yes,as reported,yes,,pass,open,\n"
    )
    assert list(score(read_review(path))["writers"]) == ["maintainer", "opus"]
    [row] = _build(*_drafts(opus=[]), read_review(path))
    assert (row["follows_from_report"], row["notes"]) == ("yes", "as reported")
    assert list(row) == [
        *("issue", "url", STATEMENT, "follows_from_report", "notes", "not_in_original_report", "maintainer", "opus"),
        *("result_2025sep1", "result_2026jul22", "issue_state", "fix_in_build", "assertion"),
    ]


@pytest.mark.parametrize(
    "assertion, expected",
    [
        ("DoesNotResolve|A:1", 'DoesNotResolve A:1 "one"'),
        ("ResolvesWith|A:2|A:1", 'ResolvesWith A:1 "one", A:2 (no name)'),
        ("ResolvesWith|A:1|A:2|conflations=none", 'ResolvesWith (no conflation) A:1 "one", A:2 (no name)'),
        ("Resolves|A:1|conflations=GeneProtein", 'Resolves (GeneProtein only) A:1 "one"'),
        ("Resolves|A:1|conflations=DrugChemical+GeneProtein", 'Resolves A:1 "one"'),
        ("ResolvesWithType|biolink:Drug|A:1", 'ResolvesWithType A:1 "one" is a biolink:Drug'),
        # Not Babel's name, which would look like part of what is claimed.
        ("HasLabel|A:1|uno", 'HasLabel A:1 is labelled "uno"'),
        ("SearchByName|uno|A:1", 'SearchByName "uno" finds A:1 "one"'),
        ("ShouldNotHaveSynonym|A:1|uno", 'ShouldNotHaveSynonym A:1 "one" does not have the synonym "uno"'),
    ],
)
def test_a_statement_can_be_read(assertion, expected):
    assert statement(_claim(assertion), {"A:1": '"one"', "A:2": "(no name)"}.get) == expected


@pytest.mark.parametrize(
    "report, missing",
    [
        ("umls:c0650607 and CHEBI:77", ""),
        ("[Basal insulin](https://example.org/concept/C0650607), https://example.org/?curie=CHEBI%3A77", ""),
        ("C06506071 and CHEBI:777", "CHEBI:77, UMLS:C0650607"),
        ("C0650607, and 77 other things", "CHEBI:77"),  # too short to be anything's identifier
        ("subject.umls:C0650607 CHEBI:77", ""),
    ],
)
def test_a_row_lists_the_identifiers_that_the_report_does_not_mention(report, missing):
    items, drafts = _drafts([_item(reference="ResolvesWith|UMLS:C0650607|CHEBI:77", report=report)])
    [row] = _build(items, drafts)
    assert row["not_in_original_report"] == missing


@pytest.mark.parametrize(
    "report, mentioned",
    [("see /gene/110357", True), ("see HP:110357", False), ("see 1103570", False), ("NCBIGene_110357", True)],
)
def test_a_number_is_an_identifier_only_when_it_stands_alone(report, mentioned):
    items, drafts = _drafts([_item(reference="Resolves|NCBIGene:110357", report=report)])
    [row] = _build(items, drafts)
    assert (row["not_in_original_report"] == "") is mentioned


def test_a_report_section_lists_the_identifiers_that_no_statement_uses():
    report = "a:1 is not GO:0060586 or C0000009, but subject.umls:C0000001 has rdf:datatype. http://example.org:80/x"
    item = _item(report=report, reference="ResolvesWith|A:1|UMLS:C0000001")
    section = report_section(item, "2020-03-26", _build(*_drafts([item])))
    [line] = [line for line in section.splitlines() if "no statement uses" in line]
    assert line.endswith(": `GO:0060586`, `UMLS:C0000009`")
    used = _item()
    assert "no statement uses" not in report_section(used, "2020-03-26", _build(*_drafts([used])))


def test_an_added_row_for_an_unknown_issue_is_an_error():
    items, drafts = _drafts(opus=[])
    added = dict.fromkeys(_build(items, drafts)[0], "") | {"issue": "Babel#407", "assertion": "Resolves|A:1"}
    with pytest.raises(SystemExit, match="Babel#407"):
        _build(items, drafts, [added])


def test_a_generated_cell_cannot_run_as_a_formula_or_hide_a_character():
    items, drafts = _drafts(opus=[])
    states = {items[0]["url"]: {"issue_state": "=HYPERLINK(1)", "fix_in_build": ""}}
    [row] = build_rows(items, drafts, [], RELEASES, lambda *a: "pass", lambda curie: '"a\u202e"', states)
    assert row["issue_state"] == "'=HYPERLINK(1)"
    assert row[STATEMENT] == 'ResolvesWith A:1 "a\\u202e", A:2 "a\\u202e"'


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
    section = report_section(item, "2020-03-26", [{STATEMENT: "Resolves A:1", "assertion": "Resolves|A:1"}])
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


def _reviewed(change=None):
    """A review of three rows, one of them judged, and a copy with a verdict added and `change` made to it."""
    items, drafts = _drafts(opus=["Resolves|A:1", "Resolves|A:2"])
    before = _build(items, drafts)
    before[0] |= {"follows_from_report": "yes", "notes": "as reported"}
    after = [dict(row) for row in before]
    after[1]["follows_from_report"] = "no"
    after = (change and change(after)) or after
    return edits(before, after)


def test_reviewing_changes_nothing_that_it_should_not():
    found = _reviewed()
    assert found == {"new": 1, "answers": [], "added": [], "problems": []}
    assert _reviewed(lambda rows: rows[::-1]) == found  # sorted by the reviewer
    assert _reviewed(lambda rows: [dict(reversed(row.items())) for row in rows]) == found  # or columns moved


@pytest.mark.parametrize(
    "column", ["url", STATEMENT, "opus", "result_2026jul22", "assertion", "issue", "not_in_original_report"]
)
def test_a_change_to_any_other_column_is_a_problem(column):
    found = _reviewed(lambda rows: rows[2].update({column: "x\x1b"}))
    [problem] = found["problems"]
    assert column in problem and "Resolves|A:2" in problem and "'x\\x1b'" in problem
    assert found["added"] == [] and found["new"] == 1


def test_a_row_that_is_gone_added_or_repeated_is_reported():
    assert "Resolves|A:2" in _reviewed(lambda rows: rows[:2])["problems"][0]
    assert "2 rows" in _reviewed(lambda rows: [*rows, rows[2]])["problems"][0]
    added = {
        "issue": "Babel#406",
        STATEMENT: "Resolves|A:9",
        "assertion": "",
        "notes": "",
        "follows_from_report": "yes",
    }
    found = _reviewed(lambda rows: [*rows, dict.fromkeys(rows[0], "") | added])
    assert found["problems"] == [] and len(found["added"]) == 1 and "Resolves|A:9" in found["added"][0]


def test_a_column_that_is_gone_is_one_problem():
    found = _reviewed(lambda rows: [{c: v for c, v in row.items() if c != "opus"} for row in rows])
    assert len(found["problems"]) == 1 and "'opus'" in found["problems"][0]


def test_a_copy_that_was_open_when_a_column_was_renamed_can_still_be_used(tmp_path):
    path = tmp_path / "review.csv"
    rows = _build(*_drafts(opus=["Resolves|A:9"]))
    assert any(row["not_in_original_report"] for row in rows)
    write_review(path, rows)
    old = path.read_bytes().replace(b"not_in_original_report", b"not_in_report")
    assert old != path.read_bytes()
    for committed, exported in ((path.read_bytes(), old), (old, path.read_bytes())):
        found = edits(review_drafts._review_in(committed, "x"), review_drafts._review_in(exported, "x"))
        assert found == {"new": 0, "answers": [], "added": [], "problems": []}
    path.write_bytes(old)
    assert list(score(read_review(path))["writers"]) == ["maintainer", "opus"]
    assert _build(*_drafts(opus=["Resolves|A:9"]), read_review(path)) == rows


def test_an_answer_that_was_already_there_and_changed_is_listed():
    found = _reviewed(lambda rows: rows[0].update({"follows_from_report": "", "notes": "as"}))
    assert found["problems"] == [] and found["new"] == 1
    [verdict, notes] = found["answers"]
    assert "'yes'" in verdict and "''" in verdict and "'as reported'" in notes


def test_a_verdict_can_say_that_the_support_is_not_in_the_original_report(tmp_path):
    """Whoever sees only the original report could not have found it there, but it is not wrong either."""
    path = tmp_path / "review.csv"
    write_review(
        path,
        _scored([("Babel#1", "Yes, from comment ", "yes", ""), ("Babel#1", "Opposite, might be right", "yes", "")]),
    )
    assert [row["follows_from_report"] for row in read_review(path)] == [
        "yes, from comment",
        "opposite, might be right",
    ]
    path.write_text(path.read_text().replace("Opposite, might", "Opposite, may"))
    with pytest.raises(SystemExit, match="opposite, may be right"):
        read_review(path)


def test_only_support_in_the_original_report_makes_a_statement_usable():
    rows = _scored(
        [
            ("Babel#1", "yes", "", "yes"),
            ("Babel#1", "yes, from comment", "yes", "yes"),
            ("Babel#1", "yes for full text, but not the original report", "yes", ""),
            ("Babel#1", "opposite, might be right", "yes", ""),
            ("Babel#1", "no", "", "yes"),
            ("Babel#1", "unsure", "", "yes"),
            ("Babel#1", "", "", "yes"),
        ]
    )
    result = score(rows)
    assert (result["judged"], result["unsure"], result["blank"]) == (5, 1, 1)
    opus, maintainer = result["writers"]["opus"], result["writers"]["maintainer"]
    assert (opus["usable"], opus["supported"], opus["complete"]) == ((1, 3), (2, 3), (1, 1))
    assert (maintainer["usable"], maintainer["supported"], maintainer["complete"]) == ((0, 3), (2, 3), (0, 1))
    assert opus["verdicts"] == {"yes": 1, "yes, from comment": 1, "no": 1, "unsure": 1, "": 1}


def test_scores_are_also_shown_without_the_rows_that_a_rule_marked(tmp_path, capsys):
    rows = _scored([("Babel#1", "yes", "yes", "yes"), ("Babel#1", "yes", "", "yes"), ("Babel#1", "no", "", "yes")])
    rows[0]["notes"] = review_drafts.MARKED_BY_RULE
    path = tmp_path / "review.csv"
    write_review(path, rows)
    assert review_drafts.main(["score", str(path)]) == 0
    everything, one_by_one = capsys.readouterr().out.split("one by one")
    assert "2/3 = 67%" in everything and "1/2 = 50%" in one_by_one and "complete" not in one_by_one


def test_rows_that_say_less_than_another_row_are_counted():
    group, pair = "ResolvesWith|A:1|A:2|A:3", "ResolvesWith|A:1|A:2"
    strict = f"{pair}|conflations=none"  # not implied by the group, which holds with both conflations on
    rows = [
        {"issue": issue, "assertion": assertion, "follows_from_report": verdict, "notes": notes}
        for issue, assertion, verdict, notes in (
            ("Babel#1", group, "yes", ""),
            ("Babel#1", pair, "yes", ""),
            ("Babel#1", strict, "no", ""),
            ("Babel#1", "Resolves|A:1", "no", ""),
            ("Babel#1", "Resolves|A:2", "yes", review_drafts.MARKED_BY_RULE),
            ("Babel#1", "Resolves|A:3", "", ""),
            ("Babel#2", pair, "yes", ""),  # another issue's group does not cover it
            ("Babel#2", "", "yes", "plain English"),
        )
    ]
    assert review_drafts.redundancy(rows) == {
        "implied": 4,  # the pair, and each of its three identifiers resolving
        "left": 4,
        "left_ignoring_conflations": 3,
        "under_a_yes": {"yes": 1, "no": 1},
    }


def test_a_review_is_checked_against_the_last_commit(tmp_path, capsys):
    def git(*arguments):
        subprocess.run(["git", "-C", str(tmp_path), *arguments], check=True, capture_output=True)

    path = tmp_path / "docs" / "review.csv"
    rows = _build(*_drafts(opus=[]))
    write_review(path, rows)
    git("init")
    with pytest.raises(SystemExit, match="last commit"):
        review_drafts.main(["check", str(path)])
    git("add", ".")
    git("-c", "user.name=x", "-c", "user.email=x@example.org", "-c", "commit.gpgsign=false", "commit", "-m", "x")
    rows[0]["follows_from_report"] = "yes"
    write_review(path, rows)
    # As a spreadsheet application may save it.
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes().replace(b"\n", b"\r\n"))
    assert review_drafts.main(["check", str(path)]) == 0
    assert "1 new" in capsys.readouterr().out
    rows[0]["url"] = "https://example.org/"
    write_review(path, rows)
    assert review_drafts.main(["check", str(path)]) == 1
    assert "https://example.org/" in capsys.readouterr().out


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
    assert runner.describe("A:1", releases) == '"own"'
    assert runner.describe("Z:1", releases) == '"gone since"'


def test_a_service_that_is_down_is_an_error_not_a_failure():
    runner = review_drafts.Runner(_Nodes(fail=True), nameres=None, nameres_release="2026jul22")
    assert runner.run(_claim("Resolves|A:1"), "2026jul22") == "error"
    assert len(runner.errors) == 1


def test_a_name_is_the_identifiers_own_or_says_whose_it_is():
    runner = review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22")
    assert runner.describe("A:1", RELEASES) == '"own"'
    assert runner.describe("B:1", RELEASES) == '(no name; in the "best" clique)'
    assert runner.describe("C:1", RELEASES) == "(no name)"


@pytest.mark.parametrize(
    "label, expected",
    [
        ("CHEMBL1", "(no name)"),  # Babel repeats some identifiers as their own names
        ("x" * 90, f'"{"x" * 90}"'),
        ("x" * 91, f'"{"x" * 89}…"'),
    ],
)
def test_a_name_that_says_nothing_is_left_out_and_a_long_one_is_cut(label, expected):
    clique = {"type": "biolink:Drug", "identifiers": [{"i": "CHEMBL.COMPOUND:CHEMBL1", "l": label}]}
    build = BuildNodeNorm(
        _build_of("2022dec2").__dict__
        | {"looked_for": ["CHEMBL.COMPOUND:CHEMBL1"], "cliques": [clique], "conflations": {}}
    )
    runner = review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22", builds={"2022dec2": build})
    assert runner.describe("CHEMBL.COMPOUND:CHEMBL1", ["2022dec2"]) == expected


def test_babels_own_name_comes_before_one_from_its_downloads_and_a_cliques_after():
    names = {"looked_for": ["A:1", "B:1", "C:1"], "names": {c: {"name": "found"} for c in ("a:1", "B:1", "C:1")}}
    runner = review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22", names=names)
    assert [runner.describe(curie, RELEASES) for curie in ("A:1", "B:1", "c:1")] == ['"own"', '"found"', '"found"']
    assert runner.names_not_looked_for == set()
    assert runner.describe("D:1", RELEASES) == "(no name)"
    assert runner.names_not_looked_for == {"D:1"}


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


def test_names_are_saved_and_shown_in_both_files(monkeypatch, tmp_path, capsys):
    item = _item(reference="ResolvesWith|A:1|DOID:1|UMLS:C0000001|UMLS:C0000002", report="DOID:1, C0000002 Fall") | {
        "draft": {"text": "NONE"}
    }
    draft, review, reports, names = (tmp_path / name for name in ("o.json", "review.csv", "reports.md", "names.json"))
    draft.write_text(json.dumps({"items": [item]}))
    monkeypatch.setattr(
        review_drafts,
        "connect",
        lambda *args: (review_drafts.Runner(_Nodes(), nameres=None, nameres_release="2026jul22"), RELEASES),
    )
    monkeypatch.setattr(
        review_drafts, "issue_facts", lambda items, releases: {item["url"]: NOT_ASKED | {"filed": "2020-03-26"}}
    )
    build = ["build", "--draft", f"opus={draft}", "--review", str(review), "--reports", str(reports)]
    assert review_drafts.main(build) == 0
    licensed = "".join(f"C000000{n}|ENG|P|L|PF|S|Y|A||||MDR|PT|7|Fall|3|N||\n" for n in (1, 2))
    for name, text in (("DOID/labels", "DOID:1\tegg allergy\n"), ("common/ubergraph/labels", ""), ("UMLS/MRCONSO.RRF", licensed)):  # fmt: skip
        (tmp_path / "downloads" / name).parent.mkdir(parents=True)
        (tmp_path / "downloads" / name).write_text(text)
    command = ["names", "--downloads", str(tmp_path / "downloads"), "--review", str(review), "--draft", str(draft)]
    assert review_drafts.main([*command, "--out", str(names)]) == 0
    assert "'A:1'" in capsys.readouterr().out  # what the downloads have no name for
    assert review_drafts.main([*build, "--names", str(names)]) == 0
    [row] = csv.DictReader(review.open())
    # The name of C0000001 is under licence, and only for C0000002 does the report give it.
    assert row[STATEMENT] == (
        'ResolvesWith A:1 "own", DOID:1 "egg allergy", UMLS:C0000001 (no name), UMLS:C0000002 "Fall"'
    )
    assert row["not_in_original_report"] == "A:1, UMLS:C0000001"
    assert row[STATEMENT] in reports.read_text()


@pytest.mark.parametrize("release", ["2022dec2/../x", "latest", "2022feb30"])
def test_an_extract_must_name_a_release(tmp_path, release):
    review = tmp_path / "review.csv"
    write_review(review, _build(*_drafts(opus=[])))
    with pytest.raises(SystemExit, match="not a Babel release"):
        review_drafts.main(
            ["extract", "--build", str(tmp_path), "--release", release, "--review", str(review), "--out", "x.json"]
        )


def _commands_that_write(tmp_path):
    """The arguments of each command that writes at its end, with every output path usable."""
    draft, review = tmp_path / "opus.json", tmp_path / "review.csv"
    draft.write_text(json.dumps({"items": [_item() | {"draft": {"text": "NONE"}}]}))
    write_review(review, _build(*_drafts(opus=[])))
    read, out = ["--review", str(review)], ["--out", str(tmp_path / "out.json")]
    return {
        "build": ["build", "--draft", f"opus={draft}", *read, "--reports", str(tmp_path / "reports.md")],
        "names": ["names", "--downloads", str(tmp_path), "--draft", str(draft), *read, *out],
        "extract": ["extract", "--build", str(tmp_path), "--release", "2022dec2", *read, *out],
    }


def _refuse_to_start(monkeypatch):
    def slow(*args):
        raise AssertionError("the slow part was started")

    for name in ("connect", "find_names", "biolink_model", "extract"):
        monkeypatch.setattr(review_drafts, name, slow)


@pytest.mark.parametrize("unusable", ["a-directory", "a-file/output"])
@pytest.mark.parametrize(
    "command, option", [("build", "--review"), ("build", "--reports"), ("names", "--out"), ("extract", "--out")]
)
def test_an_unusable_output_path_is_refused_before_the_slow_part(tmp_path, monkeypatch, command, option, unusable):
    arguments = _commands_that_write(tmp_path)[command]
    (tmp_path / "a-directory").mkdir()
    (tmp_path / "a-file").write_text("")
    arguments[arguments.index(option) + 1] = str(tmp_path / unusable)
    _refuse_to_start(monkeypatch)
    with pytest.raises(SystemExit, match=f"Cannot write {option}: "):
        review_drafts.main(arguments)


@pytest.mark.parametrize("command", ["build", "names", "extract"])
def test_a_malformed_sheet_id_is_refused_before_the_slow_part(tmp_path, monkeypatch, command):
    arguments = _commands_that_write(tmp_path)[command]
    monkeypatch.setenv("BABEL_VALIDATION_SHEET_ID", "https://example.org/not-an-id")
    _refuse_to_start(monkeypatch)
    with pytest.raises(RuntimeError, match="BABEL_VALIDATION_SHEET_ID does not look like"):
        review_drafts.main(arguments)


def test_drafts_of_different_assertions_are_refused(tmp_path):
    for name, reference in (("opus", "Resolves|A:1"), ("sonnet", "Resolves|A:2")):
        (tmp_path / name).write_text(json.dumps({"items": [_item(reference=reference) | {"draft": {"text": "NONE"}}]}))
    with pytest.raises(SystemExit, match="--rescore"):
        review_drafts.load_drafts({name: tmp_path / name for name in ("opus", "sonnet")})
