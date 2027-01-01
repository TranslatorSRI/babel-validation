"""Unit tests for what the tools do with links in issue text before writing it to a file. Every ID
here is made up."""

import json
import time

import pytest

from babel_validation.tools.links import PLACEHOLDER, link_warnings, without_google_links

pytestmark = pytest.mark.unit

FAKE_ID = "FAKE_SHEET_ID_0123456789"


@pytest.mark.parametrize(
    "link",
    [
        f"https://docs.google.com/spreadsheets/d/{FAKE_ID}/edit?gid=0#gid=0",
        f"http://docs.google.com/spreadsheets/u/0/d/{FAKE_ID}",
        f"https://docs.google.com/u/0/spreadsheets/d/{FAKE_ID}/edit",
        f"docs.google.com/a/example.org/spreadsheets/d/{FAKE_ID}/edit",
        f"HTTPS://Docs.Google.com/spreadsheets/d/{FAKE_ID}/gviz/tq?tqx=out:csv&sheet=Tests",
        f"https://drive.google.com/file/d/{FAKE_ID}/view",
        f"https://drive.google.com/open?id={FAKE_ID}",
        f"https://spreadsheets.google.com/ccc?key={FAKE_ID}",
        f"https://doc-0s-sheets.googleusercontent.com/export/{FAKE_ID}",
        f"https://www.google.com/url?q=https://docs.google.com/spreadsheets/d/{FAKE_ID}",
        f"https%3A%2F%2Fdocs.google.com%2Fspreadsheets%2Fd%2F{FAKE_ID}",
        f"https%253A%252F%252Fdocs%252Egoogle%252Ecom%252Fspreadsheets%252Fd%252F{FAKE_ID}",
        f"https://example.org/redirect?to=https%3A%2F%2Fdocs.google.com%2Fspreadsheets%2Fd%2F{FAKE_ID}",
        rf"https:\/\/docs.google.com\/spreadsheets\/d\/{FAKE_ID}",
        f"https://docs.google.com:443/spreadsheets/d/{FAKE_ID}",
        f"https://goo.gl/{FAKE_ID}",
        f"https://sheets.googleapis.com/v4/spreadsheets/{FAKE_ID}/values/A1",
        f"https://www.googleapis.com/drive/v3/files/{FAKE_ID}",
        f"https://docs.google.com./spreadsheets/d/{FAKE_ID}",
        f"https://docs.google.com&#x2F;spreadsheets/d/{FAKE_ID}",
        f"https://docs.google.com&#47spreadsheets/d/{FAKE_ID}",
        f"https:&sol;&sol;docs&period;google&period;com&sol;spreadsheets&sol;d&sol;{FAKE_ID}",
        f"https://docs.google.com&amp;#x2F;spreadsheets/d/{FAKE_ID}",
        f"https://docs.google.com&#37;2Fspreadsheets/d/{FAKE_ID}",
    ],
)
def test_a_google_link_is_replaced_and_nothing_around_it_is(link):
    text = f"See [the sheet]({link}), row 7, <{link}> and {{{{BabelTest|HasLabel|CHEBI:1|{link}}}}}."
    assert without_google_links({"items": [text]}) == {
        "items": [
            f"See [the sheet]({PLACEHOLDER}), row 7, <{PLACEHOLDER}> and {{{{BabelTest|HasLabel|CHEBI:1|{PLACEHOLDER}}}}}."
        ]
    }


def test_a_configured_sheet_id_is_replaced_even_outside_a_link(monkeypatch):
    monkeypatch.setenv("BABEL_VALIDATION_SHEET_ID", FAKE_ID)
    monkeypatch.setenv("BABEL_VALIDATION_BLOCKLIST_SHEET_ID", "")
    assert without_google_links(f"Row 7 of `{FAKE_ID}` is wrong") == f"Row 7 of `{PLACEHOLDER}` is wrong"
    # "&not" is an HTML entity even without its semicolon, but here it is only part of an address.
    assert without_google_links(f"https://example.org/?a=1&not{FAKE_ID}") == PLACEHOLDER


