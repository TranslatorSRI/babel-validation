"""Offline tests for the report-triage tool: no GitHub, no services, no real triage repository.

Every issue here is made up. Nothing from a real upstream tracker belongs in this file: the
tracker the tool is used with is private, and this repository is not.
"""

import json
import multiprocessing
import subprocess

import pytest
import yaml

from babel_validation.tools import feedback_triage
from babel_validation.tools.feedback_triage import (
    claim,
    classify,
    component_refs,
    entry_status,
    explorer_link,
    load_entry,
    next_unclaimed,
    parse_config,
    render_index,
)

pytestmark = pytest.mark.unit

COMPONENTS = {"example/widgets": "example/widgets", "old-org/widgets": "example/widgets"}
ME = "maintainer"


def comment(login, when, body="ok"):
    return {"author": {"login": login}, "createdAt": when, "body": body}


def issue(number=7, comments=(), body="It is broken", updated="2026-01-05T00:00:00Z"):
    return {
        "number": number,
        "title": f"Report {number}",
        "body": body,
        "comments": list(comments),
        "createdAt": "2026-01-01T00:00:00Z",
        "updatedAt": updated,
        "url": f"https://github.com/example/reports/issues/{number}",
        "author": {"login": "reporter"},
        "labels": [],
    }


class TestComponentRefs:
    def test_finds_urls_and_short_references(self):
        text = "See https://github.com/example/widgets/issues/12 and example/widgets#34, also example/widgets/pull/5."
        assert component_refs(text, COMPONENTS) == ["example/widgets#5", "example/widgets#12", "example/widgets#34"]

    def test_follows_a_renamed_repository_and_ignores_case(self):
        assert component_refs("Old-Org/Widgets#3", COMPONENTS) == ["example/widgets#3"]

    def test_ignores_other_repositories_and_bare_numbers(self):
        assert component_refs("#12, other/repo#4, https://github.com/other/repo/issues/9", COMPONENTS) == []

    def test_a_long_run_of_word_characters_is_fast(self):
        # Without the lookbehind every position in the run starts a match attempt that scans the
        # rest of it: quadratic, on text anyone who can file a report controls.
        assert component_refs("a" * 200_000 + " example/widgets#1", COMPONENTS) == ["example/widgets#1"]


class TestClassify:
    def classify(self, an_issue, linked=None):
        return classify(an_issue, me=ME, components=COMPONENTS, linked=linked or {}, agent_markers=["made by a robot"])

    def test_nobody_has_answered(self):
        result = self.classify(issue(comments=[comment("someone", "2026-01-02T00:00:00Z")]))
        assert result["state"] == "unanswered"
        assert result["agent_triaged"] is False

    def test_a_triage_agent_comment_is_noted_but_is_not_an_answer(self):
        result = self.classify(issue(comments=[comment("colleague", "2026-01-02T00:00:00Z", "NOTE: made by a robot")]))
        assert (result["state"], result["agent_triaged"]) == ("unanswered", True)

    def test_a_triage_agent_comment_from_my_own_account_is_still_not_an_answer(self):
        result = self.classify(issue(comments=[comment(ME, "2026-01-02T00:00:00Z", "NOTE: made by a robot")]))
        assert (result["state"], result["agent_triaged"]) == ("unanswered", True)

    def test_answered_and_linked_to_an_open_issue_is_waiting(self):
        an_issue = issue(comments=[comment(ME, "2026-01-02T00:00:00Z", "Tracked in example/widgets#12")])
        result = self.classify(an_issue, {"example/widgets#12": {"state": "open"}})
        assert (result["state"], result["refs"]) == ("waiting", ["example/widgets#12"])

    def test_every_linked_issue_closed(self):
        an_issue = issue(comments=[comment(ME, "2026-01-02T00:00:00Z", "example/widgets#12 example/widgets#13")])
        linked = {"example/widgets#12": {"state": "closed"}, "example/widgets#13": {"state": "closed"}}
        assert self.classify(an_issue, linked)["state"] == "all-linked-closed"

    def test_a_linked_issue_whose_state_is_unknown_is_not_closed(self):
        an_issue = issue(comments=[comment(ME, "2026-01-02T00:00:00Z", "example/widgets#12")])
        assert self.classify(an_issue, {})["state"] == "waiting"

    def test_someone_wrote_after_my_last_comment(self):
        an_issue = issue(
            comments=[
                comment(ME, "2026-01-02T00:00:00Z", "example/widgets#12"),
                comment("reporter", "2026-01-03T00:00:00Z", "still broken"),
            ]
        )
        result = self.classify(an_issue, {"example/widgets#12": {"state": "open"}})
        assert (result["state"], result["others_since_me"]) == ("follow-up", 1)

    def test_answered_without_a_link(self):
        assert self.classify(issue(comments=[comment(ME, "2026-01-02T00:00:00Z")]))["state"] == "answered-no-link"


