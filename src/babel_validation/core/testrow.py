from dataclasses import dataclass, fields
from enum import Enum

from babel_validation.tools.generate_report import validate_source_url

# Repositories that most Source URLs in the Google Sheet still cite under their old TranslatorSRI
# names. Only links into the targets.ini Repositories list are published (generate_report.py's
# validate_source_url()), and that list has the NCATSTranslator names, so without this rewrite
# about 1,300 of the sheet's 2,076 rows got no link. GitHub redirects both the rename and later
# issue transfers (most NodeNormalization issues the sheet cites are now in Babel), so the
# rewritten link still lands on the right issue. This is deliberately not an alias in the
# allowlist: Repositories also decides which repos the GitHub issue tests scan, and the rewrite
# goes away with the sheet (#184).
RENAMED_SOURCE_REPOS = {
    "translatorsri/babel": "NCATSTranslator/Babel",
    "translatorsri/nodenormalization": "NCATSTranslator/NodeNormalization",
    "translatorsri/nameresolution": "NCATSTranslator/NameResolution",
}


def current_source_url(url):
    """
    Return a sheet Source URL with an old TranslatorSRI repository name replaced by its
    NCATSTranslator one (RENAMED_SOURCE_REPOS); any other URL is returned unchanged.
    """
    prefix = "https://github.com/"
    if not url.startswith(prefix):
        return url
    org, _, rest = url[len(prefix) :].partition("/")
    repo, sep, path = rest.partition("/")
    renamed = RENAMED_SOURCE_REPOS.get(f"{org}/{repo}".lower())
    if renamed is None:
        return url
    return f"{prefix}{renamed}{sep}{path}"


def split_pipes(value: str) -> list[str]:
    """Split a pipe-separated cell into its stripped, non-empty entries, in sheet order.

    A bare `value.split("|")` turns a blank cell into `[""]`, which is truthy, so a filter column
    like Prefixes or Only Taxa would look filled in on every row and send an empty filter to
    NameRes.
    """
    return [v.strip() for v in value.split("|") if v.strip()]


