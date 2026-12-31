#
# links.py - what a tool does with the links in issue text before it writes that text to a file
#
# These tools' output gets committed, and issues and their old versions link to all sorts of places.
#
#   - A link to Google is replaced, because it can hold the ID of the Babel Validation Google Sheet,
#     which no commit may contain (see AGENTS.md). Replaced rather than refused, because the link may
#     be in an old version of an issue, which nobody can edit. Any Google link, not only one that
#     looks like a sheet's: the same ID also works in Drive and redirect links. The configured sheets'
#     IDs are replaced outside links too, where this computer has them (.env); another sheet's ID on
#     its own is not recognised.
#   - A link to any other site is kept, with one warning for each domain, so that whoever is about to
#     commit the output can look at it. The warning names the domain and never the link: a link can
#     hold a password or a token, and a warning ends up in logs and in coding agents' transcripts.
#   - Links to GitHub, private repositories included, and to Babel Explorer are expected, so they give
#     no warning unless one seems to hold a password or a token.
#

import collections
import html
import os
import re

import dotenv

from babel_validation.sources.google_sheets import resolve_sheet_id
from babel_validation.tools.claims import percent_decoded

PLACEHOLDER = "GOOGLE-LINK-REMOVED"
SHEET_ID_VARIABLES = ("BABEL_VALIDATION_SHEET_ID", "BABEL_VALIDATION_BLOCKLIST_SHEET_ID")

# A run of anything but what can close a link in Markdown, HTML or a BabelTest, so that replacing the
# whole run loses only the link. One character class, so it cannot backtrack on an untrusted body, and
# each run is then decoded and searched on its own, which finds a link however it is encoded.
_RUN = re.compile(r"""[^\s<>()\[\]{}|"'`]+""")
# Only with something after the host: "google.com" alone holds no ID.
# googleapis.com takes a sheet's ID too, and a host may be written with a dot at its end.
_GOOGLE = re.compile(r"(?<![a-z0-9-])(?:google\.com|googleusercontent\.com|googleapis\.com|goo\.gl)\.?[/?#:]")
_LINK = re.compile(r"https?://([^/\s?#]*)([^\s?#]*)")
_DOMAIN = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")
MALFORMED = "a malformed address"
# An HTML entity. A named one needs its semicolon here, though browsers accept some without it: in an
# address, "&not" and "&copy" are more likely to be the start of a parameter's name.
_ENTITY = re.compile(r"&(?:#\w{1,32};?|\w{1,32};)")
# In a link, in lower case: a parameter named like a secret, or a GitHub token.
# The lengths are limited so that it cannot backtrack far on an untrusted body.
_SECRET = re.compile(
    r"[?&#][\w-]{0,30}?(?:token|secret|password|key|sig|auth|jwt)[\w-]{0,30}="
    r"|(?<![a-z0-9])(?:gh[pousr]|github_pat)_"
)


def _readable(run: str) -> str:
    """A run of link characters without its percent-encoding, HTML entities or JSON's `\\/` backslashes."""
    for _ in range(5):  # as many times as percent_decoded() decodes, and for the same reason
        decoded = percent_decoded(_ENTITY.sub(lambda entity: html.unescape(entity.group(0)), run))
        if decoded == run:
            break
        run = decoded
    return run.replace("\\", "")


def _map_strings(value, change):
    """A copy of a JSON-like value with `change` applied to every string in it but the keys."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, list):
        return [_map_strings(entry, change) for entry in value]
    if isinstance(value, dict):
        return {key: _map_strings(entry, change) for key, entry in value.items()}
    return value


def without_google_links(value):
    """
    A copy of a JSON-like value with every Google link and configured sheet ID replaced.

    Raises RuntimeError if a sheet ID is set but is not one, such as a whole URL pasted into .env:
    going on without it would leave that sheet's ID in the output with nothing to say so.
    """
    # Kept in a local and used from closures, never passed as an argument: pytest prints the
    # arguments of every function in a failure's traceback.
    dotenv.load_dotenv()
    # One that is not set here leaves nothing to compare with.
    sheet_ids = [resolve_sheet_id(variable) for variable in SHEET_ID_VARIABLES if os.environ.get(variable)]

    def replace(match):
        readable = _readable(match.group(0))
        found = _GOOGLE.search(readable.lower()) or any(sheet_id in readable for sheet_id in sheet_ids)
        return PLACEHOLDER if found else match.group(0)

    return _map_strings(value, lambda text: _RUN.sub(replace, text))


def _is_expected(domain: str, path: str) -> bool:
    return domain in ("github.com", "www.github.com") or (
        domain == "translatorsri.github.io" and path.startswith("/babel-explorer")
    )


def link_warnings(value) -> list[str]:
    """
    What to check before committing a JSON-like value: one line for each domain it links to, except
    that links to GitHub and Babel Explorer are listed only if they may hold a password or token.

    :param value: from without_google_links(), which this counts the replacements of. It does not say
        where they were, as that would lead whoever reads the output to the sheet's ID.
    """
    domains = collections.Counter()
    removed = 0

    def count(text):
        nonlocal removed
        removed += text.count(PLACEHOLDER)
        for run in _RUN.findall(text):
            readable = _readable(run).lower()
            # Once for the whole run, whose query strings _LINK leaves out: searching from each link
            # in it to the end would be slow on a body that is one long run of links.
            may_hold_secret = _SECRET.search(readable)
            for host, path in _LINK.findall(readable):
                # Whatever comes before an @ is a user name and password.
                domain = host.rpartition("@")[2].partition(":")[0].rstrip(".,;!*_~")
                if not _DOMAIN.fullmatch(domain):
                    domain = MALFORMED
                if not _is_expected(domain, path):
                    domains[domain] += 1
                elif "@" in host or may_hold_secret:
                    domains[f"{domain} that may hold a password or token"] += 1
        return text

    _map_strings(value, count)
    warnings = [f"{removed} Google links or sheet IDs were replaced with {PLACEHOLDER}"] if removed else []
    return warnings + [f"{number} links to {domain}" for domain, number in sorted(domains.items())]