class TestEntries:
    def drafted(self, **changes):
        entry = {
            "feedback": 7,
            "title": "Report 7",
            "state": "drafted",
            "owner": "wt@laptop",
            "claimed_at": "2026-01-04T00:00:00Z",
            "seen": "2026-01-05T00:00:00Z",
            "verdict": "babel",
            "summary": "Two identifiers that should be one.",
        }
        entry.update(changes)
        return entry

    def write(self, tmp_path, entry, number=7, reply="Thanks, tracked.\n"):
        (tmp_path / "queue").mkdir(exist_ok=True)
        (tmp_path / "queue" / f"{number}.yaml").write_text(yaml.safe_dump(entry))
        if reply is not None:
            (tmp_path / "queue" / f"{number}.reply.md").write_text(reply)
        return tmp_path / "queue" / f"{number}.yaml"

    def test_loads_a_drafted_entry(self, tmp_path):
        assert load_entry(self.write(tmp_path, self.drafted()))["verdict"] == "babel"

    @pytest.mark.parametrize(
        "changes, message",
        [
            ({"feedback": 8}, "names issue 8"),
            ({"surprise": 1}, "unknown key"),
            ({"verdict": "maybe"}, "verdict"),
            ({"seen": "yesterday"}, "seen"),
            ({"summary": "TODO"}, "summary"),
            ({"state": "done"}, "state"),
        ],
    )
    def test_rejects_an_entry_that_cannot_be_trusted(self, tmp_path, changes, message):
        with pytest.raises(ValueError, match=message):
            load_entry(self.write(tmp_path, self.drafted(**changes)))

    def test_a_drafted_entry_needs_its_reply_file(self, tmp_path):
        with pytest.raises(ValueError, match="reply"):
            load_entry(self.write(tmp_path, self.drafted(), reply=None))

    def test_a_verdict_that_needs_no_reply_may_omit_it(self, tmp_path):
        entry = load_entry(self.write(tmp_path, self.drafted(verdict="needs-you"), reply=None))
        assert entry["verdict"] == "needs-you"

    def test_a_claim_needs_nothing_else(self, tmp_path):
        claimed = {
            "feedback": 7,
            "title": "Report 7",
            "state": "claimed",
            "owner": "a",
            "claimed_at": "2026-01-04T00:00:00Z",
        }
        assert load_entry(self.write(tmp_path, claimed, reply=None))["state"] == "claimed"

    def test_status_follows_the_upstream_issue(self):
        entry = self.drafted()
        assert entry_status(entry, issue(), ME) == "drafted"
        assert entry_status(entry, issue(updated="2026-01-06T00:00:00Z"), ME) == "stale"
        posted = issue(updated="2026-01-06T00:00:00Z", comments=[comment(ME, "2026-01-06T00:00:00Z")])
        assert entry_status(entry, posted, ME) == "posted"
        assert entry_status(entry, None, ME) == "gone"

    def test_my_comment_from_before_the_draft_does_not_count_as_posting_it(self):
        earlier = issue(comments=[comment(ME, "2026-01-02T00:00:00Z")])
        assert entry_status(self.drafted(), earlier, ME) == "drafted"

    def test_index_lists_each_entry_and_escapes_what_the_reporter_wrote(self):
        entry = self.drafted(
            title="Broken | badly\x1b[31m",
            babel_issues=[{"issue": "example/widgets#12", "filed_by": "agent"}],
            evidence=[{"explorer": "https://example.org/x#curie=A%3A1", "observed": "ci splits them"}],
        )
        text = render_index([(entry, "stale")], upstream="example/reports")
        assert "https://github.com/example/reports/issues/7" in text
        assert "example/widgets#12" in text and "queue/7.reply.md" in text
        assert "stale" in text
        assert "\x1b" not in text and "Broken \\| badly" in text


