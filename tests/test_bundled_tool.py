"""Tools preen depends on run from preen's own environment, not PATH."""

import os
import stat
import sys
from pathlib import Path

import pytest

from preen.checks import base
from preen.checks.base import bundled_tool
from preen.checks.codespell import CodespellCheck


def _script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _scripts_dir(monkeypatch, directory: Path) -> None:
    monkeypatch.setattr(
        base.sysconfig,
        "get_path",
        lambda name: str(directory) if name == "scripts" else "",
    )


def test_bundled_executable_is_preferred(tmp_path: Path, monkeypatch) -> None:
    tool = _script(tmp_path / "bin" / "codespell", "exit 0")
    _scripts_dir(monkeypatch, tmp_path / "bin")
    assert bundled_tool("codespell") == str(tool)


def test_falls_back_to_a_path_lookup(tmp_path: Path, monkeypatch) -> None:
    _scripts_dir(monkeypatch, tmp_path / "empty")
    assert bundled_tool("codespell") == "codespell"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell scripts")
def test_codespell_check_ignores_another_codespell_on_path(
    tmp_path: Path, monkeypatch
) -> None:
    # Homebrew's codespell 2.4.1 on PATH flagged words the bundled 2.4.3
    # accepts, which failed preen's own 0.12.0 release check.
    _script(tmp_path / "path" / "codespell", "echo 'x.py:1: bad ==> good'; exit 65")
    _script(tmp_path / "bundled" / "codespell", "exit 0")
    monkeypatch.setenv("PATH", f"{tmp_path / 'path'}{os.pathsep}{os.environ['PATH']}")
    _scripts_dir(monkeypatch, tmp_path / "bundled")
    project = tmp_path / "project"
    project.mkdir()
    (project / "notes.md").write_text("fine\n")

    result = CodespellCheck(project).run()

    assert result.passed, [issue.description for issue in result.issues]
