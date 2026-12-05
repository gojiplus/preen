"""Codespell spell checking check."""

import re
import subprocess
from pathlib import Path

from .base import Check, CheckResult, Fix, Impact, Issue, Severity, bundled_tool

# Files whose content is prose or code, where a codespell suggestion is safe
# to apply unattended.
AUTO_FIXABLE_SUFFIXES = frozenset({".md", ".rst", ".txt", ".py"})

CHECKABLE_SUFFIXES = frozenset(
    {".md", ".rst", ".txt", ".py", ".toml", ".yaml", ".yml", ".cfg", ".ini", ".sh"}
)

# Directory names that hold test data rather than prose. A "misspelling" in a
# fixture is as likely to be a real proper noun -- auto-applying the
# suggestion once turned "Denis Leary" into "Leery" in a transcript fixture.
NEVER_AUTO_DIRS = frozenset({"data", "fixtures", "testdata", "samples", "golden"})

NEVER_CHECK_DIRS = NEVER_AUTO_DIRS | {"cache"}

COMMAND_BATCH_SIZE = 200


def is_auto_fixable(file_path: Path) -> bool:
    """Return True if a codespell suggestion for this file is safe to auto-apply.

    Args:
        file_path: Repo-relative path to the file.

    Returns:
        True for prose and code files outside data/fixture directories.
    """
    if any(part.lower() in NEVER_AUTO_DIRS for part in file_path.parts):
        return False
    return file_path.suffix.lower() in AUTO_FIXABLE_SUFFIXES