class TestClaims:
    def test_a_claim_is_exclusive(self, tmp_path):
        first = claim(tmp_path, 7, "Report 7", owner="one@laptop", now="2026-01-04T00:00:00Z")
        assert first is None
        assert claim(tmp_path, 7, "Report 7", owner="two@laptop", now="2026-01-04T00:01:00Z") == "one@laptop"
        assert yaml.safe_load((tmp_path / "queue" / "7.yaml").read_text())["owner"] == "one@laptop"

    def test_two_processes_claiming_at_once_get_one_winner(self, tmp_path):
        with multiprocessing.get_context("spawn").Pool(6) as pool:
            results = pool.starmap(
                claim, [(tmp_path, 7, "Report 7", f"session{i}@laptop", "2026-01-04T00:00:00Z") for i in range(6)]
            )
        assert results.count(None) == 1

    def rows(self):
        return [
            {"number": 3, "state": "waiting", "title": "c"},
            {"number": 2, "state": "unanswered", "title": "b"},
            {"number": 1, "state": "unanswered", "title": "a"},
        ]

    def test_next_prefers_reports_nobody_has_answered_and_skips_claimed_ones(self, tmp_path):
        assert next_unclaimed(self.rows(), tmp_path)["number"] == 2
        claim(tmp_path, 2, "b", owner="one@laptop", now="2026-01-04T00:00:00Z")
        assert next_unclaimed(self.rows(), tmp_path)["number"] == 1
        assert next_unclaimed(self.rows(), tmp_path, state="waiting")["number"] == 3
        assert next_unclaimed(self.rows(), tmp_path, state="all-linked-closed") is None


class TestConfig:
    def test_reads_the_triage_repository_config(self):
        config = parse_config(
            "upstream: example/reports\nlabels: [bug]\nassignee: maintainer\n"
            "components: [example/widgets]\naliases: {old-org/widgets: example/widgets}\n"
        )
        assert config["upstream"] == "example/reports"
        assert config["components"] == COMPONENTS
        assert config["drafted_cap"] == 10

    @pytest.mark.parametrize(
        "text, message",
        [
            ("labels: [bug]\ncomponents: [example/widgets]\n", "upstream"),
            ("upstream: example/reports\ncomponents: [example/widgets]\n", "labels or an assignee"),
            ("upstream: not a repo\nlabels: [bug]\ncomponents: [example/widgets]\n", "owner/name"),
            ("upstream: example/reports\nlabels: [bug]\ncomponents: [example/widgets]\nextra: 1\n", "unknown key"),
        ],
    )
    def test_rejects_a_config_it_cannot_use(self, text, message):
        with pytest.raises(ValueError, match=message):
            parse_config(text)


class TestExplorerLinks:
    def test_nodenorm_link_keeps_state_in_the_fragment(self):
        link = explorer_link("nodenorm", ["CHEBI:1", "UMLS:C1&x"], targets=["ci", "prod"])
        assert link == (
            "https://translatorsri.github.io/babel-explorer/nodenorm/#curie=CHEBI%3A1&curie=UMLS%3AC1%26x&target=ci&target=prod"
        )

    def test_nameres_and_autocomplete_links(self):
        assert explorer_link("nameres", ["aspirin [[CHEBI:15365]]"], targets=["ci"]).endswith(
            "/nameres/#term=aspirin+%5B%5BCHEBI%3A15365%5D%5D&target=ci"
        )
        link = explorer_link("autocomplete", ["claud"], targets=["ci"], expected=["NCBIGene:1"], preset="gene")
        assert link.endswith("/autocomplete/#q=claud&preset=gene&target=ci&expected=NCBIGene%3A1")

    def test_rejects_an_unknown_page_and_an_empty_query(self):
        with pytest.raises(ValueError):
            explorer_link("elsewhere", ["x"], targets=["ci"])
        with pytest.raises(ValueError):
            explorer_link("nodenorm", [], targets=["ci"])


