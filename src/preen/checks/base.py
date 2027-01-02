"""Base classes for the check framework."""

import os
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


def bundled_tool(name: str) -> str:
    """Return the executable installed with a tool preen depends on.

    preen pins codespell and pydoclint, and a bare name finds whatever comes
    first on PATH instead. Run from its entry point without its environment
    activated (pipx, a bare venv path), preen picked up Homebrew's codespell
    2.4.1, which ignores ``codespell:ignore-next-line``, and failed its own
    0.12.0 release check where the bundled 2.4.3 passes.

    The script's location comes from the distribution's own file list, as
    for jscpd in ``duplicates``: installers put it in the environment's
    scripts directory, or the user base for ``pip --user``, so no fixed
    directory is right for all of them.

    Args:
        name: The distribution's name, which is also its script's name.

    Returns:
        The installed script when the distribution records an executable one,
        else ``name`` itself. A bare name lets the subprocess search PATH from
        the directory it runs in; ``shutil.which`` here would resolve a
        relative PATH entry against preen's own working directory instead.
    """
    try:
        files = metadata.distribution(name).files or []
    except metadata.PackageNotFoundError:
        files = []
    for file in files:
        if file.name in (name, f"{name}.exe") and file.parent.name in (
            "bin",
            "Scripts",
        ):
            path = Path(str(file.locate())).resolve()
            if path.is_file() and os.access(path, os.X_OK):
                return str(path)
    return name


