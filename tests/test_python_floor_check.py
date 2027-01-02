"""The Python floor check.

STANDARD.md declared >=3.12 while 30 of 51 adopted repos shipped >=3.11 and
every one passed, because no check read the declared floor. An opt-in switch
then left it unenforced for the repos that never opted in, so it runs for all.
"""

import pathlib
import re
import textwrap

import pytest

from preen.checks.base import Severity
from preen.checks.python_floor import (
    STANDARD_FLOOR,
    PythonFloorCheck,
    declared_floor,
)


def _repo(tmp_path, requires: str, preen: str = ""):
    (tmp_path / "pyproject.toml").write_text(
        textwrap.dedent(f'[project]\nname = "x"\nrequires-python = "{requires}"\n')
        + preen
    )
    return tmp_path


def test_a_floor_below_the_standard_is_flagged(tmp_path):
    result = PythonFloorCheck(_repo(tmp_path, ">=3.12")).run()
    assert not result.passed
    assert ">=3.12" in result.issues[0].description
    assert ">=3.14" in result.issues[0].description


def test_a_floor_at_the_standard_passes(tmp_path):
    assert PythonFloorCheck(_repo(tmp_path, ">=3.14")).run().passed


def test_a_floor_above_the_standard_passes(tmp_path):
    assert PythonFloorCheck(_repo(tmp_path, ">=3.15")).run().passed


def test_the_retired_opt_out_no_longer_silences_it(tmp_path):
    # enforce_python_floor = false once kept a repo out; anekanta sat at
    # >=3.10 behind that default. The key is now ignored like any unknown one.
    repo = _repo(tmp_path, ">=3.10", "[tool.preen]\nenforce_python_floor = false\n")
    result = PythonFloorCheck(repo).run()
    assert not result.passed
    assert result.issues[0].severity is Severity.ERROR


def test_strict_cli_fails_on_a_low_floor(tmp_path):
    from typer.testing import CliRunner

    from preen.cli import app

    _repo(tmp_path, ">=3.10")
    result = CliRunner().invoke(
        app, ["check", str(tmp_path), "--only", "python-floor", "--strict"]
    )
    assert result.exit_code == 1, result.output


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        (">=3.12", (3, 12)),
        (">= 3.12", (3, 12)),
        (">=3.11,<3.14", (3, 11)),
        (">=3.9", (3, 9)),
        ("", None),
    ],
)
def test_the_floor_is_read_from_the_specifier(tmp_path, spec, expected):
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "x"\nrequires-python = "{spec}"\n'
    )
    assert declared_floor(tmp_path / "pyproject.toml") == expected


def test_the_mirrored_floor_matches_what_the_template_emits():
    """The constant here mirrors STANDARD.md, which is prose and unparsable.

    That mirroring is exactly the kind of drift this check exists to catch, so
    it is verified against py-canon's template whenever a checkout is beside
    this one.
    """
    template = (
        pathlib.Path(__file__).resolve().parents[2]
        / "py-canon"
        / "template"
        / "pyproject.toml.jinja"
    )
    if not template.exists():
        pytest.skip("no py-canon checkout beside this repo")
    # Read by pattern rather than declared_floor: the template is jinja, so it
    # is not valid TOML and the parser returns None for it.
    match = re.search(
        r'requires-python\s*=\s*">=\s*(\d+)\.(\d+)"', template.read_text()
    )
    assert match, "py-canon's template declares no requires-python floor"
    emitted = (int(match.group(1)), int(match.group(2)))
    assert emitted == STANDARD_FLOOR, (
        f"preen mirrors >={'.'.join(map(str, STANDARD_FLOOR))} but py-canon's "
        f"template emits >={'.'.join(map(str, emitted))}"
    )


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        (">3.10", (3, 10)),
        ("~=3.11", (3, 11)),
        (">=3.10,>=3.12", (3, 12)),
        (">=2.7", (2, 7)),
        ("not a specifier", None),
    ],
)
def test_the_whole_specifier_decides_the_floor(tmp_path, spec, expected):
    # `>3.10` still admits 3.10.1, `~=3.11` admits 3.11, and a second `>=`
    # can raise the floor. Reading the first `>=` got all three wrong.
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "x"\nrequires-python = "{spec}"\n'
    )
    assert declared_floor(tmp_path / "pyproject.toml") == expected


def test_an_exclusive_bound_below_the_standard_is_flagged(tmp_path):
    result = PythonFloorCheck(_repo(tmp_path, ">3.10")).run()
    assert not result.passed
    assert ">3.10" in result.issues[0].description


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("==3.11.9", (3, 11)),
        (">=3.11.4,<3.11.10", (3, 11)),
        (">3.11.4,<3.11.10", (3, 11)),
        ("==3.11.*", (3, 11)),
        (">=3.11,!=3.11.0", (3, 11)),
    ],
)
def test_patch_level_bounds_still_place_the_floor(tmp_path, spec, expected):
    # A specifier can only carve at the versions it names, so those (and the
    # patch after each, for an exclusive bound) are probed alongside X.Y.
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "x"\nrequires-python = "{spec}"\n'
    )
    assert declared_floor(tmp_path / "pyproject.toml") == expected


@pytest.mark.parametrize("project", ["123", '"invalid"'])
def test_a_project_that_is_not_a_table_is_passed_over(tmp_path, project):
    # The metadata check's business; this one must not crash on it.
    (tmp_path / "pyproject.toml").write_text(f"project = {project}\n")
    assert declared_floor(tmp_path / "pyproject.toml") is None
    assert PythonFloorCheck(tmp_path).run().passed


@pytest.mark.parametrize(
    ("spec", "flagged"),
    [
        (">=3.10", True),
        (">=3.12", True),
        (">=3.12,!=3.12.*", True),
        (">=3.13", True),
        (">=3.14", False),
        (">=3.13,!=3.13.*", False),
    ],
)
def test_migration_todo_uses_the_same_floor_as_the_check(tmp_path, spec, flagged):
    # adopt said "below the fleet standard (>=3.11)" while python-floor failed
    # CI at 3.13, so a 3.12 repo migrated with no TODO and then went red.
    from preen.adopt import build_todos

    _repo(tmp_path, spec)
    todos = [t for t in build_todos(tmp_path, "x") if "requires-python floor" in t]
    assert bool(todos) is flagged
    if flagged:
        assert "(>=3.14)" in todos[0]
