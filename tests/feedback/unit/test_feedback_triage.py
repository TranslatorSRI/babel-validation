"""Offline tests for the report-triage tool: no GitHub, no services, no real triage repository.

Every issue here is made up. Nothing from a real upstream tracker belongs in this file: the
tracker the tool is used with is private, and this repository is not.
"""

import json
import multiprocessing
import re
import subprocess

import pytest
import yaml

import feedback_triage
from feedback_triage import (
    claim,
    classify,
    component_refs,
    entry_status,
    explorer_link,
    load_entry,
    next_unclaimed,
    parse_config,
    render_index,
    to_waiting,
)

pytestmark = pytest.mark.unit

COMPONENTS = {"example/widgets": "example/widgets", "old-org/widgets": "example/widgets"}
ME = "maintainer"


def comment(login, when, body="ok", number=7):
    # A comment's link carries its id; one made from its time is unique enough here.
    comment_id = re.sub(r"\D", "", when)
    url = f"https://github.com/example/reports/issues/{number}#issuecomment-{comment_id}"
    return {"author": {"login": login}, "createdAt": when, "body": body, "url": url}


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


THANKS = "Sounds good, thank you! Please keep me posted when it is ready to retest."


class TestWaiting:
    """How a waiting entry (seen_through, waiting_for) changes what a report's comments mean."""

    @pytest.mark.parametrize(
        "body",
        [
            THANKS,
            "Thanks!",
            "ok, will retest after the next release",
            "\U0001f44d",
            "Great, I'll wait for the release.",
            "@maintainer Thank you!",
            "Thank you so much @maintainer !",
            "Thanks for bringing this up @some-one",
            "Sounds good! Please let me know when/if you need a retest",
            "Thanks for the quick reply, I\u2019ll retest once it\u2019s deployed \U0001f44d\U0001f3fd",
        ],
    )
    def test_an_acknowledgement(self, body):
        assert feedback_triage.is_acknowledgement(body)

    @pytest.mark.parametrize(
        "body",
        [
            "",
            "Thanks! When will it be deployed?",
            "Thanks. Still broken: https://ui.example.org/results?q=1",
            "Thanks. CHEBI:1234 has the same problem.",
            "Thanks ![screenshot](x.png)",
            "Thanks <img src=x>",
            "Thanks\n```\nsome output\n```",
            "Thanks. " + "There is more to say about this. " * 15,
            "Thanks. Try `Long COVID`.",
            "Thanks, mondo:0005148 as well",
            "Thanks. The correct concept is C0011849.",
            "Ok, duplicate of #123",
            "Thanks, MONDO 0005148 is the right one",
            "This is still wrong in prod, same result as before.",
            "Thanks, but the second result is the gene.",
            "Thank you. It doesn't work for me.",
            "Thanks. It doesn\u2019t work for me.",
            "Thanks, please reopen",
            "The second result is the gene.",
            "Quick note that the second result comes from the other source. Thanks!",
            # No list of objecting words is complete, so what counts is that nothing else is said.
            "Thanks, unfortunately it never returns the gene.",
            "Okay, the results are different from what I expected",
            "Thanks. Please use the MONDO term rather than the UMLS one.",
            "OK, so please close this report.",
            "Thanks, please fix this",
            "Got it working",
            "@maintainer",
            "...",
        ],
        ids=[
            "empty",
            "question",
            "link",
            "curie",
            "image",
            "img-tag",
            "code",
            "long",
            "inline-code",
            "lower-case-curie",
            "bare-identifier",
            "issue-number",
            "identifier-with-a-space",
            "still-wrong",
            "thanks-but",
            "negative",
            "curly-negative",
            "reopen",
            "no-thanks-in-it",
            "thanks-last",
            "never",
            "different",
            "use-another-term",
            "close-it",
            "a-request",
            "a-result",
            "only-a-mention",
            "only-punctuation",
        ],
    )
    def test_not_an_acknowledgement(self, body):
        assert not feedback_triage.is_acknowledgement(body)

    def test_a_long_comment_of_near_misses_is_fast(self):
        assert not feedback_triage.is_acknowledgement("thanks for the " * 20_000)

    def classify(self, comments, **waiting):
        an_issue = issue(comments=[comment(ME, "2026-01-02T00:00:00Z", "Tracked in example/widgets#12"), *comments])
        return classify(
            an_issue,
            me=ME,
            components=COMPONENTS,
            linked={"example/widgets#12": {"state": "open"}},
            agent_markers=[],
            **waiting,
        )

    def test_while_waiting_for_a_fix_an_acknowledgement_is_noted_but_is_not_a_follow_up(self):
        result = self.classify([comment("reporter", "2026-01-03T00:00:00Z", THANKS)], waiting_for="fix")
        assert (result["state"], result["others_since_me"], result["acknowledgements"]) == ("waiting", 0, 1)

    def test_while_waiting_for_a_fix_anything_more_is_a_follow_up(self):
        result = self.classify(
            [comment("reporter", "2026-01-03T00:00:00Z", "Thanks. Is CHEBI:1234 the same?")], waiting_for="fix"
        )
        assert (result["state"], result["others_since_me"]) == ("follow-up", 1)

    def test_while_waiting_for_detail_even_an_acknowledgement_is_a_follow_up(self):
        result = self.classify([comment("reporter", "2026-01-03T00:00:00Z", THANKS)], waiting_for="detail")
        assert result["state"] == "follow-up"

    def test_without_a_waiting_entry_an_acknowledgement_is_a_follow_up(self):
        assert self.classify([comment("reporter", "2026-01-03T00:00:00Z", THANKS)])["state"] == "follow-up"

    def test_comments_already_read_are_not_a_follow_up_but_later_ones_are(self):
        comments = [comment("colleague", "2026-01-03T00:00:00Z", "Long discussion with a link https://x.org")]
        read = self.classify(comments, seen_through="2026-01-03T00:00:00Z", waiting_for="fix")
        assert read["state"] == "waiting"
        later = comments + [comment("reporter", "2026-01-04T00:00:00Z", "Retested: https://x.org/2")]
        assert self.classify(later, seen_through="2026-01-03T00:00:00Z", waiting_for="fix")["state"] == "follow-up"

    CLOSED = {"state": "closed", "closed_at": "2026-01-01T12:00:00Z"}

    def classify_closed(self, comments=(), closed=None, **waiting):
        answer = comment(ME, "2026-01-02T00:00:00Z", "Fixed by example/widgets#12 and #13: example/widgets#13. Is it?")
        linked = {"example/widgets#12": self.CLOSED, "example/widgets#13": closed or self.CLOSED}
        an_issue = issue(comments=[answer, *comments])
        return classify(an_issue, me=ME, components=COMPONENTS, linked=linked, agent_markers=[], **waiting)["state"]

    def test_a_report_told_that_its_closed_issues_are_fixed_waits(self):
        # Otherwise `next` hands it out again after every answer, and drops the answer's entry.
        assert self.classify_closed(seen_through="2026-01-02T00:00:00Z", waiting_for="fix") == "waiting"
        assert self.classify_closed(seen_through="2026-01-02T00:00:00Z", waiting_for="detail") == "waiting"
        assert self.classify_closed() == "all-linked-closed"

    def test_an_issue_that_closed_after_the_comments_were_read_brings_the_report_back(self):
        for closed in ({"state": "closed", "closed_at": "2026-01-03T00:00:00Z"}, {"state": "closed"}):
            waiting = {"seen_through": "2026-01-02T00:00:00Z", "closed": closed}
            assert self.classify_closed(**waiting, waiting_for="fix") == "all-linked-closed"
            # Waiting for somebody to say more, it is their comment that counts.
            assert self.classify_closed(**waiting, waiting_for="detail") == "waiting"

    def test_my_own_comment_after_the_issues_closed_tells_the_reporter(self):
        # Made on the report without claiming it, so the entry's seen_through is still the older answer's.
        closed = {"state": "closed", "closed_at": "2026-01-04T00:00:00Z"}
        waiting = {"seen_through": "2026-01-02T00:00:00Z", "waiting_for": "fix", "closed": closed}
        told = comment(ME, "2026-01-06T00:00:00Z", "This is fixed now.")
        assert self.classify_closed([told], **waiting) == "waiting"
        # No fix is pending any more, so even thanks is an answer to read.
        works = comment("reporter", "2026-01-07T00:00:00Z", "Thanks, works now")
        assert self.classify_closed([told, works], **waiting) == "follow-up"

    def test_a_reply_to_this_is_fixed_is_a_follow_up(self):
        retest = [comment("reporter", "2026-01-04T00:00:00Z", "Still broken")]
        for waiting_for in ("fix", "detail"):
            state = self.classify_closed(retest, seen_through="2026-01-02T00:00:00Z", waiting_for=waiting_for)
            assert state == "follow-up"

    def test_waiting_for_detail_without_a_link_is_waiting_not_answered_no_link(self):
        an_issue = issue(comments=[comment(ME, "2026-01-02T00:00:00Z", "Which identifier was it?")])
        result = classify(an_issue, me=ME, components=COMPONENTS, linked={}, agent_markers=[], waiting_for="detail")
        assert result["state"] == "waiting"

    def waiting_entry(self, **changes):
        entry = {
            "feedback": 7,
            "url": "https://github.com/example/reports/issues/7",
            "title": "Report 7",
            "state": "waiting",
            "waiting_for": "fix",
            "posted": "https://github.com/example/reports/issues/7#issuecomment-99",
            "posted_at": "2026-01-02T00:00:00Z",
            "seen_through": "2026-01-03T00:00:00Z",
        }
        entry.update(changes)
        return entry

    def write(self, tmp_path, entry, folder="queue/waiting"):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        path = tmp_path / folder / f"{entry['feedback']}.yaml"
        path.write_text(yaml.safe_dump(entry))
        return path

    def test_loads_a_waiting_entry_without_a_verdict_or_a_reply(self, tmp_path):
        entry = load_entry(self.write(tmp_path, self.waiting_entry()), upstream="example/reports")
        assert entry["waiting_for"] == "fix"

    @pytest.mark.parametrize(
        "changes, message",
        [
            ({"state": "drafted"}, "state must be 'waiting'"),
            ({"waiting_for": "godot"}, "waiting_for"),
            ({"posted": "https://github.com/example/reports/issues/8#issuecomment-99"}, "posted"),
            ({"posted": "https://github.com/example/reports/issues/7"}, "posted"),
            ({"seen_through": "later"}, "seen_through"),
            ({"verdict": "babel"}, "seen"),
            # An entry `wait` made has no verdict, but the index and the overlap check read these.
            ({"babel_issues": ["example/widgets#1"]}, r"queue/waiting/7\.yaml: each babel_issues item"),
            ({"curies": "EXAMPLE:1"}, r"queue/waiting/7\.yaml: curies"),
        ],
    )
    def test_rejects_a_waiting_entry_that_cannot_be_trusted(self, tmp_path, changes, message):
        with pytest.raises(ValueError, match=message):
            load_entry(self.write(tmp_path, self.waiting_entry(**changes)), upstream="example/reports")

    def test_a_queue_entry_may_say_what_it_will_wait_for_but_not_that_it_was_posted(self, tmp_path):
        entries = TestEntries()
        path = entries.write(tmp_path, entries.drafted(waiting_for="detail"))
        assert load_entry(path)["waiting_for"] == "detail"
        path = entries.write(tmp_path, entries.drafted(posted_at="2026-01-02T00:00:00Z"))
        with pytest.raises(ValueError, match="only an entry in queue/waiting"):
            load_entry(path)
        with pytest.raises(ValueError, match="state must be 'claimed' or 'drafted'"):
            load_entry(self.write(tmp_path, self.waiting_entry(), folder="queue"))

    def test_a_waiting_entry_keeps_its_follow_ups_and_hands_them_to_the_next_claim(self, tmp_path):
        follow_ups = {"actions": [TestEntries.ACTION], "next": "Say it is fixed once #12 is deployed."}
        entries = TestEntries()
        path = entries.write(tmp_path, entries.drafted(**follow_ups))
        answer = {
            "url": "https://github.com/example/reports/issues/7#issuecomment-99",
            "createdAt": "2026-01-07T00:00:00Z",
        }
        waiting = to_waiting(tmp_path, path, load_entry(path), answer, seen_through="2026-01-07T00:00:00Z", refs=[])
        assert {key: load_entry(waiting, upstream="example/reports")[key] for key in follow_ups} == follow_ups
        claim(tmp_path, 7, "Report 7", owner="two@desktop", now="2026-01-08T00:00:00Z", upstream="example/reports")
        restored = load_entry(tmp_path / "queue" / "7.yaml", upstream="example/reports")
        assert {key: restored[key] for key in follow_ups} == follow_ups

    def test_a_claim_starts_from_the_waiting_entry_without_its_posted_answer(self, tmp_path):
        entry = self.waiting_entry(
            verdict="babel", summary="Two that should be one.", seen="2026-01-01T12:00:00Z", curies=["EXAMPLE:1"]
        )
        self.write(tmp_path, entry)
        (tmp_path / "queue" / "waiting" / "7.reply.md").write_text("Last round's reply, now posted.\n")
        claim(tmp_path, 7, "Report 7", owner="two@desktop", now="2026-01-05T00:00:00Z", upstream="example/reports")
        restored = load_entry(tmp_path / "queue" / "7.yaml", upstream="example/reports")
        assert (restored["state"], restored["owner"], restored["verdict"]) == ("claimed", "two@desktop", "babel")
        assert restored["answered"]["waiting_for"] == "fix" and restored["curies"] == ["EXAMPLE:1"]
        # Left in, 'seen' would make the answer already posted count as this draft's, and
        # 'waiting_for' would decide what this draft's answer waits for, whatever its verdict.
        assert not {"seen", "waiting_for", "posted", "posted_at", "seen_through"} & set(restored)
        assert not (tmp_path / "queue" / "waiting" / "7.yaml").exists()
        # Restored, the posted reply would pass as this round's draft unchanged.
        assert not (tmp_path / "queue" / "7.reply.md").exists()
        assert not (tmp_path / "queue" / "waiting" / "7.reply.md").exists()

    def test_giving_back_a_claim_on_an_answered_report_puts_its_entry_back(self, tmp_path):
        # Deleting it would lose the earlier work, and which comments the maintainer has read.
        for entry in (
            self.waiting_entry(verdict="fixed", summary="It was two.", seen="2026-01-01T12:00:00Z", check=["Both."]),
            self.waiting_entry(),
        ):
            path = self.write(tmp_path, entry)
            claim(tmp_path, 7, "Report 7", owner="two@desktop", now="2026-01-05T00:00:00Z", upstream="example/reports")
            load_entry(tmp_path / "queue" / "7.yaml", upstream="example/reports")
            assert "queue/waiting/" in feedback_triage.release(tmp_path, 7, keep=False)
            restored = load_entry(path, upstream="example/reports")
            assert not (tmp_path / "queue" / "7.yaml").exists()
            kept = set(entry) - {"seen"}
            assert {key: restored[key] for key in kept} == {key: entry[key] for key in kept}

    def test_an_answered_reports_place_survives_being_handed_over_and_given_back(self, tmp_path):
        path = self.write(tmp_path, self.waiting_entry())
        for keep in (True, False):
            claim(tmp_path, 7, "Report 7", owner="two@desktop", now="2026-01-05T00:00:00Z", upstream="example/reports")
            feedback_triage.release(tmp_path, 7, keep=keep)
        assert load_entry(path)["seen_through"] == "2026-01-03T00:00:00Z"

    def test_a_new_draft_on_an_answered_report_is_not_put_back_as_answered(self, tmp_path):
        self.write(tmp_path, self.waiting_entry())
        claim(tmp_path, 7, "Report 7", owner="two@desktop", now="2026-01-05T00:00:00Z", upstream="example/reports")
        (tmp_path / "queue" / "7.reply.md").write_text("A new reply.")
        assert "--keep" in feedback_triage.release_problem(tmp_path, 7, keep=False)

    @pytest.mark.parametrize("answered", ["yes", {"posted": "x"}, {"seen_through": "2026-01-03T00:00:00Z"}])
    def test_rejects_a_claim_whose_last_answer_cannot_be_trusted(self, tmp_path, answered):
        entries = TestEntries()
        with pytest.raises(ValueError, match="answered"):
            load_entry(entries.write(tmp_path, entries.claimed(answered=answered), reply=None))


