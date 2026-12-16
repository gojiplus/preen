"""Tests for the silenced-args check.

The first two cases reduce real defects. Both passed ruff, because a leading
underscore is how ruff's ARG rules are told an unused parameter is deliberate,
and in both the underscore was added by a lint cleanup.
"""

from pathlib import Path

from preen.checks.silenced_args import SilencedArgsCheck


def _run(tmp_path: Path, **files: str) -> list[str]:
    """Write files into a project directory and return the descriptions found.

    Args:
        tmp_path: Directory to write into.
        **files: ``stem=source`` pairs, written as ``<stem>.py``.

    Returns:
        One description string per issue.
    """
    for stem, source in files.items():
        path = tmp_path / f"{stem.replace('__', '/')}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
    return [i.description for i in SilencedArgsCheck(tmp_path).run().issues]


def test_reproduces_the_trend_that_ignored_time(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        mod="""
import numpy as np


class TemporalAnalyzer:
    def _linear_trend(self, data, _time_col, value_col):
        return np.polyfit(np.arange(len(data)), data[value_col], 1)
""",
    )

    assert found == ["_linear_trend() never reads '_time_col'"]


def test_reproduces_the_command_that_could_not_be_called(tmp_path: Path) -> None:
    # click passes `data_path` by name, so this raised TypeError on every call.
    found = _run(
        tmp_path,
        mod="""
import click


@click.command()
@click.argument("model_path")
@click.argument("data_path")
def inference(model_path, _data_path):
    print(model_path)
""",
    )

    assert found == ["inference() never reads '_data_path'"]


def test_bare_underscores_are_not_flagged(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        mod="""
def handler(_, __, value):
    return value
""",
    )

    assert found == []


def test_an_underscored_parameter_that_is_read_is_not_flagged(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        mod="""
def lookup(key, _cache=None):
    cache = {} if _cache is None else _cache
    return cache.get(key)
""",
    )

    assert found == []


def test_a_read_in_a_nested_function_counts(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        mod="""
def outer(_scale):
    def inner(x):
        return x * _scale

    return inner
""",
    )

    assert found == []


def test_variadic_and_keyword_only_parameters_are_checked(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        mod="""
def f(*_args, _flag=False, **_kwargs):
    return 1
""",
    )

    assert sorted(found) == [
        "f() never reads '_args'",
        "f() never reads '_flag'",
        "f() never reads '_kwargs'",
    ]


def test_interface_stubs_are_not_flagged(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        mod='''
from abc import abstractmethod
from typing import overload


class Base:
    @abstractmethod
    def a(self, _x): ...

    def b(self, _x):
        """Subclasses implement this."""

    def c(self, _x):
        raise NotImplementedError

    def d(self, _x):
        pass

    @overload
    def e(self, _x: int) -> int: ...
''',
    )

    assert found == []


def test_protocol_dunders_are_not_flagged(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        mod="""
class Session:
    def __exit__(self, _exc_type, _exc_val, _exc_tb):
        self.close()
""",
    )

    assert found == []


def test_an_allow_marker_on_the_def_suppresses(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        mod="""
def on_connect(conn, _record):  # preen: allow-unused-arg (SQLAlchemy signature)
    conn.execute("PRAGMA journal_mode=WAL")
""",
    )

    assert found == []


def test_an_allow_marker_above_a_decorated_def_suppresses(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        mod="""
import functools


# preen: allow-unused-arg
# The event bus calls every listener with (source, event).
@functools.cache
def record(_source, event):
    return event
""",
    )

    assert found == []


def test_a_marker_on_another_function_does_not_suppress(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        mod="""
def first(_a):  # preen: allow-unused-arg
    return 1


def second(_b):
    return 2
""",
    )

    assert found == ["second() never reads '_b'"]


def test_tests_are_out_of_scope(tmp_path: Path) -> None:
    found = _run(
        tmp_path,
        tests__test_mod="""
def test_thing(_tmp):
    assert True
""",
    )

    assert found == []