class CodespellCheck(Check):
    """Check spelling, in US English, in documentation and code using codespell."""

    @property
    def name(self) -> str:
        """Return the name of this check."""
        return "codespell"

    @property
    def description(self) -> str:
        """Return a description of what this check does."""
        return "Check spelling, in US English, with codespell"

    def _parse_codespell_output(self, output: str) -> list[Issue]:
        """Parse codespell output and convert to Issue objects."""
        issues = []

        # path/to/file.py:line: word ==> suggestion
        # A misspelled file name (--check-filenames) is reported without a
        # line. It is tried second so a path containing ": " keeps its line.
        in_content = r"^(.+?):(\d+): (.+) ==> (.+)$"
        in_name = r"^(.+?)(): (.+) ==> (.+)$"

        for line in output.strip().split("\n"):
            if not line.strip():
                continue

            match = re.match(in_content, line) or re.match(in_name, line)
            if match:
                file_path, line_num, misspelled, suggestion = match.groups()

                # Convert absolute path to relative
                try:
                    rel_path = Path(file_path).relative_to(self.project_dir)
                except ValueError:
                    # If path is not under project_dir, use as-is
                    rel_path = Path(file_path)

                issues.append(
                    Issue(
                        check=self.name,
                        severity=Severity.WARNING,
                        description=f"'{misspelled}' should be '{suggestion}'",
                        file=rel_path,
                        line=int(line_num) if line_num else None,
                        impact=Impact.CRITICAL,
                        explanation=(
                            f"Spelling error: '{misspelled}' should be "
                            f"'{suggestion}'. The standard is US English "
                            "everywhere, so a misspelling blocks a release."
                        ),
                    )
                )

        return issues

    def _get_codespell_command(
        self, target: Path | list[Path] | None = None
    ) -> list[str]:
        """Build codespell command with appropriate options.

        Args:
            target: Repo-relative path or paths to check, defaulting to the
                whole project.

        Returns:
            The argv list.
        """
        cmd = [bundled_tool("codespell")]

        # codespell auto-discovers setup.cfg/.codespellrc/tox.ini but NOT
        # pyproject.toml -- [tool.codespell] is read only when --toml points
        # at the file. Without this a repo's skip list is silently ignored.
        pyproject = self.project_dir / "pyproject.toml"
        if pyproject.exists():
            cmd.extend(["--toml", str(pyproject)])

        # Add skip patterns for common directories/files that don't need spell checking
        skip_patterns = [
            *sorted(self.lint_excluded_dirs()),
            "*.pyc",
            "*.egg-info",
            "*.ipynb",
            "uv.lock",
        ]

        cmd.extend(["--skip", ",".join(skip_patterns)])

        # Focus on text files and code
        # Don't spell check binary files, images, etc.
        # The standard is US English. codespell's default dictionaries are
        # "clear,rare", and en-GB_to_en-US adds British spellings. Data and
        # fixture directories are never read, so a place name in a gazetteer
        # keeps its spelling.
        cmd.extend(["--builtin", "clear,rare,en-GB_to_en-US"])

        cmd.extend(
            [
                "--check-filenames",  # Also check file names
                "--quiet-level",
                "2",  # Suppress binary file warnings
            ]
        )

        # Relative to the cwd the command runs in, so that repo-relative skip
        # globs in [tool.codespell] match the paths codespell actually sees.
        if isinstance(target, list):
            cmd.extend(str(path) for path in target)
        else:
            cmd.append(str(target) if target is not None else ".")

        return cmd

    def _candidate_files(self) -> list[Path]:
        """Return text/code files that are tracked or not ignored by Git.

        Returns:
            Sorted repo-relative paths suitable for passing to codespell.
        """
        paths = self.project_files()

        return sorted(
            path
            for path in paths
            if path.suffix.lower() in CHECKABLE_SUFFIXES
            and not self.is_lint_excluded(path)
            and not any(part.lower() in NEVER_CHECK_DIRS for part in path.parts)
        )

    def run(self) -> CheckResult:
        """Run codespell check."""
        issues: list[Issue] = []

        # Check if codespell is available
        missing = self.missing_tool(
            [bundled_tool("codespell"), "--version"],
            "codespell",
            explanation=(
                "codespell is required for spell checking documentation and comments"
            ),
            impact=Impact.CRITICAL,
        )
        if missing is not None:
            return missing

        candidates = self._candidate_files()
        for start in range(0, len(candidates), COMMAND_BATCH_SIZE):
            cmd = self._get_codespell_command(
                candidates[start : start + COMMAND_BATCH_SIZE]
            )
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                cwd=self.project_dir,
            )

            # codespell returns 0 when clean and a positive count otherwise.
            if result.returncode == 0:
                continue
            output = result.stdout or result.stderr
            found = self._parse_codespell_output(output)
            if found:
                issues.extend(found)
                continue
            # Usage text for a bad option in the repo's config lands here too.
            detail = output.strip().splitlines()[-1] if output.strip() else ""
            issues.append(
                Issue(
                    check=self.name,
                    severity=Severity.WARNING,
                    description=(
                        "codespell error: "
                        f"codespell exited with code {result.returncode}"
                        + (f": {detail}" if detail else "")
                    ),
                    impact=Impact.CRITICAL,
                    explanation=(
                        "codespell failed without reporting a misspelling, so "
                        "the spelling of some files was not checked"
                    ),
                )
            )

        self._attach_fixes(issues)

        return CheckResult(
            check=self.name,
            passed=len(issues) == 0,
            issues=issues,
        )

    def can_fix(self) -> bool:
        """Return True if this check can automatically fix issues."""
        return True  # Codespell can auto-fix spelling errors

    def _attach_fixes(self, issues: list[Issue]) -> None:
        """Attach one fix per file to the first issue found in that file.

        Fixing per file rather than per repo means the human confirming a
        change sees one file's diff at a time, and lets fixes for content
        codespell cannot judge be held back from ``--auto``.

        Args:
            issues: Parsed issues, mutated in place.
        """
        seen: set[Path] = set()
        for issue in issues:
            # codespell rewrites contents, never names, so a misspelled file
            # name (no line) has nothing it can apply.
            if issue.file is None or issue.line is None or issue.file in seen:
                continue
            seen.add(issue.file)
            count = sum(
                1
                for other in issues
                if other.file == issue.file and other.line is not None
            )
            issue.proposed_fix = self._get_fix_for_file(issue.file, count)

    def _get_fix_for_file(self, rel_path: Path, count: int) -> Fix:
        """Create a Fix that applies codespell's corrections to a single file.

        Args:
            rel_path: Repo-relative path to the file.
            count: How many misspellings the file has.

        Returns:
            The fix, flagged for confirmation unless the file is prose or code.
        """

        def apply_codespell_fix() -> None:
            """Apply codespell automatic fixes to this file."""
            cmd = self._get_codespell_command(rel_path)
            cmd.insert(-1, "--write-changes")
            subprocess.run(
                cmd,
                cwd=self.project_dir,
                check=False,  # Don't raise on exit code 1 (fixes applied)
            )

        cmd = self._get_codespell_command(rel_path)
        cmd.insert(-1, "--diff")
        diff_result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=self.project_dir,
        )
        diff_output = diff_result.stdout or "No diff available"

        auto_ok = is_auto_fixable(rel_path)
        description = f"Fix {count} spelling error(s) in {rel_path}"
        if not auto_ok:
            description += " (needs confirmation: not prose or code)"

        return Fix(
            description=description,
            diff=diff_output,
            apply=apply_codespell_fix,
            requires_confirmation=not auto_ok,
        )
