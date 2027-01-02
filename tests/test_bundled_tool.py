"""Tools preen depends on run from the package that installed them, not PATH."""

import os
import stat
import sys
from typing import TYPE_CHECKING

import pytest

from preen.checks import base
from preen.checks.base import bundled_tool
from preen.checks.codespell import CodespellCheck

if TYPE_CHECKING:
    from pathlib import Path

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell scripts")


def _script(path: Path, body: str, *, executable: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    if executable:
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class _File:
    """The parts of importlib.metadata.PackagePath that bundled_tool reads."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self.name = path.name
        self.parent = path.parent

    def locate(self) -> Path:
        return self._path


class _Distribution:
    def __init__(self, *paths: Path) -> None:
        self.files = [_File(path) for path in paths]


def _installed(monkeypatch, *paths: Path) -> None:
    monkeypatch.setattr(
        base.metadata, "distribution", lambda name: _Distribution(*paths)
    )


def _path_first(monkeypatch, directory: Path) -> None:
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")


@posix_only
def test_the_recorded_script_wins_over_path(tmp_path: Path, monkeypatch) -> None:
    # A pip --user install records its script under the user base, which is
    # not the interpreter's default scripts directory.
    recorded = _script(tmp_path / "userbase" / "bin" / "codespell", "exit 0")
    _script(tmp_path / "elsewhere" / "codespell", "exit 0")
    _installed(monkeypatch, recorded)
    _path_first(monkeypatch, tmp_path / "elsewhere")
    assert bundled_tool("codespell") == str(recorded.resolve())


@posix_only
def test_a_non_executable_file_falls_back_to_path(tmp_path: Path, monkeypatch) -> None:
    plain = _script(tmp_path / "env" / "bin" / "codespell", "exit 0", executable=False)
    _installed(monkeypatch, plain)
    assert bundled_tool("codespell") == "codespell"


@posix_only
def test_the_fallback_is_resolved_where_the_tool_runs(
    tmp_path: Path, monkeypatch
) -> None:
    # A relative PATH entry must be searched from the project directory the
    # tool runs in, not from wherever preen was started.
    _installed(monkeypatch)
    caller = tmp_path / "caller"
    _script(caller / "bin" / "codespell", "exit 0")
    monkeypatch.chdir(caller)
    monkeypatch.setenv("PATH", f"bin{os.pathsep}{os.environ['PATH']}")
    assert bundled_tool("codespell") == "codespell"


def test_an_uninstalled_tool_falls_back_to_its_name(monkeypatch) -> None:
    _installed(monkeypatch)
    monkeypatch.setenv("PATH", "")
    assert bundled_tool("codespell") == "codespell"


@posix_only
def test_codespell_check_ignores_another_codespell_on_path(
    tmp_path: Path, monkeypatch
) -> None:
    # Homebrew's codespell 2.4.1 on PATH flagged words the bundled 2.4.3
    # accepts, which failed preen's own 0.12.0 release check. This uses the
    # real codespell installed with preen, found through its metadata.
    _script(tmp_path / "path" / "codespell", "echo 'x.py:1: bad ==> good'; exit 65")
    _path_first(monkeypatch, tmp_path / "path")
    project = tmp_path / "project"
    project.mkdir()
    (project / "notes.md").write_text("fine\n")

    result = CodespellCheck(project).run()

    assert result.passed, [issue.description for issue in result.issues]
