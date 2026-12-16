"""Find parameters named to look unused on purpose that the function never reads.

ruff's ``ARG`` rules skip any parameter matching ``dummy-variable-rgx``, which
by default admits any name with a leading underscore. That makes the
underscore the cheapest way to clear an unused-argument warning, and a lint
cleanup that takes it silences the warning without asking why the argument
is unused. Two packages shipped the result:

- a trend fit renamed its ``time_col`` to ``_time_col`` and kept fitting
  against row position, so survey data with 500 rows per year reported a
  slope 70 times too small;
- a click command renamed ``data_path`` to ``_data_path``; click passes
  arguments by their declared names, so every call raised ``TypeError``.

A bare ``_`` (or ``__``) stays exempt: it names nothing. Interface stubs whose
body is only ``...``, ``pass``, a docstring or ``raise NotImplementedError``
are skipped, as are abstract methods, overloads, and dunder methods such as
``__exit__``, whose arguments their protocol fixes. A callback that must
accept an argument it has no use for is marked ``# preen: allow-unused-arg``
on the ``def`` line or in the comment block directly above it, with the reason.
"""

import ast

from .base import Check, CheckResult, Impact, Issue, Severity
from .dropped_args import _allowed_lines, _start_line

ALLOW_COMMENT = "preen: allow-unused-arg"
OUT_OF_SCOPE = frozenset({"tests", "test"})

FuncDef = ast.FunctionDef | ast.AsyncFunctionDef


def _silenced(node: FuncDef) -> list[str]:
    """List the underscored parameters of a function, bare underscores excluded.

    Args:
        node: The function definition.

    Returns:
        Parameter names that start with ``_`` and are not all underscores.
    """
    args = node.args
    params = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    params += [a for a in (args.vararg, args.kwarg) if a is not None]
    return [a.arg for a in params if a.arg.startswith("_") and a.arg.strip("_")]


def _is_stub(node: FuncDef) -> bool:
    """Whether a function only declares an interface.

    Args:
        node: The function definition.

    Returns:
        True for abstract methods, overloads, and bodies that are only a
        docstring, ``...``, ``pass`` or ``raise NotImplementedError``.
    """
    for decorator in node.decorator_list:
        name = ast.unparse(decorator).rsplit(".", 1)[-1]
        if name in {"abstractmethod", "overload"}:
            return True
    body = node.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
    ):
        body = body[1:]
    if not body:
        return True
    if len(body) > 1:
        return False
    only = body[0]
    if isinstance(only, ast.Pass):
        return True
    if isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant):
        return only.value.value is Ellipsis
    if isinstance(only, ast.Raise) and only.exc is not None:
        exc = only.exc.func if isinstance(only.exc, ast.Call) else only.exc
        return isinstance(exc, ast.Name) and exc.id == "NotImplementedError"
    return False


def _reads(node: FuncDef) -> set[str]:
    """Collect every name the function body loads, nested scopes included.

    Args:
        node: The function definition.

    Returns:
        Names read anywhere in the body.
    """
    return {
        n.id
        for stmt in node.body
        for n in ast.walk(stmt)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    }


def find_silenced(source: str) -> list[tuple[int, str, str]]:
    """Report every underscored parameter a function never reads.

    Args:
        source: Module source.

    Returns:
        ``(line, function, parameter)`` per finding, in source order.
    """
    tree = ast.parse(source)
    allowed = _allowed_lines(source, ALLOW_COMMENT)
    findings: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        silenced = _silenced(node)
        # A dunder such as __exit__ takes the arguments its protocol fixes.
        dunder = node.name.startswith("__") and node.name.endswith("__")
        if not silenced or dunder or _is_stub(node):
            continue
        header = range(_start_line(node), max(node.lineno, node.body[0].lineno - 1) + 1)
        if any(line in allowed for line in header):
            continue
        read = _reads(node)
        findings.extend(
            (node.lineno, node.name, name) for name in silenced if name not in read
        )
    return sorted(findings)


class SilencedArgsCheck(Check):
    """Check that underscored parameters are unused for a stated reason."""

    @property
    def name(self) -> str:
        """Return the name of this check."""
        return "silenced-args"

    @property
    def description(self) -> str:
        """Return a description of what this check does."""
        return "Check for unused parameters hidden from ruff by an underscore"

    def run(self) -> CheckResult:
        """Parse the package and report silenced parameters.

        Returns:
            CheckResult containing any issues found.
        """
        issues: list[Issue] = []
        for path in sorted(self.project_dir.rglob("*.py")):
            relative = path.relative_to(self.project_dir)
            if self.is_lint_excluded(relative) or OUT_OF_SCOPE & set(relative.parts):
                continue
            try:
                found = find_silenced(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, SyntaxError):
                continue
            issues.extend(
                Issue(
                    check=self.name,
                    severity=Severity.WARNING,
                    description=f"{function}() never reads {param!r}",
                    file=relative,
                    line=line,
                    impact=Impact.IMPORTANT,
                    explanation=(
                        "The leading underscore keeps ruff from reporting an "
                        "unused argument, so nothing asked why it is unused. "
                        "Use it, remove it, or mark the def "
                        f"`# {ALLOW_COMMENT}` with the reason, such as a "
                        "callback signature it must match."
                    ),
                )
                for line, function, param in found
            )
        return CheckResult(check=self.name, passed=not issues, issues=issues)