def test_a_mistyped_sheet_id_is_an_error_not_a_check_silently_left_out(monkeypatch):
    mistyped = f"https://example.org/{FAKE_ID}"
    monkeypatch.setenv("BABEL_VALIDATION_SHEET_ID", mistyped)
    monkeypatch.setenv("BABEL_VALIDATION_BLOCKLIST_SHEET_ID", "")
    with pytest.raises(RuntimeError, match="BABEL_VALIDATION_SHEET_ID does not look like") as raised:
        without_google_links("Row 7")
    assert FAKE_ID not in str(raised.value)


@pytest.mark.parametrize(
    "text",
    [
        "Search google.com for CHEBI:1",
        "https://notgoogle.com/x",
        "https://github.com/google/x",
        "a%20b 100% CHEBI%3A1",
        "Ask at google.com. Then &lt;b&gt; R&amp;D",
    ],
)
def test_text_without_a_google_link_is_unchanged(text):
    assert without_google_links(text) == text


def test_warnings_name_each_other_domain_once_and_nothing_else_of_its_links():
    secret = "s3cret"
    value = {
        "a": [f"https://user:{secret}@Example.org:8080/{secret}?t={secret} and http://example.org/2"],
        "b": f"https%3A%2F%2Fother.example%2F{secret}",
        "c": f"https://bad_host{secret}\u202e/x",
    }
    warnings = link_warnings(value)
    assert len(warnings) == 3
    assert [w for w in warnings if "example.org" in w and "2 links" in w]
    assert [w for w in warnings if "other.example" in w]
    assert secret not in " ".join(warnings) and "\u202e" not in " ".join(warnings)


def test_links_to_github_and_babel_explorer_are_expected():
    assert (
        link_warnings(
            [
                "https://github.com/NCATSTranslator/private-tracker/issues/1",
                "https://translatorsri.github.io/babel-explorer/?curie=CHEBI:1",
            ]
        )
        == []
    )
    assert len(link_warnings("https://translatorsri.github.io/something-else/")) == 1


@pytest.mark.parametrize(
    "link",
    [
        "https://user:s3cret@github.com/org/repo",
        "https://s3cret@www.github.com/org/repo",
        "https://github.com/org/repo/raw/main/x?token=s3cret",
        "https://github.com/org/repo?a=1&amp;access_token=s3cret",
        "https://github.com/org/repo/ghp_s3cret",
        "https://translatorsri.github.io/babel-explorer/?api_key=s3cret",
    ],
)
def test_a_link_to_an_expected_site_that_may_hold_a_secret_gives_a_warning_without_it(link):
    [warning] = link_warnings(link)
    assert "github" in warning and "password or token" in warning
    assert "s3cret" not in warning


def test_an_at_sign_or_a_query_does_not_make_a_github_link_a_secret():
    assert link_warnings("https://github.com/org/repo/blob/v1@2/x.md?plain=1#L3 https://github.com/org?q=token") == []


def test_removed_google_links_are_counted_but_not_located():
    # The output is committed: saying which issue holds a sheet link would lead a reader to it.
    assert link_warnings(without_google_links(["x docs.google.com/spreadsheets/d/1", "docs.google.com/2"])) == [
        f"2 Google links or sheet IDs were replaced with {PLACEHOLDER}"
    ]


@pytest.mark.parametrize(
    "body",
    [
        "a." * 32768,
        "https://" * 8192,
        "%25" * 21845,
        "google.com" * 6553,
        "&amp;" * 13107,
        "&" + "a" * 65535,
        "https://github.com/?" + "key" * 21000,
    ],
)
def test_a_hostile_body_is_read_quickly(body):
    start = time.monotonic()
    link_warnings(without_google_links(body))
    assert time.monotonic() - start < 2


def test_the_placeholder_survives_a_second_pass():
    once = without_google_links("https://docs.google.com/spreadsheets/d/1")
    assert without_google_links(json.loads(json.dumps(once))) == once == PLACEHOLDER