class TestTriageDirectory:
    def test_found_from_a_worktree_through_the_shared_git_directory(self, tmp_path, monkeypatch):
        main = tmp_path / "main"
        main.mkdir()
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
        subprocess.run([*git, "init", "-q", str(main)], check=True)
        subprocess.run([*git, "-C", str(main), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        subprocess.run([*git, "-C", str(main), "worktree", "add", "-q", str(tmp_path / "wt")], check=True)
        monkeypatch.delenv("BABEL_TRIAGE_DIR", raising=False)
        found = feedback_triage.find_triage_dir(None, cwd=tmp_path / "wt")
        assert found.resolve() == (main / "data" / "babel-triage").resolve()

    def test_an_argument_or_the_environment_wins(self, tmp_path, monkeypatch):
        monkeypatch.setenv("BABEL_TRIAGE_DIR", str(tmp_path / "env"))
        assert feedback_triage.find_triage_dir(None, cwd=tmp_path) == tmp_path / "env"
        assert feedback_triage.find_triage_dir(str(tmp_path / "arg"), cwd=tmp_path) == tmp_path / "arg"


class TestTriageClone:
    """The tool's own Git operations, against a throwaway clone and a bare remote."""

    CONFIG = "upstream: example/reports\nlabels: [bug]\nassignee: maintainer\nme: maintainer\ncomponents: [example/widgets]\n"

    @pytest.fixture
    def clone(self, tmp_path):
        remote, clone = tmp_path / "remote.git", tmp_path / "clone"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(clone)], check=True)
        # A fixture repository's own settings, so its commits need no signing agent or identity.
        for key, value in [("user.name", "t"), ("user.email", "t@example.org"), ("commit.gpgsign", "false")]:
            subprocess.run(["git", "-C", str(clone), "config", key, value], check=True)
        subprocess.run(["git", "-C", str(clone), "remote", "add", "origin", str(remote)], check=True)
        (clone / "config.yaml").write_text(self.CONFIG)
        return clone

    def remote_head(self, clone):
        return subprocess.run(
            ["git", "-C", str(clone), "ls-remote", "--heads", "origin", "main"], capture_output=True, text=True
        ).stdout.split()[0]

    def test_commit_and_push_confirms_the_push_against_the_remote(self, clone):
        result = feedback_triage.commit_and_push(clone, "First")
        head = subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        assert result.startswith("committed; pushed") and self.remote_head(clone) == head.strip()
        assert feedback_triage.commit_and_push(clone, "Again").startswith("nothing to commit")

    def test_a_push_that_does_not_arrive_is_an_error_not_a_success(self, clone):
        subprocess.run(["git", "-C", str(clone), "remote", "set-url", "origin", str(clone / "nowhere.git")], check=True)
        with pytest.raises(RuntimeError):
            feedback_triage.commit_and_push(clone, "First")

    def test_claiming_from_the_command_line_commits_the_claim_and_refuses_a_second(self, clone, capsys):
        rows = [
            {"number": 7, "title": "Report 7", "url": "u", "state": "unanswered", "refs": [], "agent_triaged": False}
        ]
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": rows}))
        assert feedback_triage.main(["--dir", str(clone), "claim", "7", "--owner", "one@laptop"]) == 0
        assert "Claimed #7 for one@laptop" in capsys.readouterr().out
        assert self.remote_head(clone)
        with pytest.raises(SystemExit, match="already claimed by one@laptop"):
            feedback_triage.main(["--dir", str(clone), "claim", "7", "--owner", "two@laptop"])
        with pytest.raises(SystemExit, match="not in the last survey"):
            feedback_triage.main(["--dir", str(clone), "claim", "8", "--owner", "two@laptop"])

    def test_next_stops_at_the_review_cap(self, clone):
        (clone / "config.yaml").write_text(self.CONFIG + "drafted_cap: 1\n")
        rows = [
            {"number": 7, "title": "Report 7", "url": "u", "state": "unanswered", "refs": [], "agent_triaged": False}
        ]
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": rows}))
        TestEntries().write(clone, TestEntries().drafted(feedback=3), number=3)
        with pytest.raises(SystemExit, match="waiting for review"):
            feedback_triage.main(["--dir", str(clone), "next", "--owner", "one@laptop"])

    def test_survey_removes_a_posted_entry_and_keeps_a_stale_one(self, clone, monkeypatch):
        entries = TestEntries()
        entries.write(clone, entries.drafted(feedback=7), number=7)
        entries.write(clone, entries.drafted(feedback=8, title="Report 8"), number=8)
        posted = issue(
            7, updated="2026-01-06T00:00:00Z", comments=[comment(ME, "2026-01-06T00:00:00Z", "example/widgets#12")]
        )
        changed = issue(8, updated="2026-01-06T00:00:00Z", comments=[comment("reporter", "2026-01-06T00:00:00Z")])
        monkeypatch.setattr(feedback_triage, "fetch_reports", lambda config: [posted, changed])
        monkeypatch.setattr(
            feedback_triage, "fetch_linked", lambda refs, upstream: {r: {"state": "open"} for r in refs}
        )
        rows, messages = feedback_triage.survey(clone, parse_config(self.CONFIG))
        assert not (clone / "queue" / "7.yaml").exists() and not (clone / "queue" / "7.reply.md").exists()
        assert (clone / "queue" / "8.yaml").exists()
        assert messages == [
            "#7: reply posted, entry removed",
            "#8: stale; read the report again before using this entry",
        ]
        assert {row["number"]: row["state"] for row in rows} == {7: "waiting", 8: "unanswered"}
        assert "stale" in (clone / "README.md").read_text() and "## waiting (1)" in (clone / "survey.md").read_text()