class Severity(Enum):
    """Severity levels for issues."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class Impact(Enum):
    """Impact classification for release workflow decision making."""

    CRITICAL = "critical"  # Must fix - blocks release (security, broken builds)
    IMPORTANT = "important"  # Should fix but can override (style, deprecations)
    INFORMATIONAL = "info"  # Nice to fix (suggestions, optimizations)


@dataclass
class Fix:
    """Represents a proposed fix for an issue."""

    description: str
    diff: str
    apply: Callable[[], None]
    #: Refuse to apply this fix non-interactively. For fixes that rewrite
    #: content a tool cannot judge — a misspelling inside a data fixture may
    #: be a real proper noun — a human has to look at the diff first.
    requires_confirmation: bool = False

    def preview(self) -> str:
        """Return a preview of the fix as a diff."""
        return self.diff


@dataclass
class Issue:
    """Represents an issue found by a check."""

    check: str
    severity: Severity
    description: str
    file: Path | None = None
    line: int | None = None
    proposed_fix: Fix | None = None
    impact: Impact = Impact.IMPORTANT  # Default to important (can override)
    explanation: str = ""  # Why this issue matters
    override_question: str = ""  # Custom question for override prompt

    def __str__(self) -> str:
        """Return a human-readable one-line summary of the issue."""
        location = ""
        if self.file:
            location = f" in {self.file}"
            if self.line:
                location += f":{self.line}"
        return f"[{self.severity.value}] {self.check}: {self.description}{location}"

    def get_impact_symbol(self) -> str:
        """Get emoji symbol for impact level."""
        symbols = {
            Impact.CRITICAL: "🚫",
            Impact.IMPORTANT: "⚠️",
            Impact.INFORMATIONAL: "(i)",
        }
        return symbols[self.impact]

    def is_blocking(self) -> bool:
        """Return True if this issue should block release by default."""
        return self.impact == Impact.CRITICAL

    def can_override(self) -> bool:
        """Return True if this issue can be overridden in interactive mode."""
        return self.impact in [Impact.IMPORTANT, Impact.INFORMATIONAL]


@dataclass
class CheckResult:
    """Result of running a check."""

    check: str
    passed: bool
    issues: list[Issue] = field(default_factory=list)
    duration: float = 0.0

    @property
    def has_errors(self) -> bool:
        """Return True if any issues are errors."""
        return any(issue.severity == Severity.ERROR for issue in self.issues)

    @property
    def has_warnings(self) -> bool:
        """Return True if any issues are warnings."""
        return any(issue.severity == Severity.WARNING for issue in self.issues)

    @property
    def has_blocking_issues(self) -> bool:
        """Return True if any issues are blocking (critical impact)."""
        return any(issue.is_blocking() for issue in self.issues)

    @property
    def has_overridable_issues(self) -> bool:
        """Return True if any issues can be overridden."""
        return any(issue.can_override() for issue in self.issues)

    def get_issues_by_impact(self, impact: Impact) -> list[Issue]:
        """Get all issues with a specific impact level."""
        return [issue for issue in self.issues if issue.impact == impact]


class Check(ABC):
    """Abstract base class for all checks."""

    #: Directories never worth checking, regardless of repo config.
    DEFAULT_EXCLUDES = frozenset(
        {
            ".git",
            ".tox",
            ".venv",
            "venv",
            "__pycache__",
            ".pytest_cache",
            ".mypy_cache",
            ".ruff_cache",
            "node_modules",
            "dist",
            "build",
        }
    )

    def __init__(self, project_dir: Path):
        """Initialize the check.

        Args:
            project_dir: Path to the project directory.
        """
        self.project_dir = project_dir
        self._lint_excluded_dirs: frozenset[str] | None = None

    def excluded_dirs(self) -> frozenset[str]:
        """Directory names no check should ever look at.

        Caches, build output and virtualenvs -- nothing a repo can configure.

        Returns:
            The default exclusion set.
        """
        return self.DEFAULT_EXCLUDES

    def lint_excluded_dirs(self) -> frozenset[str]:
        """Directory names a *scanner* should skip.

        Adds the repo's own ``[tool.ruff]`` ``exclude``/``extend-exclude``
        entries to :meth:`excluded_dirs`, for checks where "don't lint this"
        genuinely means "don't read this" -- spell checking, link scanning,
        import graphs.

        Deliberately not the default. Folding these into every check let a
        lint-scope setting switch off a packaging one: ``extend-exclude =
        ["data"]`` made ``indicate/data/**`` invisible to ``runtime-assets``,
        so the wheel-contents check passed on a tree full of ``.safetensors``
        (issue #59).

        Returns:
            The default exclusion set plus ruff's directory-name excludes.
        """
        if self._lint_excluded_dirs is None:
            names = set(self.DEFAULT_EXCLUDES)
            pyproject = self.project_dir / "pyproject.toml"
            if pyproject.exists():
                import tomllib

                try:
                    ruff = (
                        tomllib.loads(pyproject.read_text())
                        .get("tool", {})
                        .get("ruff", {})
                    )
                except tomllib.TOMLDecodeError, OSError:
                    ruff = {}
                for key in ("exclude", "extend-exclude"):
                    for entry in ruff.get(key, []):
                        # Only plain directory names scope cleanly here
                        if "*" not in entry and "/" not in entry:
                            names.add(entry)
            self._lint_excluded_dirs = frozenset(names)
        return self._lint_excluded_dirs

    def missing_tool(
        self,
        version_cmd: list[str],
        tool: str,
        *,
        explanation: str = "",
        impact: Impact = Impact.IMPORTANT,
    ) -> CheckResult | None:
        """Return a failed result if a tool this check runs is not installed.

        Args:
            version_cmd: The tool's ``--version`` command line.
            tool: The tool's name, as installed with pip.
            explanation: Why the check needs it.
            impact: How seriously a missing tool counts.

        Returns:
            None when ``version_cmd`` runs, otherwise a failed CheckResult.
        """
        try:
            subprocess.run(
                version_cmd, capture_output=True, check=True, cwd=self.project_dir
            )
        except subprocess.SubprocessError, FileNotFoundError:
            return CheckResult(
                check=self.name,
                passed=False,
                issues=[
                    Issue(
                        check=self.name,
                        severity=Severity.ERROR,
                        description=(
                            f"{tool} is not installed. Install with: pip install {tool}"
                        ),
                        impact=impact,
                        explanation=explanation,
                    )
                ],
            )
        return None

    def package_dirs(self) -> list[Path]:
        """Locate the project's import packages.

        A directory under ``src/`` holding an ``__init__.py``, or, without
        ``src/``, such a directory at the project root outside the excluded
        ones. Scripts, notebooks and loose modules beside the package are not
        package code.

        Returns:
            The package directories, absolute, sorted by name.
        """
        # Under src/ every child is a package, even one named like an
        # artifact directory ("build"); at the root those names are artifacts.
        src = self.project_dir / "src"
        if src.is_dir():
            return sorted(d for d in src.iterdir() if (d / "__init__.py").exists())
        return sorted(
            d
            for d in self.project_dir.iterdir()
            if d.is_dir()
            and d.name not in self.excluded_dirs()
            and (d / "__init__.py").exists()
        )

    def project_files(self) -> list[Path]:
        """List the project's files: what Git tracks or would track.

        Untracked files count unless ignored, so a check sees new work before
        it is committed; a tracked file deleted from the working tree does not.
        Outside a Git checkout, every file counts.

        Returns:
            Project-relative paths, in no particular order.
        """
        if (self.project_dir / ".git").exists():
            try:
                result = subprocess.run(
                    [
                        "git",
                        "ls-files",
                        "-z",
                        "--cached",
                        "--others",
                        "--exclude-standard",
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                    cwd=self.project_dir,
                )
            except subprocess.SubprocessError, FileNotFoundError:
                pass
            else:
                return [
                    Path(value)
                    for value in result.stdout.split("\0")
                    if value and (self.project_dir / value).is_file()
                ]
        return [
            path.relative_to(self.project_dir)
            for path in self.project_dir.rglob("*")
            if path.is_file()
        ]

    def is_excluded(self, path: Path) -> bool:
        """Return True if a project-relative path lies under an excluded dir.

        Args:
            path: Path to test. Must be project-relative: an absolute path
                lets a component of the user's checkout location (``build``,
                ``dist``, ``venv``) match and silently drop the file.

        Returns:
            True when any component is an excluded directory name.
        """
        return any(part in self.excluded_dirs() for part in path.parts)

    def is_lint_excluded(self, path: Path) -> bool:
        """Return True if a project-relative path is out of scope for scanning.

        Args:
            path: Project-relative path to test.

        Returns:
            True when any component is in :meth:`lint_excluded_dirs`.
        """
        return any(part in self.lint_excluded_dirs() for part in path.parts)

    @property
    @abstractmethod
    def name(self) -> str:
        """Return the name of this check."""

    @property
    def description(self) -> str:
        """Return a description of what this check does."""
        return ""

    @abstractmethod
    def run(self) -> CheckResult:
        """Run the check and return the result.

        Returns:
            CheckResult containing any issues found.
        """

    def can_fix(self) -> bool:
        """Return True if this check can automatically fix issues."""
        return False
