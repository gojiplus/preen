"""Discoverability check: the metadata PyPI search and its filters read.

PyPI ranks a search on the package name, then on the summary, keywords and
README, and offers classifiers as filters (``SEARCH_BOOSTS`` and
``SEARCH_FILTER_ORDER`` in pypi/warehouse ``warehouse/search/queries.py``). A
package with no keywords and no Topic classifier is found only by its name.
"""

import string
import tomllib
from pathlib import Path
from typing import Any

from .base import Check, CheckResult, Impact, Issue, Severity

#: Fewer than this many keywords leaves the summary to carry the search alone.
MIN_KEYWORDS = 3

# Well-known project URL labels and their aliases, from the packaging spec
# "Well-known Project URLs in Metadata", which normalizes a label by removing
# all ASCII punctuation and whitespace, then lowercasing it.
_WELL_KNOWN = {
    "Documentation": {"documentation", "docs"},
    "Issues": {
        "issues",
        "bugs",
        "issue",
        "tracker",
        "issuetracker",
        "bugtracker",
    },
}


# The spec's own implementation: ASCII punctuation and whitespace only.
_DROP = str.maketrans("", "", string.punctuation + string.whitespace)


def _normalize(label: str) -> str:
    return label.translate(_DROP).lower()


def _strings(value: object) -> list[str]:
    """Return the non-blank strings of a TOML array; anything else gives none.

    A wrongly typed field is the metadata check's finding (validate-pyproject);
    here it simply supplies nothing.
    """
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item.strip()]


class DiscoverabilityCheck(Check):
    """Check the pyproject metadata that makes a package findable on PyPI."""

    @property
    def name(self) -> str:
        """Return the name of this check."""
        return "discoverability"

    @property
    def description(self) -> str:
        """Return a description of what this check does."""
        return "Check the summary, keywords, classifiers and links PyPI search reads"

    def run(self) -> CheckResult:
        """Run the discoverability checks.

        Returns:
            CheckResult containing any issues found.
        """
        project = self._project()
        if project is None:
            # No [project] table: nothing is published from here.
            return CheckResult(check=self.name, passed=True, issues=[])

        issues: list[Issue] = []
        description = project.get("description")
        if not (isinstance(description, str) and description.strip()):
            issues.append(
                self._issue(
                    "pyproject.toml has no description",
                    "It is the line under the package name in PyPI search "
                    "results, and PyPI weights it like the README.",
                )
            )
        keywords = _strings(project.get("keywords"))
        if len(keywords) < MIN_KEYWORDS:
            issues.append(
                self._issue(
                    f"pyproject.toml declares {len(keywords)} keywords; "
                    f"at least {MIN_KEYWORDS} are expected",
                    "PyPI search weights keywords like the summary. Use the "
                    "words someone looking for the task would type.",
                )
            )
        classifiers = _strings(project.get("classifiers"))
        if not any(c.startswith("Topic ::") for c in classifiers):
            issues.append(
                self._issue(
                    "pyproject.toml has no Topic classifier",
                    "PyPI's search filters list packages by Topic; one "
                    "without a Topic classifier is missing from every list.",
                )
            )
        urls = project.get("urls")
        labels = {
            _normalize(label)
            for label, url in (urls.items() if isinstance(urls, dict) else ())
            if isinstance(url, str) and url.strip()
        }
        # A package with no docs has no Documentation link to give.
        wanted = (
            _WELL_KNOWN
            if (self.project_dir / "docs").is_dir()
            else {"Issues": _WELL_KNOWN["Issues"]}
        )
        for label, aliases in wanted.items():
            if not labels & aliases:
                issues.append(
                    self._issue(
                        f"[project.urls] has no {label} link",
                        f"PyPI shows a {label} link in the project sidebar "
                        "only under a well-known label.",
                    )
                )
        return CheckResult(check=self.name, passed=not issues, issues=issues)

    def _project(self) -> dict[str, Any] | None:
        """Return the [project] table, or None when there is none to read."""
        path = self.project_dir / "pyproject.toml"
        try:
            with path.open("rb") as handle:
                project = tomllib.load(handle).get("project")
        except (OSError, tomllib.TOMLDecodeError):
            # A missing or invalid file is the metadata check's finding.
            return None
        return project if isinstance(project, dict) else None

    def _issue(self, description: str, explanation: str) -> Issue:
        return Issue(
            check=self.name,
            severity=Severity.WARNING,
            description=description,
            file=Path("pyproject.toml"),
            impact=Impact.IMPORTANT,
            explanation=explanation,
        )
