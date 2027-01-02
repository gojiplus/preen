"""Circular dependency check using a simple Python implementation."""

import ast
from typing import TYPE_CHECKING

from .base import Check, CheckResult, Impact, Issue, Severity

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path


def _is_type_checking(test: ast.expr) -> bool:
    """Return whether ``test`` is ``TYPE_CHECKING`` or ``<module>.TYPE_CHECKING``."""
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"


def _load_time_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Yield the nodes under ``node`` that execute when the module is imported.

    A circular import only fails through imports that run while a module loads.
    Deferring an import into a function body, or guarding it with
    ``if TYPE_CHECKING:``, is the standard way to break a cycle, so neither is
    an edge. Class bodies and the ``else`` branch of a TYPE_CHECKING test do run.
    """
    yield from _scan(ast.iter_child_nodes(node))


def _scan(nodes: Iterable[ast.AST]) -> Iterator[ast.AST]:
    for node in nodes:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(node, ast.If) and _is_type_checking(node.test):
            yield from _scan(node.orelse)
            continue
        yield node
        yield from _scan(ast.iter_child_nodes(node))


class DeptreeCheck(Check):
    """Check for circular dependencies in Python code."""

    @property
    def name(self) -> str:
        """Return the name of this check."""
        return "deptree"

    @property
    def description(self) -> str:
        """Return a description of what this check does."""
        return "Check for circular dependencies in Python code"

    def _get_python_files(self) -> list[Path]:
        """Get all Python files in the project."""
        return [
            path
            for path in self.project_dir.rglob("*.py")
            if not self.is_lint_excluded(path.relative_to(self.project_dir))
        ]

    def _extract_imports(self, file_path: Path) -> set[str]:
        """Extract import statements from a Python file."""
        imports = set()
        try:
            with file_path.open(encoding="utf-8") as f:
                content = f.read()

            tree = ast.parse(content, filename=str(file_path))

            for node in _load_time_nodes(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.add(alias.name)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module)

        except (
            SyntaxError,
            UnicodeDecodeError,
            FileNotFoundError,
            RecursionError,
        ):
            pass  # Skip files that can't be parsed

        return imports

    def _module_name_from_path(self, file_path: Path) -> str:
        """Convert file path to module name."""
        try:
            relative_path = file_path.relative_to(self.project_dir)
        except ValueError:
            return str(file_path)

        # Remove .py extension
        if relative_path.suffix == ".py":
            relative_path = relative_path.with_suffix("")

        # Convert path parts to module name
        module_name = ".".join(relative_path.parts)

        # Handle __init__.py files
        return module_name.removesuffix(".__init__")

    def _detect_cycles(self, graph: dict[str, set[str]]) -> list[list[str]]:
        """Detect cycles using DFS."""
        visited = set()
        rec_stack = set()
        cycles = []

        def dfs(node: str, path: list[str]) -> None:
            if node in rec_stack:
                # Found cycle
                try:
                    cycle_start = path.index(node)
                    cycle = [*path[cycle_start:], node]
                    cycles.append(cycle)
                except ValueError:
                    cycles.append([node])
                return

            if node in visited:
                return

            visited.add(node)
            rec_stack.add(node)

            for neighbor in graph.get(node, set()):
                if neighbor in graph:  # Only follow internal modules
                    dfs(neighbor, [*path, node])

            rec_stack.remove(node)

        for module in graph:
            if module not in visited:
                dfs(module, [])

        return cycles

    def run(self) -> CheckResult:
        """Run circular dependency detection."""
        issues = []

        python_files = self._get_python_files()

        if not python_files:
            return CheckResult(check=self.name, passed=True, issues=[])

        # Build import graph
        graph = {}
        all_modules = set()

        # First pass: get all module names
        for file_path in python_files:
            module_name = self._module_name_from_path(file_path)
            all_modules.add(module_name)

        # Second pass: build import graph with only internal imports
        for file_path in python_files:
            module_name = self._module_name_from_path(file_path)
            imports = self._extract_imports(file_path)

            # Filter to only internal imports
            internal_imports = set()
            for imp in imports:
                # Check for relative imports or imports that match our modules
                if imp.startswith("."):
                    # Handle relative imports
                    if module_name:
                        parts = module_name.split(".")
                        if imp.startswith(".."):
                            # Go up one level
                            if len(parts) > 1:
                                base = ".".join(parts[:-1])
                                target = imp[2:]  # Remove '..'
                                full_import = f"{base}.{target}" if target else base
                            else:
                                full_import = imp[2:]  # Just remove '..'
                        else:
                            # Single dot - same package
                            base = ".".join(parts[:-1]) if "." in module_name else ""
                            target = imp[1:]  # Remove '.'
                            if base and target:
                                full_import = f"{base}.{target}"
                            else:
                                full_import = target or base

                        if full_import in all_modules:
                            internal_imports.add(full_import)
                else:
                    # Check if it's an internal module
                    if imp in all_modules:
                        internal_imports.add(imp)
                    else:
                        # Check if it's a submodule of any internal module
                        for mod in all_modules:
                            if imp.startswith(mod + ".") or mod.startswith(imp + "."):
                                internal_imports.add(imp)
                                break

            graph[module_name] = internal_imports

        # Detect cycles
        cycles = self._detect_cycles(graph)

        for cycle in cycles:
            if len(cycle) > 1:  # Only report actual cycles
                cycle_str = " -> ".join(cycle)
                issues.append(
                    Issue(
                        check=self.name,
                        severity=Severity.ERROR,
                        description=f"Circular import detected: {cycle_str}",
                        impact=Impact.CRITICAL,
                        explanation=(
                            "Circular imports can cause runtime failures when "
                            "modules are loaded. They make code harder to "
                            "understand and test."
                        ),
                        override_question=(
                            "This is a serious issue that can break your "
                            "package. Are you sure you want to release anyway?"
                        ),
                    )
                )

        return CheckResult(
            check=self.name,
            passed=len(issues) == 0,
            issues=issues,
        )

    def can_fix(self) -> bool:
        """Return True if this check can automatically fix issues."""
        return False  # Circular dependencies require manual refactoring