class FakeNodeNorm:
    """Answers normalize_curies() from a table, as CachedNodeNorm would from the service."""

    def __init__(self, table):
        self.table = table

    def normalize_curies(self, curies, **params):
        return {curie: self.table.get(curie) for curie in curies}


class TestCheck:
    DRAFT = "```yaml\nbabel_tests:\n  ResolvesWithType:\n    - ['biolink:Disease', 'EXAMPLE:1']\n    - ['biolink:Disease', 'EXAMPLE:2']\n```\n"

    def services(self):
        table = {"EXAMPLE:1": {"type": ["biolink:Disease"]}, "EXAMPLE:2": {"type": ["biolink:Gene"]}}
        return {"ci": (FakeNodeNorm(table), None), "dev": (FakeNodeNorm({}), None)}

    def test_each_row_names_the_test_and_its_parameters(self):
        rows = feedback_triage.check_tests(self.DRAFT, self.services())
        assert [(target, test, status) for target, test, status, _message in rows] == [
            ("ci", "ResolvesWithType('biolink:Disease', 'EXAMPLE:1')", "pass"),
            ("ci", "ResolvesWithType('biolink:Disease', 'EXAMPLE:2')", "fail"),
            ("dev", "ResolvesWithType('biolink:Disease', 'EXAMPLE:1')", "fail"),
            ("dev", "ResolvesWithType('biolink:Disease', 'EXAMPLE:2')", "fail"),
        ]
        assert feedback_triage.check_summary(rows) == {"ci": {"pass": 1, "fail": 1}, "dev": {"fail": 2}}

    def test_a_placeholder_and_an_unknown_assertion_are_reported(self):
        marker = "{{BabelTest|" + "Needed}}\n{{BabelTest|" + "NoSuchAssertion|EXAMPLE:1}}\n"
        rows = feedback_triage.check_tests(marker, {"ci": (FakeNodeNorm({}), None)})
        statuses = {test: status for _target, test, status, _message in rows}
        assert statuses["Needed"] == "fail"
        assert statuses["NoSuchAssertion('EXAMPLE:1')"] == "unknown assertion"
