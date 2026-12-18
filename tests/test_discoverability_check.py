"""Tests for the discoverability check."""

from pathlib import Path

import pytest

from preen.checks.discoverability import DiscoverabilityCheck

COMPLETE = """\
[project]
name = "pkg"
version = "0.1.0"
description = "Clean messy lists of names"
keywords = ["names", "deduplication", "data cleaning"]
classifiers = ["Topic :: Text Processing"]

[project.urls]
"Bug Tracker" = "https://github.com/o/pkg/issues"
docs = "https://o.github.io/pkg/"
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
        ('docs = "https://o.github.io/pkg/"\n', "", "no Documentation"),
        ('"Bug Tracker" = "https://github.com/o/pkg/issues"\n', "", "no Issues"),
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
    text = COMPLETE.replace('docs = "https://o.github.io/pkg/"\n', "")
    assert _run(tmp_path, text, docs=False).passed


def test_bare_project_reports_every_gap(tmp_path: Path) -> None:
    result = _run(tmp_path, '[project]\nname = "pkg"\nversion = "0.1.0"\n')
    assert len(result.issues) == 5


def test_no_project_table_is_not_its_concern(tmp_path: Path) -> None:
    assert _run(tmp_path, "[tool.ruff]\nline-length = 88\n").passed
    assert DiscoverabilityCheck(tmp_path / "missing").run().passed