class TestEntries:
    def drafted(self, **changes):
        entry = {
            "feedback": 7,
            "url": "https://github.com/example/reports/issues/7",
            "title": "Report 7",
            "state": "drafted",
            "owner": "wt@laptop",
            "claimed_at": "2026-01-04T00:00:00Z",
            "seen": "2026-01-05T00:00:00Z",
            "verdict": "babel",
            "summary": "Two identifiers that should be one.",
        }
        entry.update(changes)
        if "url" not in changes:
            entry["url"] = f"https://github.com/example/reports/issues/{entry['feedback']}"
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

    @pytest.mark.parametrize(
        "text, message",
        [
            (
                "feedback: 7\nsummary: Same cause: a long name\n",
                "queue/7.yaml line 2 is not valid YAML: mapping values",
            ),
            ("feedback: &a 7\nsummary: *a\n", "queue/7.yaml is not valid YAML: YAML anchors/aliases"),
        ],
        ids=["syntax", "alias"],
    )
    def test_a_yaml_error_names_the_file(self, tmp_path, text, message):
        path = self.write(tmp_path, self.drafted())
        path.write_text(text)
        with pytest.raises(ValueError, match=re.escape(message)):
            load_entry(path)

    @pytest.mark.parametrize(
        "url",
        [None, "https://github.com/example/reports/issues/8", "https://example.org/example/reports/issues/7"],
        ids=["missing", "another-report", "another-site"],
    )
    def test_an_entry_without_its_reports_url_is_refused(self, tmp_path, url):
        entry = self.drafted(url=url)
        if url is None:
            del entry["url"]
        with pytest.raises(ValueError, match="url"):
            load_entry(self.write(tmp_path, entry))

    def test_knowing_the_tracker_it_names_the_url_to_write(self, tmp_path):
        path = self.write(tmp_path, self.drafted(url="https://github.com/elsewhere/reports/issues/7"))
        with pytest.raises(ValueError, match=re.escape("url: https://github.com/example/reports/issues/7")):
            load_entry(path, upstream="example/reports")

    def test_an_issue_row_carries_its_url(self, tmp_path):
        url = "https://github.com/example/widgets/issues/12"
        row = {"issue": "example/widgets#12", "url": url, "filed_by": "existing"}
        assert load_entry(self.write(tmp_path, self.drafted(babel_issues=[row])))["babel_issues"][0]["url"] == url

    @pytest.mark.parametrize(
        "url",
        [None, "https://github.com/example/widgets/issues/13", "https://example.org/example/widgets/issues/12"],
        ids=["missing", "another-issue", "another-site"],
    )
    def test_an_issue_row_without_its_own_url_is_refused_and_told_the_right_one(self, tmp_path, url):
        # The url is there to be clicked, so one that leads anywhere but the issue is worse than none.
        row = {"issue": "example/widgets#12", "filed_by": "existing", **({"url": url} if url else {})}
        with pytest.raises(ValueError, match=re.escape("url: https://github.com/example/widgets/issues/12")):
            load_entry(self.write(tmp_path, self.drafted(babel_issues=[row])))

    ACTION = {
        "date": "2026-01-06",
        "did": "Commented upstream that the next release merges the two.",
        "links": ["https://github.com/example/model/issues/3#issuecomment-5"],
    }

    def test_an_entry_logs_its_follow_ups_and_what_is_left(self, tmp_path):
        path = self.write(tmp_path, self.drafted())
        # Written by hand, as a session writes it, rather than by yaml.safe_dump, which quotes
        # whatever YAML would read as something else (an `on:` key, for one, reads as true).
        link = self.ACTION["links"][0]
        path.write_text(
            path.read_text()
            + f"actions:\n- date: 2026-01-06\n  did: {self.ACTION['did']}\n  links:\n  - {link}\n"
            + "next: Redraft the reply once #12 merges.\n"
        )
        entry = load_entry(path)
        assert entry["actions"] == [self.ACTION] and entry["next"].startswith("Redraft")

    @pytest.mark.parametrize(
        "action, message",
        [
            ({"links": []}, "links"),
            ({"links": ["http://github.com/example/model/issues/3"]}, "links"),
            ({"links": "https://github.com/example/model/issues/3"}, "links"),
            ({"date": "last week"}, "date must be a day"),
            ({"date": "2026-01-06T10:00:00Z"}, "date must be a day"),
            ({"did": "TODO"}, "did"),
            ({"by": "me"}, "nothing else"),
        ],
    )
    def test_an_action_that_cannot_be_followed_is_refused(self, tmp_path, action, message):
        with pytest.raises(ValueError, match=message):
            load_entry(self.write(tmp_path, self.drafted(actions=[{**self.ACTION, **action}])))

    def test_an_action_without_links_is_refused(self, tmp_path):
        action = {key: value for key, value in self.ACTION.items() if key != "links"}
        with pytest.raises(ValueError, match="needs 'date', 'did' and 'links'"):
            load_entry(self.write(tmp_path, self.drafted(actions=[action])))

    @pytest.mark.parametrize("value", ["", ["Redraft."]])
    def test_next_is_text(self, tmp_path, value):
        with pytest.raises(ValueError, match="next"):
            load_entry(self.write(tmp_path, self.drafted(next=value)))

    def test_a_claimed_entry_is_checked_too(self, tmp_path):
        claimed = {key: value for key, value in self.drafted().items() if key not in ("seen", "verdict", "summary")}
        claimed.update(state="claimed", actions=[{**self.ACTION, "links": []}])
        with pytest.raises(ValueError, match="links"):
            load_entry(self.write(tmp_path, claimed, reply=None))

    def claimed(self, **changes):
        entry = {key: value for key, value in self.drafted().items() if key not in ("seen", "verdict", "summary")}
        return {**entry, "state": "claimed", **changes}

    @pytest.mark.parametrize(
        "changes, message",
        [
            ({"babel_issues": [{"issue": "example/widgets#1"}]}, "needs 'url:"),
            ({"babel_issues": ["example/widgets#1"]}, "babel_issues item"),
            ({"babel_issues": None}, "babel_issues must be a list"),
            ({"curies": "EXAMPLE:1"}, "curies must be a list"),
            ({"curies": [{"EXAMPLE": 1}]}, "curies must be a list"),
        ],
    )
    def test_the_issues_and_identifiers_of_a_claimed_entry_are_checked(self, tmp_path, changes, message):
        # The index and the overlap check read both from every entry, claimed ones included.
        with pytest.raises(ValueError, match=message):
            load_entry(self.write(tmp_path, self.claimed(**changes), reply=None))

    @pytest.mark.parametrize(
        "changes, message",
        [({"verdict": "maybe"}, "verdict"), ({"summary": "TODO"}, "summary"), ({"seen": "x"}, "seen")],
    )
    def test_half_finished_work_may_be_missing_but_not_wrong_once_released(self, tmp_path, changes, message):
        # A claim may hold anything while somebody is writing it; a released entry is for others.
        path = self.write(tmp_path, self.claimed(**changes), reply=None)
        assert load_entry(path)["state"] == "claimed"
        assert message in feedback_triage.release_problem(tmp_path, 7, keep=True)
        released = tmp_path / "queue" / "released"
        released.mkdir()
        path = path.replace(released / "7.yaml")
        with pytest.raises(ValueError, match=message):
            load_entry(path)
        path.write_text(yaml.safe_dump(self.claimed(verdict="babel")))
        assert load_entry(path)["verdict"] == "babel"

    def test_a_drafted_entry_needs_its_reply_file(self, tmp_path):
        with pytest.raises(ValueError, match="reply"):
            load_entry(self.write(tmp_path, self.drafted(), reply=None))

    def test_a_verdict_that_needs_no_reply_may_omit_it(self, tmp_path):
        entry = load_entry(self.write(tmp_path, self.drafted(verdict="needs-you"), reply=None))
        assert entry["verdict"] == "needs-you"

    def test_a_claim_needs_nothing_else(self, tmp_path):
        claimed = {
            "feedback": 7,
            "url": "https://github.com/example/reports/issues/7",
            "title": "Report 7",
            "state": "claimed",
            "owner": "a",
            "claimed_at": "2026-01-04T00:00:00Z",
        }
        assert load_entry(self.write(tmp_path, claimed, reply=None))["state"] == "claimed"

    def test_status_follows_the_upstream_issue(self):
        entry = self.drafted()
        assert entry_status(entry, issue(), ME, []) == "drafted"
        assert entry_status(entry, issue(updated="2026-01-06T00:00:00Z"), ME, []) == "stale"
        posted = issue(updated="2026-01-06T00:00:00Z", comments=[comment(ME, "2026-01-06T00:00:00Z")])
        assert entry_status(entry, posted, ME, []) == "posted"
        assert entry_status(entry, None, ME, []) == "gone"

    def test_my_comment_from_before_the_draft_does_not_count_as_posting_it(self):
        earlier = issue(comments=[comment(ME, "2026-01-02T00:00:00Z")])
        assert entry_status(self.drafted(), earlier, ME, []) == "drafted"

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
    def test_a_claim_links_its_report(self, tmp_path):
        claim(tmp_path, 7, "Report 7", owner="one@laptop", now="2026-01-04T00:00:00Z", upstream="example/reports")
        entry = load_entry(tmp_path / "queue" / "7.yaml", upstream="example/reports")
        assert list(entry)[:2] == ["feedback", "url"]
        assert entry["url"] == "https://github.com/example/reports/issues/7"

    def test_a_claim_is_exclusive(self, tmp_path):
        first = claim(
            tmp_path, 7, "Report 7", owner="one@laptop", now="2026-01-04T00:00:00Z", upstream="example/reports"
        )
        assert first is None
        assert (
            claim(tmp_path, 7, "Report 7", owner="two@laptop", now="2026-01-04T00:01:00Z", upstream="example/reports")
            == "one@laptop"
        )
        assert yaml.safe_load((tmp_path / "queue" / "7.yaml").read_text())["owner"] == "one@laptop"

    def test_two_processes_claiming_at_once_get_one_winner(self, tmp_path):
        with multiprocessing.get_context("spawn").Pool(6) as pool:
            results = pool.starmap(
                claim,
                [
                    (tmp_path, 7, "Report 7", f"session{i}@laptop", "2026-01-04T00:00:00Z", "example/reports")
                    for i in range(6)
                ],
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
        claim(tmp_path, 2, "b", owner="one@laptop", now="2026-01-04T00:00:00Z", upstream="example/reports")
        assert next_unclaimed(self.rows(), tmp_path)["number"] == 1
        assert next_unclaimed(self.rows(), tmp_path, state="waiting")["number"] == 3
        assert next_unclaimed(self.rows(), tmp_path, state="all-linked-closed") is None

    def test_next_hands_out_a_report_that_needs_nothing_only_when_asked_for_one(self, tmp_path):
        waiting = [row for row in self.rows() if row["state"] == "waiting"]
        assert next_unclaimed(waiting, tmp_path) is None
        assert next_unclaimed(waiting, tmp_path, state="waiting")["number"] == 3

    def test_next_hands_out_released_work_before_new_reports(self, tmp_path):
        # Someone handed the released report over on purpose, and its earlier work is waiting.
        released = tmp_path / "queue" / "released"
        released.mkdir(parents=True)
        (released / "3.yaml").write_text("feedback: 3\n")
        assert next_unclaimed(self.rows(), tmp_path)["number"] == 3
        assert next_unclaimed(self.rows(), tmp_path, state="unanswered")["number"] == 2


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
            # Filing without it would let a private report's screenshots and result links through unnoticed.
            (
                "upstream: example/reports\nlabels: [bug]\ncomponents: [example/widgets]\n"
                "file_unasked: [example/widgets]\n",
                "forbidden_in_issues",
            ),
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
    def test_found_from_the_tools_own_checkout_wherever_it_runs(self, tmp_path, monkeypatch):
        """The tool runs from a worktree here, in a session whose working directory is another
        repository: it must find this repository's main checkout, not the other repository's."""
        main = tmp_path / "main"
        main.mkdir()
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
        subprocess.run([*git, "init", "-q", str(main)], check=True)
        subprocess.run([*git, "-C", str(main), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        subprocess.run([*git, "-C", str(main), "worktree", "add", "-q", str(tmp_path / "wt")], check=True)
        subprocess.run([*git, "init", "-q", str(tmp_path / "other")], check=True)
        monkeypatch.delenv("BABEL_TRIAGE_DIR", raising=False)
        monkeypatch.setattr(feedback_triage, "__file__", str(tmp_path / "wt" / "feedback_triage.py"))
        monkeypatch.chdir(tmp_path / "other")
        found = feedback_triage.find_triage_dir(None)
        assert found.resolve() == (main / "data" / "babel-triage").resolve()

    def test_an_argument_or_the_environment_wins(self, tmp_path, monkeypatch):
        monkeypatch.setenv("BABEL_TRIAGE_DIR", str(tmp_path / "env"))
        assert feedback_triage.find_triage_dir(None) == tmp_path / "env"
        assert feedback_triage.find_triage_dir(str(tmp_path / "arg")) == tmp_path / "arg"


class TestFetching:
    def test_a_linked_issue_says_when_it_closed(self, monkeypatch):
        answer = {"state": "closed", "closed_at": "2026-01-03T00:00:00Z", "title": "t", "body": None}
        monkeypatch.setattr(feedback_triage, "gh_json", lambda *arguments: answer)
        linked = feedback_triage.fetch_linked(["example/widgets#1"], "example/reports")
        assert linked["example/widgets#1"]["closed_at"] == "2026-01-03T00:00:00Z"


class TestTargetsIni:
    def test_defaults_to_this_checkouts_copy_wherever_it_runs_from(self, tmp_path, monkeypatch):
        # A session in another repository (Babel) runs the tool with `uv run --project`, from its
        # own directory, where tests/targets.ini is not this repository's.
        monkeypatch.chdir(tmp_path)
        found = feedback_triage.targets_ini_path(None)
        assert found.is_file() and found.parts[-2:] == ("tests", "targets.ini")
        assert feedback_triage.targets_ini_path(tmp_path / "mine.ini") == tmp_path / "mine.ini"

    def test_without_a_checkout_it_asks_for_the_flag_rather_than_guessing(self, tmp_path, monkeypatch):
        monkeypatch.setattr(feedback_triage, "CHECKOUT_TARGETS_INI", tmp_path / "missing.ini")
        monkeypatch.chdir(tmp_path)
        with pytest.raises(ValueError, match="--targets-ini"):
            feedback_triage.targets_ini_path(None)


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

    def second_clone(self, clone, tmp_path):
        """Another clone of the same remote, as on a second computer (or a second clone on this one)."""
        other = tmp_path / "other"
        subprocess.run(["git", "clone", "-q", str(clone.parent / "remote.git"), str(other)], check=True)
        for key, value in [("user.name", "u"), ("user.email", "u@example.org"), ("commit.gpgsign", "false")]:
            subprocess.run(["git", "-C", str(other), "config", key, value], check=True)
        return other

    def test_two_clones_claiming_one_report_leave_the_loser_usable_not_mid_rebase(self, clone, tmp_path):
        # A claim is exclusive only within one clone: the file lock lives in its .git. Two clones
        # that claim the same report both commit queue/7.yaml, and the second one's pull conflicts.
        feedback_triage.commit_and_push(clone, "First")
        other = self.second_clone(clone, tmp_path)
        rows = [
            {"number": 7, "title": "Report 7", "url": "u", "state": "unanswered", "refs": [], "agent_triaged": False}
        ]
        for each in (clone, other):
            (each / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": rows}))
        claim(other, 7, "Report 7", owner="two@desktop", now="2026-01-04T00:00:01Z", upstream="example/reports")
        assert feedback_triage.main(["--dir", str(clone), "claim", "7", "--owner", "one@laptop"]) == 0
        winner = self.remote_head(clone)

        with pytest.raises(RuntimeError, match=r"queue/7\.yaml") as error:
            feedback_triage.commit_and_push(other, "Claim #7 for two@desktop")
        assert "not pushed" in str(error.value) and "Claim #7 for two@desktop" in str(error.value)

        def git(*arguments):
            return subprocess.run(["git", "-C", str(other), *arguments], capture_output=True, text=True).stdout

        for state in ("rebase-merge", "rebase-apply"):
            assert not (other / git("rev-parse", "--git-path", state).strip()).exists()
        assert git("status", "--porcelain") == ""
        assert git("log", "-1", "--format=%s").strip() == "Claim #7 for two@desktop"
        assert self.remote_head(clone) == winner
        # Every later command meets the same conflict and says so, rather than failing on a rebase
        # that is still in progress.
        with pytest.raises(RuntimeError, match=r"queue/7\.yaml"):
            feedback_triage.pull(other)

    def test_two_clones_claiming_different_reports_both_succeed(self, clone, tmp_path, monkeypatch, capsys):
        # Every claim rewrites README.md, so the second clone's pull meets a change to a file it
        # changed too. Here the first claim arrives after the second clone's last pull, so its
        # first push is refused as well.
        rows = [
            {"number": n, "title": f"Report {n}", "url": "u", "state": "unanswered", "refs": [], "agent_triaged": False}
            | {"group": 7, "group_shares": ["EXAMPLE:1"]}
            for n in (7, 8)
        ]
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": rows}))
        feedback_triage.commit_and_push(clone, "First")
        other = self.second_clone(clone, tmp_path)
        real_pull, pulls = feedback_triage.pull, []

        def pull(triage_dir):
            real_pull(triage_dir)
            if triage_dir == other:
                pulls.append(triage_dir)
                if len(pulls) == 2:  # the pull before the push; the first is the command's own
                    assert feedback_triage.main(["--dir", str(clone), "claim", "7", "--owner", "one@laptop"]) == 0

        monkeypatch.setattr(feedback_triage, "pull", pull)
        assert feedback_triage.main(["--dir", str(other), "claim", "8", "--owner", "two@desktop"]) == 0
        assert len(pulls) == 3
        assert "Same group, claimed by one@laptop: #7" in capsys.readouterr().out
        head = subprocess.run(["git", "-C", str(other), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        assert self.remote_head(clone) == head.strip()
        index = (other / "README.md").read_text()
        assert "one@laptop" in index and "two@desktop" in index

    def survey_row(self, number, **changes):
        row = {"number": number, "title": f"Report {number}", "url": "u", "updatedAt": "2026-01-01T00:00:00Z"}
        row |= {"state": "unanswered", "refs": [], "linked": {}, "agent_triaged": False, "others_since_me": 0}
        return row | changes

    def write_survey(self, where, read, *rows):
        (where / "survey.json").write_text(json.dumps({"read": read, "reports": rows}, indent=1))
        (where / "survey.md").write_text(f"# Survey\n\nRead {read}.\n")

    @pytest.mark.parametrize("pushed_first", ["2026-01-02T00:00:00Z", "2026-01-04T00:00:00Z"])
    def test_two_clones_surveying_at_once_keep_the_later_survey_whole(self, clone, tmp_path, pushed_first):
        # Both surveys rewrite survey.json and survey.md. Merging them line by line could leave a file
        # that is neither, and keeping whichever was pushed first could bring back yesterday's states.
        self.write_survey(clone, "2026-01-01T00:00:00Z")
        feedback_triage.commit_and_push(clone, "First")
        other = self.second_clone(clone, tmp_path)
        self.write_survey(clone, pushed_first, self.survey_row(1))
        self.write_survey(other, "2026-01-03T00:00:00Z", self.survey_row(2))
        feedback_triage.commit_and_push(clone, "Survey")
        assert "pushed" in feedback_triage.commit_and_push(other, "Survey")
        later = max(pushed_first, "2026-01-03T00:00:00Z")
        feedback_triage.pull(clone)
        for each in (clone, other):
            data = json.loads((each / "survey.json").read_text())
            assert data["read"] == later
            assert [row["number"] for row in data["reports"]] == [2 if later.startswith("2026-01-03") else 1]
            assert later in (each / "survey.md").read_text()
            assert not subprocess.run(["git", "-C", str(each), "status", "--porcelain"], capture_output=True).stdout

    def test_a_survey_keeps_what_wait_did_on_another_computer_meanwhile(self, clone, tmp_path, monkeypatch):
        # `wait` rewrites one row of the last survey and pushes it, while this computer's survey is
        # still reading GitHub: neither may undo the other.
        linked = {"example/widgets#12": {"state": "open"}}
        follow_up = {"state": "follow-up", "refs": list(linked), "linked": linked, "others_since_me": 1}
        rows = [self.survey_row(7, **follow_up, updatedAt="2026-01-03T00:00:00Z"), self.survey_row(8)]
        self.write_survey(clone, "2026-01-04T00:00:00Z", *rows)
        feedback_triage.commit_and_push(clone, "First")
        other = self.second_clone(clone, tmp_path)
        times = iter(["2026-01-06T00:00:00Z"])
        monkeypatch.setattr(feedback_triage, "now_utc", lambda: next(times))
        comments = [
            comment(ME, "2026-01-02T00:00:00Z", "Tracked in example/widgets#12"),
            comment("reporter", "2026-01-03T00:00:00Z", "See https://x.org"),
        ]
        monkeypatch.setattr(feedback_triage, "fetch_report", lambda upstream, number: issue(7, comments=comments))
        assert feedback_triage.main(["--dir", str(other), "wait", "7"]) == 0

        surveyed = [rows[0], self.survey_row(8, state="waiting"), self.survey_row(9)]
        self.write_survey(clone, "2026-01-05T00:00:00Z", *surveyed)
        feedback_triage.commit_and_push(clone, "Survey")
        data = json.loads((clone / "survey.json").read_text())
        assert data["read"] == "2026-01-05T00:00:00Z"
        assert {row["number"]: row["state"] for row in data["reports"]} == {7: "waiting", 8: "waiting", 9: "unanswered"}
        assert next_unclaimed(data["reports"], clone)["number"] == 9

    def test_a_survey_says_when_another_computers_later_one_was_kept(self, clone, tmp_path, monkeypatch, capsys):
        self.write_survey(clone, "2026-01-01T00:00:00Z")
        feedback_triage.commit_and_push(clone, "First")
        other = self.second_clone(clone, tmp_path)

        def fetch_reports(config):
            self.write_survey(other, "2999-01-01T00:00:00Z", self.survey_row(1))
            feedback_triage.commit_and_push(other, "Survey")
            return []

        monkeypatch.setattr(feedback_triage, "fetch_reports", fetch_reports)
        assert feedback_triage.main(["--dir", str(clone), "survey"]) == 0
        assert "later survey" in capsys.readouterr().out

    def test_a_survey_is_dated_from_before_it_read_the_tracker(self, clone, monkeypatch):
        # Dated from the end, it would pass for later than a `wait` that it did not see.
        clock = ["2026-01-05T00:00:00Z"]

        def fetch_reports(config):
            clock[0] = "2026-01-05T00:05:00Z"
            return []

        monkeypatch.setattr(feedback_triage, "now_utc", lambda: clock[0])
        monkeypatch.setattr(feedback_triage, "fetch_reports", fetch_reports)
        feedback_triage.survey(clone, parse_config(self.CONFIG))
        assert json.loads((clone / "survey.json").read_text())["read"] == "2026-01-05T00:00:00Z"

    def test_a_commit_that_cannot_be_signed_during_a_pull_is_not_called_a_conflict(self, clone, tmp_path):
        # A rebase signs the commits it moves, so a locked signing agent stops it with no file in conflict.
        feedback_triage.commit_and_push(clone, "First")
        other = self.second_clone(clone, tmp_path)
        (clone / "one.txt").write_text("1")
        feedback_triage.commit_and_push(clone, "One")
        (other / "two.txt").write_text("2")
        feedback_triage._commit(other, "Two")
        for key, value in [("commit.gpgsign", "true"), ("gpg.format", "openpgp"), ("gpg.program", "false")]:
            subprocess.run(["git", "-C", str(other), "config", key, value], check=True)
        with pytest.raises(RuntimeError, match="gpg failed to sign") as error:
            feedback_triage.pull(other)
        assert "Run 'sync' again" in str(error.value) and "another clone pushed" not in str(error.value)
        assert not (other / ".git" / "rebase-merge").exists() and (other / "two.txt").is_file()
        # Once the agent answers, the same clone carries on.
        subprocess.run(["git", "-C", str(other), "config", "commit.gpgsign", "false"], check=True)
        assert "pushed" in feedback_triage.commit_and_push(other, "Again")
        assert (other / "one.txt").is_file()

    def test_a_pull_that_fails_without_a_rebase_keeps_its_own_message(self, clone):
        feedback_triage.commit_and_push(clone, "First")
        subprocess.run(["git", "-C", str(clone), "remote", "set-url", "origin", str(clone / "nowhere.git")], check=True)
        with pytest.raises(RuntimeError, match="git ls-remote"):
            feedback_triage.pull(clone)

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

    def group_rows(self):
        return [
            {"number": n, "title": f"Report {n}", "url": "u", "state": "unanswered", "refs": [], "group": group}
            for n, group in [(9, 7), (8, 7), (7, 7), (6, None)]
        ]

    @pytest.mark.parametrize("folder", ["queue", "queue/released", "queue/waiting"])
    @pytest.mark.parametrize("command", [["next"], ["claim", "9"], ["release", "5"], ["wait", "4"]])
    def test_a_file_that_cannot_be_read_stops_a_command_before_it_changes_anything(
        self, clone, monkeypatch, command, folder
    ):
        # Found only when the index is rebuilt, it left a claim that was neither reported nor pushed,
        # and each retry of `next` took another report.
        rows = [*self.group_rows(), self.survey_row(4, updatedAt="2026-01-02T00:00:00Z")]
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": rows}))
        claim(clone, 5, "Report 5", owner="one@laptop", now="2026-01-04T00:00:00Z", upstream="example/reports")
        answered = issue(4, comments=[comment(ME, "2026-01-02T00:00:00Z", number=4)])
        monkeypatch.setattr(feedback_triage, "fetch_report", lambda upstream, number: answered)
        (clone / folder).mkdir(parents=True, exist_ok=True)
        (clone / folder / "99.yaml").write_text("feedback: 99\ntitle: a: b\n")
        before = sorted(path for path in clone.glob("queue/**/*"))
        with pytest.raises(ValueError, match=r"99\.yaml line 2 is not valid YAML"):
            feedback_triage.main(["--dir", str(clone), *command])
        assert sorted(path for path in clone.glob("queue/**/*")) == before

    def test_next_claims_a_whole_group_from_the_command_line(self, clone, capsys):
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": self.group_rows()}))
        claim(clone, 8, "Report 8", owner="other@laptop", now="2026-01-04T00:00:00Z", upstream="example/reports")
        assert feedback_triage.main(["--dir", str(clone), "next", "--owner", "one@laptop"]) == 0
        output = capsys.readouterr().out
        assert "Claimed #9, #7 for one@laptop" in output
        assert "Same group, claimed by other@laptop: #8" in output
        assert load_entry(clone / "queue" / "7.yaml")["owner"] == "one@laptop"
        assert not (clone / "queue" / "6.yaml").exists()

    def test_next_leaves_the_groups_waiting_reports_waiting(self, clone, capsys):
        # A claim takes the entry out of queue/waiting/ and drops its reply, for a report that needs nothing.
        rows = self.group_rows()
        rows[1]["state"] = rows[2]["state"] = "waiting"
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": rows}))
        entry = TestWaiting().waiting_entry(feedback=8, url="https://github.com/example/reports/issues/8")
        entry["posted"] = entry["url"] + "#issuecomment-9"
        path = TestWaiting().write(clone, entry)
        TestWaiting().write(clone, TestEntries().claimed(), folder="queue/released")
        assert feedback_triage.main(["--dir", str(clone), "next", "--owner", "one@laptop"]) == 0
        output = capsys.readouterr().out
        # #7 was handed over on purpose, so it goes with the group whatever its state.
        assert "Claimed #7, #9 for one@laptop" in output
        assert "Same group, answered and waiting: #8" in output and path.is_file()

    def test_next_takes_a_waiting_group_whole_when_asked_for_waiting_reports(self, clone, capsys):
        rows = [{**row, "state": "waiting"} for row in self.group_rows()]
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": rows}))
        assert feedback_triage.main(["--dir", str(clone), "next", "--state", "waiting", "--owner", "one@laptop"]) == 0
        assert "Claimed #9, #7, #8 for one@laptop" in capsys.readouterr().out

    def test_claim_takes_one_report_and_says_who_has_the_rest_of_its_group(self, clone, capsys):
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": self.group_rows()}))
        assert feedback_triage.main(["--dir", str(clone), "claim", "9", "--owner", "one@laptop"]) == 0
        output = capsys.readouterr().out
        assert "Claimed #9 for one@laptop" in output and "Same group, unclaimed: #7" in output
        assert not (clone / "queue" / "7.yaml").exists()

    def test_next_stops_at_the_review_cap(self, clone):
        (clone / "config.yaml").write_text(self.CONFIG + "drafted_cap: 1\n")
        rows = [
            {"number": 7, "title": "Report 7", "url": "u", "state": "unanswered", "refs": [], "agent_triaged": False}
        ]
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": rows}))
        TestEntries().write(clone, TestEntries().drafted(feedback=3), number=3)
        with pytest.raises(SystemExit, match="waiting for review"):
            feedback_triage.main(["--dir", str(clone), "next", "--owner", "one@laptop"])

    def test_survey_moves_a_posted_entry_to_waiting_and_keeps_a_stale_one(self, clone, monkeypatch):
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
            "#7: reply posted, entry moved to queue/waiting/",
            "#8: stale; read the report again before using this entry",
        ]
        waiting = load_entry(clone / "queue" / "waiting" / "7.yaml", upstream="example/reports")
        assert waiting["verdict"] == "babel" and waiting["summary"] == "Two identifiers that should be one."
        assert (waiting["state"], waiting["waiting_for"]) == ("waiting", "fix")
        assert waiting["posted"] == "https://github.com/example/reports/issues/7#issuecomment-20260106000000"
        assert waiting["posted_at"] == waiting["seen_through"] == "2026-01-06T00:00:00Z"
        # The draft stays beside the entry, to be compared with the answer as posted (#226).
        assert sorted(p.name for p in (clone / "queue" / "waiting").iterdir()) == ["7.reply.md", "7.yaml"]
        assert {row["number"]: row["state"] for row in rows} == {7: "waiting", 8: "unanswered"}
        readme = (clone / "README.md").read_text()
        assert "stale" in readme and "## Answered, and waiting" in readme and "queue/waiting/7.yaml" in readme
        assert "[draft](queue/waiting/7.reply.md)" in readme
        assert "## waiting (1)" in (clone / "survey.md").read_text()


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

    @pytest.mark.parametrize(
        "name, params",
        [
            ("ResolvesWith", "['EXAMPLE:1']"),
            ("Resolves", "'EXAMPLE 1'"),
            ("Resolves", "''"),
            ("Resolves", "[]"),
            ("HasLabel", "['EXAMPLE:1']"),
            ("ResolvesWithType", "['EXAMPLE:1', 'biolink:Disease']"),
            ("ResolvesWithType", "['Disease', 'EXAMPLE:1']"),
            ("ResolvesWithType", "['biolink:Disease', 'EXAMPLE:1', 'biolink:Gene']"),
        ],
        ids=[
            "too-few",
            "not-a-curie",
            "empty",
            "no-parameters",
            "no-label",
            "type-last",
            "type-without-prefix",
            "two-types",
        ],
    )
    def test_a_test_that_could_never_pass_is_rejected_not_failed(self, name, params):
        # A failure says that the problem still happens; a mistyped test fails whatever is true.
        draft = f"```yaml\nbabel_tests:\n  {name}:\n    - {params}\n```\n"
        rows = feedback_triage.check_tests(draft, self.services())
        assert [(target, status) for target, _test, status, _message in rows] == [
            ("ci", "rejected"),
            ("dev", "rejected"),
        ]
        assert all(message for *_rest, message in rows)

    def test_a_conflations_option_is_not_counted_as_a_parameter(self):
        # As one, it would be a malformed CURIE in the first test and the second CURIE in the other.
        draft = (
            "```yaml\nbabel_tests:\n  ResolvesWithType:\n    - ['biolink:Disease', 'EXAMPLE:1', conflations=none]\n"
            "    - ['biolink:Disease', conflations=none]\n```\n"
        )
        rows = feedback_triage.check_tests(draft, {"ci": self.services()["ci"]})
        assert [(test, status) for _target, test, status, _message in rows] == [
            ("ResolvesWithType('biolink:Disease', 'EXAMPLE:1', 'conflations=none')", "pass"),
            ("ResolvesWithType('biolink:Disease', 'conflations=none')", "rejected"),
        ]

    def test_an_assertion_with_no_parameters_at_all_is_rejected(self):
        for draft in ("{{BabelTest|" + "Resolves}}", "```yaml\nbabel_tests:\n  Resolves: []\n```\n"):
            rows = feedback_triage.check_tests(draft, {"ci": (FakeNodeNorm({}), None)})
            assert [status for _target, _test, status, _message in rows] == ["rejected"]


class TestGraphs:
    TARGETS_INI = (
        "[ci]\nRetrieverURL = https://r.example/\n[prod]\nRetrieverURL = https://down.example/\n"
        "[exp]\nNodeNormURL = https://nn.example/\n"
    )
    MIXED = {
        "tier_0": {
            "releases": {"2026jul22": 1},
            "unreadable": 0,
            "graphs": [{"name": "kg", "babel_version": "2026jul22"}],
        },
        "tier_1": {
            "releases": {"2026jul22": 1, "2025sep1": 2},
            "unreadable": 1,
            "graphs": [
                {"name": "hpoa", "babel_version": "2025sep1"},
                {"name": "ctkp", "babel_version": "2026jul22"},
                {"name": "ctd", "babel_version": "2025sep1"},
                {"name": "bad\nci tier 1: 2026jul22", "babel_version": None},
            ],
        },
    }

    def run(self, monkeypatch, tmp_path, *arguments):
        answers = {
            "https://r.example/": self.MIXED,
            "https://down.example/": {"tier_0": self.MIXED["tier_0"], "tier_1": {"error": "ConnectionError"}},
            None: None,
        }
        monkeypatch.setattr(feedback_triage, "fetch_graph_tiers", answers.__getitem__)
        targets_ini = tmp_path / "targets.ini"
        targets_ini.write_text(self.TARGETS_INI)
        return feedback_triage.main(["graphs", "--targets-ini", str(targets_ini), *arguments])

    def test_a_mixed_tier_names_the_graphs_on_each_release(self, monkeypatch, tmp_path, capsys):
        assert self.run(monkeypatch, tmp_path, "--target", "ci") == 0
        assert capsys.readouterr().out.splitlines() == [
            "ci tier 0: 2026jul22",
            "ci tier 1: 2026jul22 (1), 2025sep1 (2), unreadable (1)",
            "    2026jul22: ctkp",
            "    2025sep1: ctd, hpoa",
            "    unreadable: bad ci tier 1: 2026jul22",
        ]

    def test_every_target_with_a_retriever_is_the_default_and_an_unread_tier_fails(self, monkeypatch, tmp_path, capsys):
        assert self.run(monkeypatch, tmp_path) == 1
        out = capsys.readouterr().out
        assert "ci tier 0: 2026jul22" in out and "prod tier 1: could not be read (ConnectionError)" in out
        assert "exp" not in out

    def test_a_target_without_a_retriever_says_so_and_an_unknown_one_is_refused(self, monkeypatch, tmp_path, capsys):
        assert self.run(monkeypatch, tmp_path, "--target", "exp") == 0
        assert capsys.readouterr().out == "exp: no Retriever\n"
        with pytest.raises(ValueError, match="nowhere"):
            self.run(monkeypatch, tmp_path, "--target", "nowhere")


class TestExistingIssues:
    @pytest.fixture
    def searches(self, monkeypatch):
        """The queries made, with GitHub answering from {number: body}."""
        made, issues = [], {}

        def gh_json(*arguments):
            query = next(a for a in arguments if a.startswith("q="))
            made.append(query)
            terms = re.findall(r'"([^"]+)"', query)
            items = [
                {"number": n, "title": f"Issue {n}", "body": body}
                for n, body in issues.items()
                if any(term in body for term in terms)
            ]
            return {"items": items}

        monkeypatch.setattr(feedback_triage, "gh_json", gh_json)
        return made, issues

    def test_every_identifier_is_searched_for(self, searches):
        made, issues = searches
        curies = [f"EXAMPLE:{n}" for n in range(10, 40)]
        issues.update({3: "About EXAMPLE:39.", 2: "About EXAMPLE:10 and EXAMPLE:11.", 4: "About OTHER:1."})
        assert feedback_triage.existing_issues("example/widgets", curies) == [
            "example/widgets#2 Issue 2 (mentions EXAMPLE:10, EXAMPLE:11)",
            "example/widgets#3 Issue 3 (mentions EXAMPLE:39)",
        ]
        # GitHub refuses a query with more than five operators, and allows 30 searches a minute.
        assert len(made) == 5 and all(query.count(" OR ") <= 5 for query in made)
        assert all("is:issue" in query and "repo:example/widgets" in query for query in made)

    def test_long_identifiers_are_split_over_more_queries(self, searches):
        made, _issues = searches
        feedback_triage.existing_issues("example/widgets", [f"EXAMPLE:{n}{'x' * 90}" for n in range(6)])
        # GitHub refuses a query whose terms come to more than 256 characters.
        assert len(made) == 3

    def test_a_match_in_a_comment_is_listed_without_saying_which(self, monkeypatch):
        item = {"number": 5, "title": "Issue 5", "body": None}
        monkeypatch.setattr(feedback_triage, "gh_json", lambda *arguments: {"items": [item]})
        assert feedback_triage.existing_issues("example/widgets", ["EXAMPLE:1", "EXAMPLE:2"]) == [
            "example/widgets#5 Issue 5 (found by searching for EXAMPLE:1, EXAMPLE:2)"
        ]

    def test_a_search_that_github_did_not_finish_is_an_error_not_an_empty_answer(self, monkeypatch):
        answer = {"incomplete_results": True, "total_count": 0, "items": []}
        monkeypatch.setattr(feedback_triage, "gh_json", lambda *arguments: answer)
        with pytest.raises(RuntimeError, match="did not finish"):
            feedback_triage.existing_issues("example/widgets", ["EXAMPLE:1"])


class TestGroups:
    def test_finds_curies_and_obo_purls_in_a_report_and_little_else(self):
        text = (
            "CHEBI:131167 is not with UMLS:C3272847. See http://purl.obolibrary.org/obo/MONDO_0031219 "
            "and (PUBCHEM.COMPOUND:11552706). NOTE:this biolink:Disease width:100 at 10:45, https://example.org:8080/x"
        )
        assert feedback_triage.report_curies(text) == [
            "CHEBI:131167",
            "MONDO:0031219",
            "PUBCHEM.COMPOUND:11552706",
            "UMLS:C3272847",
        ]

    def test_a_long_run_of_letters_is_fast(self):
        assert feedback_triage.report_curies("a" * 200_000 + " CHEBI:1") == ["CHEBI:1"]

    def test_reports_sharing_an_identifier_or_a_linked_issue_form_a_group(self):
        rows = [
            {"number": 5, "curies": ["C:3"], "refs": []},
            {"number": 4, "curies": [], "refs": ["example/widgets#1"]},
            {"number": 3, "curies": ["B:2"], "refs": ["example/widgets#1"]},
            {"number": 2, "curies": ["A:1", "B:2"], "refs": []},
            {"number": 1, "curies": ["A:1"], "refs": []},
        ]
        feedback_triage.group_reports(rows)
        assert {row["number"]: row["group"] for row in rows} == {1: 1, 2: 1, 3: 1, 4: 1, 5: None}
        assert rows[0]["group_shares"] == [] and rows[4]["group_shares"] == ["A:1"]

    def test_next_claims_the_whole_group(self, tmp_path):
        rows = [
            {"number": 9, "state": "unanswered", "title": "i", "group": 7},
            {"number": 8, "state": "waiting", "title": "h", "group": 7},
            {"number": 7, "state": "unanswered", "title": "g", "group": 7},
            {"number": 6, "state": "unanswered", "title": "f", "group": None},
        ]
        claim(tmp_path, 8, "h", owner="other@laptop", now="2026-01-04T00:00:00Z", upstream="example/reports")
        first = next_unclaimed(rows, tmp_path)
        assert first["number"] == 9
        mates = feedback_triage.group_mates(rows, first, tmp_path)
        assert [(row["number"], holder) for row, holder in mates] == [(7, None), (8, "other@laptop")]


ISSUE_BODY = (
    "EXAMPLE:1 and EXAMPLE:2 are one drug in two cliques.\n\n"
    "https://translatorsri.github.io/babel-explorer/nodenorm/#curie=EXAMPLE%3A1&target=ci\n\n"
    "Also reported at https://github.com/example/reports/issues/7\n\n"
    "```yaml\nbabel_tests:\n  ResolvesWithType:\n    - ['biolink:Drug', 'EXAMPLE:1', 'EXAMPLE:2']\n```\n"
)


class TestIssueDrafts:
    def report(self):
        return issue(
            7,
            body="I searched for the drug and the list showed two entries which is really confusing to me\nhttps://ui.example.org/results?q=abc",
            comments=[comment("colleague", "2026-01-02T00:00:00Z", "same here")],
        )

    def problems(self, body, title="Identifiers should be merged", report=None):
        report = report or self.report()
        return feedback_triage.issue_problems(
            title, body, report=report, upstream="example/reports", me=ME, forbidden=[r"ui\.example\.org"]
        )

    def test_a_complete_draft_has_no_problems(self):
        assert self.problems(ISSUE_BODY) == []

    @pytest.mark.parametrize(
        "change, message",
        [
            (lambda b: b.replace("example/reports/issues/7", "example/reports/issues/8"), "link to the report"),
            (lambda b: b.replace("translatorsri.github.io/babel-explorer", "example.org"), "Babel Explorer link"),
            (lambda b: b.replace("babel_tests", "tests"), "no BabelTests"),
            (lambda b: b + "\nAs reporter said.", "names 'reporter'"),
            (lambda b: b + "\nSee https://ui.example.org/results?q=abc", "ui\\\\.example\\\\.org"),
            (
                lambda b: (
                    b + "\n> I searched for the drug and the list showed two entries which is really confusing to me"
                ),
                "quotes the report",
            ),
            (lambda b: b + "\n*Filed by x, without human review.*", "notice"),
        ],
    )
    def test_what_a_draft_may_not_be_filed_with(self, change, message):
        problems = self.problems(change(ISSUE_BODY))
        assert len(problems) == 1 and re.search(message, problems[0]), problems

    QUOTED = "My patient Bob takes this unusual drug every single day."

    @pytest.mark.parametrize(
        "report, draft",
        [
            # GitHub keeps a paragraph on one line, so comparing whole lines misses one sentence of it.
            (f"Hello there. {QUOTED} Please help.", QUOTED),
            (QUOTED, "Seen when my  patient **Bob** takes this unusual\ndrug every single day, on ci"),
            (QUOTED, "A patient Bob takes this unusual drug every single week"),
            (
                "It\u2019s wrong that the first result isn\u2019t the drug",
                "It's wrong that the first result isn't the drug",
            ),
            # Six words: too short for a run of eight, so only a whole sentence counts.
            (
                "Hello. Somebody mislabelled grandmother's favourite antihistamine yesterday. Bye.",
                "Somebody mislabelled grandmother's favourite antihistamine yesterday",
            ),
        ],
        ids=["sentence-of-a-paragraph", "reformatted", "part-of-a-sentence", "curly-quotes", "short-sentence"],
    )
    @pytest.mark.parametrize("where", ["body", "comment", "title"])
    def test_a_sentence_of_the_report_is_refused_wherever_it_was_and_wherever_it_went(self, report, draft, where):
        an_issue = issue(7)
        if where == "comment":
            an_issue["comments"] = [comment("colleague", "2026-01-02T00:00:00Z", report)]
        else:
            an_issue[where] = report
        for title, body in ((draft, ISSUE_BODY), ("Identifiers should be merged", ISSUE_BODY + "\n" + draft)):
            problems = self.problems(body, title=title, report=an_issue)
            assert len(problems) == 1 and "quotes the report" in problems[0], problems

    def test_the_maintainers_own_reply_may_say_what_an_issue_says(self):
        # A reply restates the issue it links, so the next issue about the report would share its words.
        an_issue = issue(7, comments=[comment(ME, "2026-01-02T00:00:00Z", self.QUOTED)])
        assert self.problems(ISSUE_BODY + "\n" + self.QUOTED, report=an_issue) == []
        an_issue["comments"].append(comment("colleague", "2026-01-03T00:00:00Z", self.QUOTED))
        assert len(self.problems(ISSUE_BODY + "\n" + self.QUOTED, report=an_issue)) == 1

    def test_links_identifiers_and_names_in_common_with_the_report_are_not_a_quotation(self):
        shared = (
            "https://translatorsri.github.io/babel-explorer/nodenorm/#curie=EXAMPLE%3A1&target=ci "
            "https://github.com/example/widgets/issues/12 EXAMPLE:1 EXAMPLE:2 EXAMPLE:3 EXAMPLE:4 EXAMPLE:5 "
            "EXAMPLE:6 EXAMPLE:7 EXAMPLE:8 N-(2,6-dimethylphenyl)-2-[4-[2-hydroxy-3-(2-methoxyphenoxy)propyl]-1-yl]acetamide"
        )
        assert self.problems(ISSUE_BODY + "\n" + shared, report=issue(7, body=f"Look at {shared}")) == []

    @pytest.mark.parametrize("draft", ["Jane Doe found two cliques.", "JANE  DOE", "From (jane doe)."])
    def test_the_reporters_real_name_is_refused(self, draft):
        an_issue = issue(7)
        an_issue["author"] = {"login": "jdoe42", "name": "Jane Doe"}
        for title, body in ((draft, ISSUE_BODY), ("Identifiers should be merged", ISSUE_BODY + "\n" + draft)):
            problems = self.problems(body, title=title, report=an_issue)
            assert len(problems) == 1 and "names 'Jane Doe'" in problems[0], problems
        assert self.problems(ISSUE_BODY + "\nJanet Doering is a gene label.", report=an_issue) == []

    @pytest.mark.parametrize(
        "name, draft, named",
        [
            ("Jane Q. Doe", "Jane found two cliques.", "'Jane'"),
            ("Jane Q. Doe", "Jane Doe reported it.", "'Jane', 'Doe'"),
            ("Jane Q. Doe", "Dr. Doe's example", "'Doe'"),
            ("jane doe", "Jane found two cliques.", "'Jane'"),
            ("JANE DOE", "Jane found two cliques.", "'Jane'"),
            ("Jane Roe-Doe", "Ms Doe found two cliques.", "'Doe'"),
            ("Jane O'Doe", "Seen by O'Doe", "'Doe'"),
        ],
    )
    def test_part_of_the_reporters_name_is_refused(self, name, draft, named):
        an_issue = issue(7)
        an_issue["author"] = {"login": "jdoe42", "name": name}
        problems = self.problems(ISSUE_BODY + "\n" + draft, report=an_issue)
        assert len(problems) == 1 and named in problems[0], problems

    def test_an_ordinary_word_that_is_also_part_of_a_name_is_not_refused(self):
        # Lower-case in the draft, or too short to tell from an abbreviation or an element.
        an_issue = issue(7)
        an_issue["author"] = {"login": "x42", "name": "Will van Li"}
        assert self.problems(ISSUE_BODY + "\nIt will be merged by a van with Li in it.", report=an_issue) == []

    def test_the_maintainers_own_name_and_an_empty_one_are_not_refused(self):
        an_issue = issue(7)
        an_issue["author"] = {"login": ME, "name": "Jane Doe"}
        assert self.problems(ISSUE_BODY + "\nJane Doe", report=an_issue) == []
        an_issue["author"] = {"login": "jdoe42", "name": ""}
        assert self.problems(ISSUE_BODY, report=an_issue) == []

    def test_the_curies_a_draft_tests(self):
        assert feedback_triage.draft_curies(ISSUE_BODY) == ["EXAMPLE:1", "EXAMPLE:2"]

    def test_spaces_around_a_parameter_do_not_hide_its_curie(self):
        # The assertion handlers strip them before running the test.
        assert feedback_triage.draft_curies("{{BabelTest|" + "Resolves | CHEBI:1 |CHEBI:2\t}}") == [
            "CHEBI:1",
            "CHEBI:2",
        ]

    def test_a_placeholder_is_about_the_curies_in_the_drafts_text(self):
        needed = "{{BabelTest|" + "Needed}}"
        assert feedback_triage.draft_curies(f"Which type should CHEBI:15365 be?\n{needed}") == ["CHEBI:15365"]
        both = f"Which type should CHEBI:15365 be?\n{needed}\n" + "{{BabelTest|" + "Resolves|CHEBI:1}}"
        assert feedback_triage.draft_curies(both) == ["CHEBI:1", "CHEBI:15365"]
        # With a test for each, the text may mention others only for comparison.
        assert feedback_triage.draft_curies("Unlike CHEBI:2. {{BabelTest|" + "Resolves|CHEBI:1}}") == ["CHEBI:1"]

    def test_another_entry_about_the_same_identifier_is_an_overlap(self):
        mine = {"feedback": 7, "curies": ["EXAMPLE:1"]}
        other = {"feedback": 9, "curies": ["EXAMPLE:2", "OTHER:5"], "babel_issues": [{"issue": "example/widgets#3"}]}
        unrelated = {"feedback": 10, "curies": ["OTHER:5"]}
        overlaps = feedback_triage.overlapping_entries(["EXAMPLE:1", "EXAMPLE:2"], [mine, other, unrelated], 7)
        assert len(overlaps) == 1 and "queue/9.yaml" in overlaps[0] and "example/widgets#3" in overlaps[0]


class TestFileIssue(TestTriageClone):
    CONFIG = TestTriageClone.CONFIG + "file_unasked: [example/widgets]\nforbidden_in_issues: ['ui\\.example\\.org']\n"
    TABLE = {"EXAMPLE:1": {"type": ["biolink:Drug"]}, "EXAMPLE:2": {"type": ["biolink:SmallMolecule"]}}

    @pytest.fixture
    def filing(self, clone, monkeypatch):
        """A clone with report 7 claimed, and GitHub replaced by a recorder."""
        claim(clone, 7, "Report 7", owner="one@laptop", now="2026-01-04T00:00:00Z", upstream="example/reports")
        created = []

        def create_issue(repository, title, body, labels):
            created.append({"repository": repository, "title": title, "body": body, "labels": labels})
            return {"number": 40 + len(created), "id": 1000 + len(created)}

        monkeypatch.setattr(feedback_triage, "create_issue", create_issue)
        monkeypatch.setattr(feedback_triage, "fetch_report", lambda upstream, number: TestIssueDrafts().report())
        monkeypatch.setattr(feedback_triage, "existing_issues", lambda repository, curies: [])
        monkeypatch.setattr(
            feedback_triage, "add_sub_issue", lambda repository, parent, issue_id: created.append(parent)
        )
        return clone, created

    def file(self, clone, table=None, **changes):
        arguments = {
            "number": 7,
            "repository": "example/widgets",
            "title": "Identifiers should be merged",
            "body": ISSUE_BODY,
            "agent": "a test agent",
            "services": {"ci": (FakeNodeNorm(self.TABLE if table is None else table), None)},
        }
        arguments.update(changes)
        return feedback_triage.file_issue(clone, parse_config(self.CONFIG), **arguments)

    def test_files_the_issue_with_the_notice_last_and_records_it_in_the_entry(self, filing):
        clone, created = filing
        assert self.file(clone, parent=30, labels=["bug"]) == "example/widgets#41"
        assert created[0]["labels"] == ["bug"] and created[1] == 30
        assert (
            created[0]["body"]
            .rstrip()
            .endswith(
                "*Filed by a test agent from the report linked above, without human review. "
                "Delete this notice once a maintainer has checked the issue.*"
            )
        )
        entry = load_entry(clone / "queue" / "7.yaml")
        assert entry["babel_issues"] == [
            {
                "issue": "example/widgets#41",
                "url": "https://github.com/example/widgets/issues/41",
                "filed_by": "agent",
                "note": "Sub-issue of example/widgets#30.",
            }
        ]
        assert entry["curies"] == ["EXAMPLE:1", "EXAMPLE:2"]

    @pytest.mark.parametrize(
        "changes, message",
        [
            ({"number": 8}, "claim it first"),
            ({"repository": "example/elsewhere"}, "ask first"),
            ({"body": ISSUE_BODY.replace("example/reports/issues/7", "x")}, "link to the report"),
            (
                {"table": {"EXAMPLE:1": {"type": ["biolink:Drug"]}, "EXAMPLE:2": {"type": ["biolink:Drug"]}}},
                # Passing can be a conflation's doing, so the refusal must not just say "fixed".
                "pass on ci.*conflation both on.*conflations=none",
            ),
            ({"services": {"dev": (FakeNodeNorm({}), None)}}, "were not run on ci"),
            ({"body": ISSUE_BODY.replace("'biolink:Drug', 'EXAMPLE:1', 'EXAMPLE:2'", "'biolink:Drug'")}, "rejected"),
            (
                {
                    "body": ISSUE_BODY.split("```")[0].replace("EXAMPLE:1 and EXAMPLE:2", "Two")
                    + "{{BabelTest|"
                    + "Needed}}"
                },
                "names no CURIE",
            ),
        ],
    )
    def test_refuses_and_files_nothing(self, filing, changes, message):
        clone, created = filing
        with pytest.raises(ValueError, match=message):
            self.file(clone, **changes)
        assert created == []

    def test_the_same_report_filing_twice_for_one_identifier_is_refused(self, filing):
        # A rerun after a failed push, say: GitHub's search does not show the first issue for a minute.
        clone, created = filing
        self.file(clone)
        with pytest.raises(ValueError, match=r"queue/7\.yaml already records example/widgets#41"):
            self.file(clone)
        assert len(created) == 1
        other = ISSUE_BODY.replace("EXAMPLE:", "OTHER:")
        assert self.file(clone, body=other, table={}) == "example/widgets#42"
        assert self.file(clone, allow_overlap=True) == "example/widgets#43"

    def test_an_issue_is_announced_even_if_the_push_then_fails(self, filing, monkeypatch, capsys, tmp_path):
        clone, created = filing
        (clone / "config.yaml").write_text(self.CONFIG)
        draft = tmp_path / "draft.md"
        draft.write_text(ISSUE_BODY)
        services = {"ci": (FakeNodeNorm(self.TABLE), None)}
        monkeypatch.setattr(feedback_triage, "target_services", lambda targets, targets_ini: services)

        def fail(triage_dir, message):
            raise RuntimeError("git commit failed")

        monkeypatch.setattr(feedback_triage, "commit_and_push", fail)
        arguments = ["--repo", "example/widgets", "--title", "T", "--body-file", str(draft), "--agent", "a"]
        with pytest.raises(RuntimeError, match="git commit failed"):
            feedback_triage.main(["--dir", str(clone), "file-issue", "7", *arguments])
        assert "Filed https://github.com/example/widgets/issues/41" in capsys.readouterr().out and len(created) == 1

    def drafted_with_work(self, clone):
        rows = [
            {"number": 7, "title": "Report 7", "url": "u", "state": "unanswered", "refs": [], "agent_triaged": False}
        ]
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": rows}))
        row = {
            "issue": "example/widgets#41",
            "url": "https://github.com/example/widgets/issues/41",
            "filed_by": "agent",
        }
        entry = TestEntries().drafted(owner="one@laptop", curies=["EXAMPLE:1"], babel_issues=[row])
        TestEntries().write(clone, entry, reply="The drafted reply.\n")

    def test_release_keep_sets_the_work_aside_and_the_next_claim_starts_from_it(self, clone, capsys):
        self.drafted_with_work(clone)
        assert feedback_triage.main(["--dir", str(clone), "release", "--keep", "7"]) == 0
        queue = clone / "queue"
        assert not (queue / "7.yaml").exists() and not (queue / "7.reply.md").exists()
        assert (queue / "released" / "7.yaml").is_file() and (queue / "released" / "7.reply.md").is_file()
        assert "released" in (clone / "README.md").read_text()

        assert feedback_triage.main(["--dir", str(clone), "next", "--owner", "two@desktop"]) == 0
        assert "Earlier work on #7" in capsys.readouterr().out
        entry = load_entry(queue / "7.yaml", upstream="example/reports")
        assert (entry["state"], entry["owner"]) == ("claimed", "two@desktop")
        assert entry["babel_issues"][0]["issue"] == "example/widgets#41" and entry["verdict"] == "babel"
        assert (queue / "7.reply.md").read_text() == "The drafted reply.\n"
        assert not (queue / "released").exists() or not any((queue / "released").iterdir())

    def test_survey_moves_a_released_entry_to_waiting_once_its_reply_is_posted(self, clone, monkeypatch):
        released = clone / "queue" / "released"
        released.mkdir(parents=True)
        for number in (7, 8):
            (released / f"{number}.yaml").write_text(yaml.safe_dump(TestEntries().drafted(feedback=number)))
            (released / f"{number}.reply.md").write_text("A reply.\n")
        posted = issue(7, updated="2026-01-06T00:00:00Z", comments=[comment(ME, "2026-01-06T00:00:00Z")])
        monkeypatch.setattr(feedback_triage, "fetch_reports", lambda config: [posted, issue(8)])
        monkeypatch.setattr(feedback_triage, "fetch_linked", lambda refs, upstream: {})
        rows, messages = feedback_triage.survey(clone, parse_config(self.CONFIG))
        assert messages == ["#7: reply posted, released entry moved to queue/waiting/"]
        assert sorted(path.name for path in released.iterdir()) == ["8.reply.md", "8.yaml"]
        assert load_entry(clone / "queue" / "waiting" / "7.yaml")["waiting_for"] == "detail"
        assert "released" in (clone / "README.md").read_text()

    def test_survey_moves_a_released_claim_to_waiting_too(self, clone, monkeypatch):
        # Left in queue/released/, it would be handed out before every report nobody has answered.
        for number in (7, 8):
            TestWaiting().write(
                clone, TestEntries().claimed(feedback=number, url=issue(number)["url"]), "queue/released"
            )
        before = comment(ME, "2026-01-03T00:00:00Z", number=8)  # answered before the claim, not since
        reports = [issue(7, comments=[comment(ME, "2026-01-06T00:00:00Z")]), issue(8, comments=[before])]
        monkeypatch.setattr(feedback_triage, "fetch_reports", lambda config: reports)
        monkeypatch.setattr(feedback_triage, "fetch_linked", lambda refs, upstream: {})
        _rows, messages = feedback_triage.survey(clone, parse_config(self.CONFIG))
        assert messages == ["#7: reply posted, released entry moved to queue/waiting/"]
        assert [entry["feedback"] for entry in feedback_triage.read_released(clone)] == [8]
        assert [entry["feedback"] for entry in feedback_triage.read_waiting(clone)] == [7]

    @pytest.mark.parametrize("folder", ["queue", "queue/released"])
    def test_a_triage_agents_comment_from_my_account_does_not_post_the_reply(self, clone, monkeypatch, folder):
        # Taken for the answer, it would move the entry out of review with its reply never posted.
        (clone / "config.yaml").write_text(self.CONFIG + "agent_markers: [made by a robot]\n")
        config = parse_config((clone / "config.yaml").read_text())
        path = TestWaiting().write(clone, TestEntries().drafted(), folder)
        path.with_name("7.reply.md").write_text("The drafted reply.\n")
        agent = comment(ME, "2026-01-06T00:00:00Z", "NOTE: Made by a robot")
        comments = [agent]
        monkeypatch.setattr(
            feedback_triage,
            "fetch_reports",
            lambda config: [issue(7, comments=comments, updated="2026-01-06T00:00:00Z")],
        )
        monkeypatch.setattr(feedback_triage, "fetch_linked", lambda refs, upstream: {})
        feedback_triage.survey(clone, config)
        assert path.is_file() and not (clone / "queue" / "waiting").exists()
        # The maintainer's own comment is still the answer, with the agent's after it or not.
        answer = comment(ME, "2026-01-05T12:00:00Z", "Tracked.")
        comments.insert(0, answer)
        feedback_triage.survey(clone, config)
        (entry,) = feedback_triage.read_waiting(clone)
        assert (entry["posted"], entry["posted_at"]) == (answer["url"], answer["createdAt"])

    def test_a_confirmation_that_it_is_fixed_brings_the_report_back(self, clone, monkeypatch):
        # A 'fixed' reply asks the reporter to confirm, and "thanks, works now" is the go-ahead to close it.
        self.drafted_with_work(clone)
        path = clone / "queue" / "7.yaml"
        path.write_text(yaml.safe_dump({**yaml.safe_load(path.read_text()), "verdict": "fixed"}))
        comments = [comment(ME, "2026-01-06T00:00:00Z", "Fixed by example/widgets#41. Does it work for you?")]
        monkeypatch.setattr(feedback_triage, "fetch_reports", lambda config: [issue(7, comments=comments)])
        closed = {"state": "closed", "closed_at": "2026-01-05T00:00:00Z"}
        monkeypatch.setattr(feedback_triage, "fetch_linked", lambda refs, upstream: {r: closed for r in refs})
        config = parse_config(self.CONFIG)
        rows, _messages = feedback_triage.survey(clone, config)
        assert rows[0]["state"] == "waiting"
        assert load_entry(clone / "queue" / "waiting" / "7.yaml")["waiting_for"] == "detail"
        comments.append(comment("reporter", "2026-01-07T00:00:00Z", "Thanks, works now!"))
        rows, _messages = feedback_triage.survey(clone, config)
        assert rows[0]["state"] == "follow-up"

    def surveyed(self, clone, monkeypatch, comments, linked):
        """A function that surveys report 7 as *comments* and *linked* are when it is called."""
        monkeypatch.setattr(feedback_triage, "fetch_reports", lambda config: [issue(7, comments=comments)])
        monkeypatch.setattr(
            feedback_triage, "fetch_linked", lambda refs, upstream: {r: linked[r] for r in refs if r in linked}
        )
        return lambda: feedback_triage.survey(clone, parse_config(self.CONFIG))[0][0]

    def test_works_now_brings_back_a_report_that_first_waited_for_the_fix(self, clone, monkeypatch):
        self.drafted_with_work(clone)
        comments = [comment(ME, "2026-01-06T00:00:00Z", "Tracked in example/widgets#41")]
        linked = {"example/widgets#41": {"state": "open"}}
        survey = self.surveyed(clone, monkeypatch, comments, linked)
        assert survey()["queue"] == "waiting for a fix"
        linked["example/widgets#41"] = {"state": "closed", "closed_at": "2026-01-08T00:00:00Z"}
        assert survey()["state"] == "all-linked-closed"

        claim(clone, 7, "Report 7", owner="two@desktop", now="2026-01-09T00:00:00Z", upstream="example/reports")
        path = clone / "queue" / "7.yaml"
        draft = {"state": "drafted", "verdict": "fixed", "seen": "2026-01-09T00:00:00Z"}
        path.write_text(yaml.safe_dump({**yaml.safe_load(path.read_text()), **draft}))
        path.with_name("7.reply.md").write_text("It is fixed. Does it work for you?\n")
        comments.append(comment(ME, "2026-01-10T00:00:00Z", "It is fixed. Does it work for you?"))
        assert (survey()["state"], survey()["queue"]) == ("waiting", "waiting for a detail")
        comments.append(comment("reporter", "2026-01-11T00:00:00Z", "Thanks, works now"))
        assert survey()["state"] == "follow-up"

    @pytest.mark.parametrize("filed", ["example/widgets#41", "other/tracker#5"])
    def test_an_issue_only_the_entry_links_brings_the_report_back_when_it_closes(self, clone, monkeypatch, filed):
        # The maintainer took the link out of the reply, or the issue is not in a component repository.
        self.drafted_with_work(clone)
        path = clone / "queue" / "7.yaml"
        row = {"issue": filed, "url": feedback_triage.issue_url(filed), "filed_by": "existing"}
        path.write_text(yaml.safe_dump({**yaml.safe_load(path.read_text()), "babel_issues": [row]}))
        comments = [comment(ME, "2026-01-06T00:00:00Z", "We are on it.")]
        linked = {filed: {"state": "open"}}
        survey = self.surveyed(clone, monkeypatch, comments, linked)
        assert survey()["state"] == "waiting"
        linked[filed] = {"state": "closed", "closed_at": "2026-01-08T00:00:00Z"}
        assert (survey()["state"], survey()["refs"]) == ("all-linked-closed", [filed])

        # `wait` recomputes the row with the same issues, reading one the survey did not.
        data = json.loads((clone / "survey.json").read_text())
        data["reports"][0]["linked"] = {}
        (clone / "survey.json").write_text(json.dumps(data))
        feedback_triage.refresh_row(clone, parse_config(self.CONFIG), issue(7, comments=comments), ME)
        assert json.loads((clone / "survey.json").read_text())["reports"][0]["state"] == "all-linked-closed"

    def test_a_broad_parent_only_the_entry_records_does_not_keep_a_fixed_report_waiting(self, clone, monkeypatch):
        self.drafted_with_work(clone)
        path = clone / "queue" / "7.yaml"
        entry = yaml.safe_load(path.read_text())
        parent = {"issue": "example/widgets#30", "url": "https://github.com/example/widgets/issues/30"}
        entry["babel_issues"].append({**parent, "filed_by": "existing", "note": "Parent of #41."})
        path.write_text(yaml.safe_dump(entry))
        comments = [comment(ME, "2026-01-06T00:00:00Z", "Tracked in example/widgets#41")]
        linked = {"example/widgets#41": {"state": "open"}, "example/widgets#30": {"state": "open"}}
        survey = self.surveyed(clone, monkeypatch, comments, linked)
        assert survey()["state"] == "waiting"
        linked["example/widgets#41"] = {"state": "closed", "closed_at": "2026-01-08T00:00:00Z"}
        assert survey()["state"] == "all-linked-closed"

    def test_a_survey_while_an_answered_report_is_claimed_finds_the_state_it_had(self, clone, monkeypatch):
        # Otherwise giving the claim back leaves the wrong state, and `next` hands the report out.
        TestWaiting().write(clone, TestWaiting().waiting_entry())
        comments = [
            comment(ME, "2026-01-02T00:00:00Z", "Tracked in example/widgets#12"),
            comment("colleague", "2026-01-03T00:00:00Z", "Marked read: https://x.org"),
            comment("reporter", "2026-01-04T00:00:00Z", "Thanks!"),
        ]
        survey = self.surveyed(clone, monkeypatch, comments, {"example/widgets#12": {"state": "open"}})
        claim(clone, 7, "Report 7", owner="one@laptop", now="2026-01-05T00:00:00Z", upstream="example/reports")
        row = survey()
        assert (row["state"], row["acknowledgements"], row["queue"]) == ("waiting", 1, "claimed")
        feedback_triage.release(clone, 7, keep=False)
        assert next_unclaimed([row], clone) is None

    def test_wait_on_released_work_waits_for_what_it_did_before_unless_answered_since(self, clone):
        answer = comment(ME, "2026-01-02T00:00:00Z", "Tracked in example/widgets#12")
        before = TestWaiting().waiting_entry(posted=answer["url"], waiting_for="detail")
        for comments, expected in (
            ([answer], "detail"),
            ([answer, comment(ME, "2026-01-06T00:00:00Z", "See the issue.")], "fix"),
        ):
            TestWaiting().write(clone, before)
            claim(clone, 7, "Report 7", owner="one@laptop", now="2026-01-05T00:00:00Z", upstream="example/reports")
            feedback_triage.release(clone, 7, keep=True)
            self.wait(clone, issue(7, comments=comments), waiting_for=None)
            assert load_entry(clone / "queue" / "waiting" / "7.yaml")["waiting_for"] == expected

    def test_what_the_entry_says_it_waits_for_wins_over_its_verdict(self, tmp_path):
        path = TestEntries().write(tmp_path, TestEntries().drafted(verdict="fixed", waiting_for="fix"))
        answer = comment(ME, "2026-01-06T00:00:00Z")
        moved = to_waiting(tmp_path, path, load_entry(path), answer, seen_through=answer["createdAt"], refs=[])
        assert load_entry(moved)["waiting_for"] == "fix"

    def test_after_the_answer_an_acknowledgement_keeps_it_waiting_and_a_retest_brings_it_back(self, clone, monkeypatch):
        self.drafted_with_work(clone)
        answer = comment(ME, "2026-01-06T00:00:00Z", "Tracked in example/widgets#41")
        thanks = comment("reporter", "2026-01-07T00:00:00Z", THANKS)
        retest = comment("reporter", "2026-01-08T00:00:00Z", "Still broken: https://ui.example.org/r?q=2")
        reports = {"now": [issue(7, comments=[answer], updated="2026-01-06T00:00:00Z")]}
        monkeypatch.setattr(feedback_triage, "fetch_reports", lambda config: reports["now"])
        monkeypatch.setattr(
            feedback_triage, "fetch_linked", lambda refs, upstream: {r: {"state": "open"} for r in refs}
        )
        config = parse_config(self.CONFIG)

        feedback_triage.survey(clone, config)
        assert load_entry(clone / "queue" / "waiting" / "7.yaml")["waiting_for"] == "fix"
        reports["now"] = [issue(7, comments=[answer, thanks], updated="2026-01-07T00:00:00Z")]
        rows, messages = feedback_triage.survey(clone, config)
        assert (rows[0]["state"], rows[0]["acknowledgements"], messages) == ("waiting", 1, [])
        assert "1 acknowledgement(s) since, not counted" in (clone / "survey.md").read_text()

        reports["now"] = [issue(7, comments=[answer, thanks, retest], updated="2026-01-08T00:00:00Z")]
        rows, messages = feedback_triage.survey(clone, config)
        assert rows[0]["state"] == "follow-up" and messages == ["#7: answered, and now follow-up"]
        assert "**follow-up**" in (clone / "README.md").read_text()
        assert next_unclaimed(rows, clone)["number"] == 7

    def wait(self, clone, report, **arguments):
        return feedback_triage.wait(clone, report, parse_config(self.CONFIG), me=ME, **arguments)

    def test_wait_takes_in_a_report_answered_before_the_queue_existed(self, clone):
        answer = comment(ME, "2026-01-02T00:00:00Z", "Tracked in example/widgets#12")
        colleague = comment("colleague", "2026-01-03T00:00:00Z", "A long thread about it, see https://x.org")
        message = self.wait(clone, issue(7, comments=[answer, colleague]), waiting_for=None)
        assert message == "added to queue/waiting/, waiting for a fix"
        entry = load_entry(clone / "queue" / "waiting" / "7.yaml", upstream="example/reports")
        assert (entry["posted"], entry["posted_at"]) == (answer["url"], "2026-01-02T00:00:00Z")
        assert entry["seen_through"] == "2026-01-03T00:00:00Z" and "verdict" not in entry

    def test_wait_again_marks_later_comments_read(self, clone):
        answer = comment(ME, "2026-01-02T00:00:00Z", "Which identifier?")
        self.wait(clone, issue(7, comments=[answer]), waiting_for="detail")
        later = comment("reporter", "2026-01-04T00:00:00Z", "Nothing more from me, thanks")
        assert self.wait(clone, issue(7, comments=[answer, later]), waiting_for="fix") == (
            "read through 2026-01-04T00:00:00Z, waiting for a fix"
        )
        assert load_entry(clone / "queue" / "waiting" / "7.yaml")["seen_through"] == "2026-01-04T00:00:00Z"

    def test_wait_keeps_a_drafted_entrys_work(self, clone):
        self.drafted_with_work(clone)
        answer = comment(ME, "2026-01-02T00:00:00Z", "An earlier answer.")
        assert self.wait(clone, issue(7, comments=[answer]), waiting_for=None).startswith("moved queue/7.yaml")
        entry = load_entry(clone / "queue" / "waiting" / "7.yaml")
        assert entry["babel_issues"][0]["issue"] == "example/widgets#41" and entry["waiting_for"] == "fix"
        assert not (clone / "queue" / "7.yaml").exists() and not (clone / "queue" / "7.reply.md").exists()
        assert (clone / "queue" / "waiting" / "7.reply.md").read_text() == "The drafted reply.\n"

    @pytest.mark.parametrize("work", [{"verdict": "babel", "summary": "Two that should be one."}, {"verdict": "babel"}])
    def test_wait_takes_in_released_work_that_was_never_drafted(self, clone, work):
        # A claim restored from queue/waiting/ has a verdict and no 'seen', which waiting entries need.
        released = clone / "queue" / "released"
        released.mkdir(parents=True)
        (released / "7.yaml").write_text(yaml.safe_dump(TestEntries().claimed(**work)))
        self.wait(clone, issue(7, comments=[comment(ME, "2026-01-02T00:00:00Z")]), waiting_for=None)
        (entry,) = feedback_triage.read_waiting(clone)
        assert entry["verdict"] == "babel" and entry["seen"] == "2026-01-02T00:00:00Z"
        assert not (released / "7.yaml").exists()

    def test_an_entry_that_cannot_wait_is_left_where_it_was(self, tmp_path):
        path = TestEntries().write(tmp_path, TestEntries().drafted())
        answer = {"url": "https://github.com/example/reports/issues/7#issuecomment-9", "createdAt": "yesterday"}
        with pytest.raises(ValueError, match="posted_at"):
            to_waiting(tmp_path, path, load_entry(path), answer, seen_through="2026-01-07T00:00:00Z", refs=[])
        assert load_entry(path)["state"] == "drafted"
        assert not list((tmp_path / "queue").glob("waiting/*"))

    @pytest.mark.parametrize("name", ["Example/Reports", "example/renamed-reports"])
    def test_an_answer_is_recorded_under_the_trackers_configured_name(self, clone, monkeypatch, name):
        # GitHub gives a comment's link in its own spelling, or under a renamed tracker's new name.
        # The entry keeps the configured one, which GitHub redirects and every later check expects.
        TestEntries().write(clone, TestEntries().drafted())
        answer = comment(ME, "2026-01-06T00:00:00Z", "Tracked in example/widgets#12")
        answer["url"] = answer["url"].replace("example/reports", name)
        monkeypatch.setattr(feedback_triage, "fetch_reports", lambda config: [issue(7, comments=[answer])])
        monkeypatch.setattr(feedback_triage, "fetch_linked", lambda refs, upstream: {})
        posted = "https://github.com/example/reports/issues/7#issuecomment-20260106000000"
        feedback_triage.survey(clone, parse_config(self.CONFIG))
        assert [entry["posted"] for entry in feedback_triage.read_waiting(clone)] == [posted]
        self.wait(clone, issue(7, comments=[answer]), waiting_for=None)
        assert [entry["posted"] for entry in feedback_triage.read_waiting(clone)] == [posted]

    def test_releasing_a_claim_whose_issue_cannot_be_read_changes_nothing(self, clone):
        TestEntries().write(clone, TestEntries().claimed(babel_issues=[{"issue": "example/widgets#1"}]), reply=None)
        with pytest.raises(SystemExit, match="url: https://github.com/example/widgets/issues/1"):
            feedback_triage.main(["--dir", str(clone), "release", "--keep", "7"])
        assert (clone / "queue" / "7.yaml").is_file() and not (clone / "queue" / "released").exists()

    def test_wait_refuses_a_claimed_or_unanswered_report_and_changes_nothing(self, clone, monkeypatch):
        claim(clone, 7, "Report 7", owner="one@laptop", now="2026-01-04T00:00:00Z", upstream="example/reports")
        reports = {
            7: issue(7, comments=[comment(ME, "2026-01-02T00:00:00Z")]),
            8: issue(8, comments=[comment("reporter", "2026-01-02T00:00:00Z")]),
            9: issue(9, comments=[comment(ME, "2026-01-02T00:00:00Z", number=9)]),
        }
        monkeypatch.setattr(feedback_triage, "fetch_report", lambda upstream, number: reports[number])
        with pytest.raises(SystemExit) as refusal:
            feedback_triage.main(["--dir", str(clone), "wait", "9", "8", "7"])
        assert "#8 has no answer" in str(refusal.value) and "#7 is claimed by one@laptop" in str(refusal.value)
        assert not (clone / "queue" / "waiting").exists()

    def test_wait_from_the_command_line_updates_the_survey_and_the_index(self, clone, monkeypatch, capsys):
        answer = comment(ME, "2026-01-02T00:00:00Z", "Tracked in example/widgets#12")
        thanks = comment("reporter", "2026-01-03T00:00:00Z", "A long reply with a link https://x.org")
        rows = [
            {
                "number": 7,
                "title": "Report 7",
                "url": "u",
                "updatedAt": "2026-01-03T00:00:00Z",
                "state": "follow-up",
                "refs": ["example/widgets#12"],
                "linked": {"example/widgets#12": {"state": "open"}},
                "others_since_me": 1,
                "agent_triaged": False,
            }
        ]
        (clone / "survey.json").write_text(json.dumps({"read": "2026-01-04T00:00:00Z", "reports": rows}))
        monkeypatch.setattr(
            feedback_triage, "fetch_report", lambda upstream, number: issue(7, comments=[answer, thanks])
        )
        assert feedback_triage.main(["--dir", str(clone), "wait", "7"]) == 0
        assert "#7: added to queue/waiting/, waiting for a fix" in capsys.readouterr().out
        row = json.loads((clone / "survey.json").read_text())["reports"][0]
        assert (row["state"], row["queue"]) == ("waiting", "waiting for a fix")
        assert "queue/waiting/7.yaml" in (clone / "README.md").read_text() and self.remote_head(clone)

    def test_wait_refuses_a_comment_newer_than_the_survey_the_maintainer_read(self, clone, monkeypatch):
        # Marked read unseen, "it is still broken" would never bring the report back.
        self.write_survey(clone, "2026-01-04T00:00:00Z", self.survey_row(7, updatedAt="2026-01-03T00:00:00Z"))
        comments = [comment(ME, "2026-01-02T00:00:00Z"), comment("reporter", "2026-01-03T00:00:00Z", "Thanks")]
        monkeypatch.setattr(feedback_triage, "fetch_report", lambda upstream, number: issue(7, comments=comments))
        comments.append(comment("reporter", "2026-01-05T00:00:00Z", "Actually it is still broken"))
        with pytest.raises(SystemExit, match="1 comment.* since the last survey.*2026-01-05T00:00:00Z") as refusal:
            feedback_triage.main(["--dir", str(clone), "wait", "7"])
        assert comments[-1]["url"] in str(refusal.value) and "'survey'" in str(refusal.value)
        assert not (clone / "queue" / "waiting").exists()

        # The maintainer's own comment since then is one they have read.
        comments[-1] = comment(ME, "2026-01-05T00:00:00Z", "No answer needed.")
        assert feedback_triage.main(["--dir", str(clone), "wait", "7"]) == 0

    def test_wait_refuses_a_report_the_last_survey_does_not_have(self, clone, monkeypatch):
        answered = issue(7, comments=[comment(ME, "2026-01-02T00:00:00Z")])
        monkeypatch.setattr(feedback_triage, "fetch_report", lambda upstream, number: answered)
        with pytest.raises(SystemExit, match="#7 is not in the last survey"):
            feedback_triage.main(["--dir", str(clone), "wait", "7"])
        assert not (clone / "queue" / "waiting").exists()

    def test_status_counts_waiting_entries_by_what_they_wait_for(self, clone, capsys):
        for number, what in ((7, "fix"), (8, "fix"), (9, "detail")):
            TestWaiting().write(
                clone,
                TestWaiting().waiting_entry(
                    feedback=number,
                    waiting_for=what,
                    url=f"https://github.com/example/reports/issues/{number}",
                    posted=f"https://github.com/example/reports/issues/{number}#issuecomment-1",
                ),
            )
        assert feedback_triage.main(["--dir", str(clone), "status"]) == 0
        assert "Answered and waiting: 3 (2 for a fix, 1 for a detail)" in capsys.readouterr().out

    def test_a_waiting_entry_still_counts_as_an_overlap(self, filing):
        clone, created = filing
        TestWaiting().write(
            clone,
            {
                **TestWaiting().waiting_entry(feedback=9, curies=["EXAMPLE:1"]),
                "url": "https://github.com/example/reports/issues/9",
                "posted": "https://github.com/example/reports/issues/9#issuecomment-1",
            },
        )
        with pytest.raises(ValueError, match="queue/waiting/9.yaml"):
            self.file(clone)
        assert created == []

    def test_an_entry_another_computer_pushed_during_the_checks_is_an_overlap(self, filing, monkeypatch, tmp_path):
        clone, created = filing
        feedback_triage.commit_and_push(clone, "First")
        other = self.second_clone(clone, tmp_path)

        def existing_issues(repository, curies):
            # GitHub's search does not show the issue the other computer has just filed.
            TestEntries().write(other, TestEntries().drafted(feedback=9, curies=["EXAMPLE:1"]), number=9)
            feedback_triage.commit_and_push(other, "File example/widgets#40 for #9")
            return []

        monkeypatch.setattr(feedback_triage, "existing_issues", existing_issues)
        with pytest.raises(ValueError, match=r"queue/9\.yaml also involves EXAMPLE:1"):
            self.file(clone)
        assert created == []

    def test_a_claim_released_elsewhere_during_the_checks_files_nothing(self, filing, monkeypatch, tmp_path):
        clone, created = filing
        feedback_triage.commit_and_push(clone, "First")
        other = self.second_clone(clone, tmp_path)

        def existing_issues(repository, curies):
            feedback_triage.release(other, 7, keep=False)
            feedback_triage.commit_and_push(other, "Release #7")
            return []

        monkeypatch.setattr(feedback_triage, "existing_issues", existing_issues)
        with pytest.raises(ValueError, match="claim it first"):
            self.file(clone)
        assert created == []

    @pytest.mark.parametrize("work", [{"verdict": "fixed"}, {"check": ["Both."]}, {"actions": [TestEntries.ACTION]}])
    def test_a_plain_release_of_any_work_is_refused(self, tmp_path, work):
        TestEntries().write(tmp_path, TestEntries().claimed(**work), reply=None)
        assert "--keep" in feedback_triage.release_problem(tmp_path, 7, keep=False)
        TestEntries().write(tmp_path, TestEntries().claimed(), reply=None)
        assert feedback_triage.release_problem(tmp_path, 7, keep=False) is None

    def test_a_plain_release_of_drafted_work_is_refused_and_points_to_keep(self, clone):
        self.drafted_with_work(clone)
        with pytest.raises(SystemExit, match="--keep"):
            feedback_triage.main(["--dir", str(clone), "release", "7"])
        assert (clone / "queue" / "7.yaml").is_file()

    def test_a_released_entry_still_counts_as_an_overlap(self, filing):
        clone, created = filing
        released = clone / "queue" / "released"
        released.mkdir(parents=True)
        other = TestEntries().drafted(feedback=9, curies=["EXAMPLE:2"])
        (released / "9.yaml").write_text(yaml.safe_dump(other))
        (released / "9.reply.md").write_text("A reply.\n")
        with pytest.raises(ValueError, match="queue/released/9.yaml"):
            self.file(clone)
        assert created == []

    def test_refuses_when_another_entry_or_an_open_issue_covers_the_same_identifiers(self, filing, monkeypatch):
        clone, created = filing
        monkeypatch.setattr(
            feedback_triage, "existing_issues", lambda repository, curies: ["example/widgets#3 Old one"]
        )
        with pytest.raises(ValueError, match="example/widgets#3 Old one"):
            self.file(clone)
        assert created == []
        assert self.file(clone, allow_overlap=True) == "example/widgets#41"
