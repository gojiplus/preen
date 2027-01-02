"""Tests for the discoverability check."""

from typing import TYPE_CHECKING

import pytest

from preen.checks.discoverability import DiscoverabilityCheck

if TYPE_CHECKING:
    from pathlib import Path

COMPLETE = """\
[project]
name = "pkg"
version = "0.1.0"
description = "Clean messy lists of names"
keywords = ["names", "deduplication", "data cleaning"]
classifiers = ["Topic :: Text Processing"]

[project.urls]
"Bug Tracker" = "https://example.com/pkg/issues"
docs = "https://example.com/pkg/"
"""


def _run(tmp_path: Path, text: str, *, docs: bool = True):
    (tmp_path / "pyproject.toml").write_text(text)
    if docs:
        (tmp_path / "docs").mkdir(exist_ok=True)
    return DiscoverabilityCheck(tmp_path).run()


def test_complete_metadata_passes(tmp_path: Path) -> None:
    # Aliases count: "Bug Tracker" is Issues and "docs" is Documentation.
    result = _run(tmp_path, COMPLETE)
    assert result.passed
    assert result.issues == []


@pytest.mark.parametrize(
    ("old", "new", "finding"),
    [
        ('description = "Clean messy lists of names"\n', "", "no description"),
        (
            'description = "Clean messy lists of names"',
            'description = "  "',
            "no description",
        ),
        (', "data cleaning"', "", "declares 2 keywords"),
        (
            'classifiers = ["Topic :: Text Processing"]',
            'classifiers = ["Intended Audience :: Developers"]',
            "no Topic",
        ),
        ('docs = "https://example.com/pkg/"\n', "", "no Documentation"),
        ('"Bug Tracker" = "https://example.com/pkg/issues"\n', "", "no Issues"),
    ],
)
def test_each_gap_is_reported(tmp_path: Path, old: str, new: str, finding: str) -> None:
    assert old in COMPLETE
    result = _run(tmp_path, COMPLETE.replace(old, new))
    assert not result.passed
    assert [i.description for i in result.issues if finding in i.description]
    assert len(result.issues) == 1
    assert result.issues[0].severity.value == "warning"


def test_documentation_link_is_asked_for_only_when_there_are_docs(
    tmp_path: Path,
) -> None:
    text = COMPLETE.replace('docs = "https://example.com/pkg/"\n', "")
    assert _run(tmp_path, text, docs=False).passed


def test_bare_project_reports_every_gap(tmp_path: Path) -> None:
    result = _run(tmp_path, '[project]\nname = "pkg"\nversion = "0.1.0"\n')
    assert len(result.issues) == 5


def test_no_project_table_is_not_its_concern(tmp_path: Path) -> None:
    assert _run(tmp_path, "[tool.ruff]\nline-length = 88\n").passed
    assert DiscoverabilityCheck(tmp_path / "missing").run().passed


@pytest.mark.parametrize(
    "label",
    ["Bug/Tracker", "Issue Tracker", "bug_tracker", "BUGS", "Issues!"],
)
def test_issues_labels_normalize_as_the_packaging_spec_says(
    tmp_path: Path, label: str
) -> None:
    # The spec removes all ASCII punctuation and whitespace, then lowercases.
    text = COMPLETE.replace('"Bug Tracker"', f'"{label}"')
    assert _run(tmp_path, text).passed


def test_an_unofficial_issues_label_is_not_accepted(tmp_path: Path) -> None:
    text = COMPLETE.replace('"Bug Tracker"', '"Bug Reports"')
    assert [i.description for i in _run(tmp_path, text).issues] == [
        "[project.urls] has no Issues link"
    ]


@pytest.mark.parametrize(
    ("old", "new", "finding"),
    [
        (
            '"Bug Tracker" = "https://example.com/pkg/issues"',
            '"Bug Tracker" = ""',
            "no Issues",
        ),
        ('docs = "https://example.com/pkg/"', 'docs = " "', "no Documentation"),
        (
            'keywords = ["names", "deduplication", "data cleaning"]',
            'keywords = ["names", "", " "]',
            "declares 1 keywords",
        ),
        (
            'keywords = ["names", "deduplication", "data cleaning"]',
            'keywords = "names"',
            "declares 0 keywords",
        ),
    ],
)
def test_blank_values_supply_nothing(
    tmp_path: Path, old: str, new: str, finding: str
) -> None:
    assert old in COMPLETE
    issues = _run(tmp_path, COMPLETE.replace(old, new)).issues
    assert [i.description for i in issues if finding in i.description]
    assert len(issues) == 1


@pytest.mark.parametrize(
    ("old", "new", "finding"),
    [
        (
            'keywords = ["names", "deduplication", "data cleaning"]',
            "keywords = 1",
            "declares 0 keywords",
        ),
        (
            'classifiers = ["Topic :: Text Processing"]',
            "classifiers = [1]",
            "no Topic",
        ),
        (
            'description = "Clean messy lists of names"',
            "description = 1",
            "no description",
        ),
    ],
)
def test_wrongly_typed_fields_are_reported_not_raised(
    tmp_path: Path, old: str, new: str, finding: str
) -> None:
    assert old in COMPLETE
    result = _run(tmp_path, COMPLETE.replace(old, new))
    assert not result.passed
    issues = result.issues
    assert len(issues) == 1
    assert finding in issues[0].description


def test_wrongly_typed_urls_are_reported_not_raised(tmp_path: Path) -> None:
    head = COMPLETE.split("[project.urls]")[0]
    result = _run(tmp_path, head + "urls = 1\n")
    assert not result.passed
    issues = result.issues
    assert sorted(i.description for i in issues) == [
        "[project.urls] has no Documentation link",
        "[project.urls] has no Issues link",
    ]


def test_unicode_whitespace_is_not_dropped_from_labels(tmp_path: Path) -> None:
    # The spec strips ASCII whitespace only, so a no-break space keeps the
    # label from matching "bugtracker".
    text = COMPLETE.replace('"Bug Tracker"', '"Bug\u00a0Tracker"')
    assert [i.description for i in _run(tmp_path, text).issues] == [
        "[project.urls] has no Issues link"
    ]