@dataclass(frozen=True)
class TestRow:
    """
    A TestRow models a single row from a GoogleSheet.
    """

    Category: str
    ExpectPassInNodeNorm: bool
    ExpectPassInNameRes: bool
    Flags: set[str]
    QueryLabel: str
    PreferredLabel: str
    AdditionalLabels: list[str]
    QueryID: str
    PreferredID: str
    AdditionalIDs: list[str]
    Conflations: set[str]
    # Lists in sheet order, not sets: a set's per-process iteration order made test_label's outcome
    # (it stops at the first class that misses) and its request's prefix order depend on the hash
    # seed (#193).
    BiolinkClasses: list[str]
    # These three drop empty entries (split_pipes()), so an empty cell is [] and test_label sends
    # no empty filter. An empty BiolinkClasses still gets the lookup with no class: test_label
    # always adds it.
    Prefixes: list[str]
    OnlyTaxa: list[str]
    Source: str
    # Free text in the sheet, so it could link anywhere, including to another Google Sheet, whose
    # ID is its capability. pytest prints a failing test's arguments (`test_row = TestRow(...)`)
    # and its message into public Actions logs, so repr() and str() show it only if it links into
    # PUBLIC_SOURCE_REPOSITORIES. A test that records or prints it passes it through
    # validate_source_url() with the targets.ini allowlist first (#197).
    SourceURL: str
    Notes: str

    # Mark as not a test despite starting with Test*.
    __test__ = False

    # The repositories whose links repr() and str() show: Babel, the two services built from it,
    # and this one. Hard-coded because the library can't see tests/targets.ini; all four are in
    # its Repositories list (test_public_source_repositories_are_in_targets_ini), so this shows
    # nothing the dashboard doesn't. Not a dataclass field, having no annotation.
    PUBLIC_SOURCE_REPOSITORIES = frozenset(
        {
            "ncatstranslator/babel",
            "ncatstranslator/nodenormalization",
            "ncatstranslator/nameresolution",
            "translatorsri/babel-validation",
        }
    )

    @property
    def public_source_url(self):
        """The Source URL if it links into PUBLIC_SOURCE_REPOSITORIES, otherwise None."""
        return validate_source_url(self.SourceURL, self.PUBLIC_SOURCE_REPOSITORIES)

    # The dataclass repr, except for SourceURL (see its comment). @dataclass keeps a __repr__
    # defined here rather than generating its own.
    def __repr__(self):
        cells = []
        for f in fields(self):
            if f.name == "SourceURL" and self.SourceURL and not self.public_source_url:
                shown = "<not shown: not a link into PUBLIC_SOURCE_REPOSITORIES>"
            else:
                shown = repr(getattr(self, f.name))
            cells.append(f"{f.name}={shown}")
        return f"{type(self).__name__}({', '.join(cells)})"

    # A string representation of this test row, for failure messages. Every cell is !r-escaped,
    # since the sheet is untrusted and the message reaches terminals, except a public Source URL,
    # which is left bare so it stays a working link: validate_source_url() only passes characters
    # that need no escaping.
    def __str__(self):
        source_url = self.public_source_url
        return (
            f"TestRow of category {self.Category!r} for preferred {self.PreferredID!r} ({self.PreferredLabel!r}) "
            + f"with query {self.QueryID!r} ({self.QueryLabel!r}) from source {self.Source!r}"
            + (f" ({source_url})" if source_url else "")
        )

    def nodenorm_conflation_params(self) -> dict[str, str]:
        """
        The conflation parameters of a NodeNorm get_normalized_nodes request for this row.

        Both are always named, "true" if the Conflations cell lists `gene_protein` or
        `drug_chemical` and "false" otherwise. Left out of a request, drug_chemical_conflate takes
        the server's default, which is true on NodeNorm Redis's GET and false on NodeNorm ES
        (NCATSTranslator/NodeNormalization#398), so a row asking for no conflation would be a
        different question on each backend.

        Raises ValueError for any other name in the cell rather than ignoring it: a misspelt
        conflation would otherwise run as a test without it.
        """
        asked_for = {c for c in self.Conflations if c}
        unknown = asked_for - {"gene_protein", "drug_chemical"}
        if unknown:
            raise ValueError(f"Unknown conflations {sorted(unknown)!r} in {self}")
        return {
            "conflate": "true" if "gene_protein" in asked_for else "false",
            "drug_chemical_conflate": "true" if "drug_chemical" in asked_for else "false",
        }

    @staticmethod
    def from_data_row(row):
        return TestRow(
            Category=row.get("Category", ""),
            ExpectPassInNodeNorm=row.get("Passes in NodeNorm", "").strip().lower() == "y",
            ExpectPassInNameRes=row.get("Passes in NameRes", "").strip().lower() == "y",
            Flags=set(row.get("Flags", "").split("|")),
            QueryLabel=row.get("Query Label", ""),
            QueryID=row.get("Query ID", ""),
            PreferredID=row.get("Preferred ID", ""),
            AdditionalIDs=row.get("Additional IDs", "").split("|"),
            PreferredLabel=row.get("Preferred Label", ""),
            AdditionalLabels=row.get("Additional Labels", "").split("|"),
            Conflations=set(row.get("Conflations", "").split("|")),
            BiolinkClasses=split_pipes(row.get("Biolink Classes", "")),
            Prefixes=split_pipes(row.get("Prefixes", "")),
            OnlyTaxa=split_pipes(row.get("Only Taxa", "")),
            Source=row.get("Source", ""),
            SourceURL=current_source_url(row.get("Source URL", "")),
            Notes=row.get("Notes", ""),
        )


class TestStatus(Enum):
    Passed = "pass"
    Failed = "fail"
    Skipped = "skip"

    # Mark as not a test despite starting with Test*.
    __test__ = False


@dataclass
class TestResult:
    status: TestStatus
    message: str = ""

    # Mark as not a test despite starting with Test*.
    __test__ = False
