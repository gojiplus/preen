r"""Link validation check.

URL extraction is delegated to lychee rather than done here with a regex.

The regex this replaced used explicit character classes for the path and query
-- ``[-\\w/_.~%@+]`` and ``[-\\w&=%.]`` -- and both were missing legal URL
characters. Parentheses, semicolons, commas, exclamation marks and a colon
inside a query value all terminated the match early, so a URL was not skipped
but *truncated*, which is worse: the shortened URL is a different URL. It may
still answer 200, and the real link goes unchecked; or it may 404, and the
check reports a dead link that is perfectly healthy. Five of seven realistic
URLs truncated, including a Wikipedia article whose title ends in
``(programming_language)``.

lychee is the same checker the R half of the fleet runs via r-canon's
reusable-link-check workflow, so both halves now agree on what a URL is.

A repo's own exclusions live in ``lychee.toml`` at its root, the file lychee
itself, the fleet's pre-commit hook and the R workflow all read. lychee only
looks for it in the working directory, so lychee runs from the project root.
"""

import json
import shutil
import subprocess
import sysconfig
import tomllib
from pathlib import Path
from typing import ClassVar

from .base import Check, CheckResult, Impact, Issue, Severity


def _has_link_ignore(project_dir: Path) -> bool:
    """Report whether pyproject.toml still sets ``[tool.preen] link_ignore``.

    The setting was removed in favor of ``lychee.toml``. A leftover entry would
    otherwise be dropped without a word, and the URLs it excused would start
    failing with nothing pointing at why.

    Args:
        project_dir: Project root.

    Returns:
        True when the old key is present.
    """
    pyproject = project_dir / "pyproject.toml"
    if not pyproject.is_file():
        return False
    try:
        data = tomllib.loads(pyproject.read_text())
    except (tomllib.TOMLDecodeError, OSError):
        return False
    return "link_ignore" in data.get("tool", {}).get("preen", {})


class LycheeFailedError(Exception):
    """lychee ran but printed no JSON report."""


class LinkCheck(Check):
    """Check for broken or dead links in project files."""

    # File patterns to scan
    SCAN_PATTERNS: ClassVar[set[str]] = {
        "*.md",
        "*.rst",
        "*.txt",
        "*.py",
        "*.toml",
        "*.yaml",
        "*.yml",
        "*.json",
        "*.cfg",
        "*.ini",
        "*.sh",
    }

    # Hosts that are placeholders rather than destinations. Anchored so that a
    # real host merely containing one of these names is still checked.
    #
    # The RFC 2606 / RFC 6761 reserved TLDs -- .invalid, .test, .example,
    # .localhost -- are deliberately absent: lychee 0.24 excludes them itself,
    # before resolving, so adding them here would be a second copy of a rule
    # that already holds. `test_reserved_domains_are_never_a_finding` runs the
    # real binary over them, so if that default ever changes the test says so
    # rather than a repo's --strict exit code.
    DEFAULT_SKIP_PATTERNS: ClassVar[tuple[str, ...]] = (
        r"^https?://localhost(:\d+)?([/?#]|$)",
        r"^https?://127\.0\.0\.1(:\d+)?([/?#]|$)",
        r"^https?://0\.0\.0\.0(:\d+)?([/?#]|$)",
        # RFC 2606 section 3 reserves these second-level names for
        # documentation. Unlike the reserved TLDs they do resolve, and lychee
        # checks them, so a 404 would otherwise be reported.
        r"^https?://([^/]*\.)?example\.(com|org|net)([/?#]|$)",
        r"^https?://([^/]*\.)?test\.com([/?#]|$)",
        r"^https?://([^/]*\.)?placeholder\.com([/?#]|$)",
        r"^https?://([^/]*\.)?your-domain\.com([/?#]|$)",
        # A URL carrying a {placeholder} is a template in source, not a link:
        # this check scans .py files, so every f-string and .format() target is
        # extracted verbatim. Fetching one with the braces still in it 404s by
        # construction, which says nothing about whether the real URL works.
        # lychee percent-encodes the braces, so match both forms.
        #
        # gojiplus/get-weather-data had five of these and nothing else wrong,
        # among them .../ghcn/daily/by_year/%7Byear%7D.csv.gz -- that is
        # `{year}`.
        r"(\{|%7[Bb])",
    )

    # Anti-bot and auth responses do not mean the link is dead for a human
    # reader, so they are collected by lychee and then dropped here rather than
    # passed to --accept. Keeping lychee strict leaves the severity decision in
    # one place.
    # 400 joins them for the same reason: an API base URL answers a bare GET
    # with "you did not give me parameters", which proves the endpoint is alive
    # rather than dead. gojiplus/get-weather-data documents three NOAA bases
    # that each 400 on their own and return 200 with the query the code
    # actually sends:
    #
    #   .../access/services/data/v1                                    -> 400
    #   .../access/services/data/v1?dataset=daily-summaries&stations=.. -> 200
    IGNORED_STATUS_CODES: ClassVar[frozenset[int]] = frozenset(
        {400, 401, 403, 405, 429}
    )

    # Bad gateway, service unavailable, gateway timeout: the server did not
    # judge the URL at all. 500 stays a finding, because an application that
    # errors on a page often errors on it every time.
    TRANSIENT_STATUS_CODES: ClassVar[frozenset[int]] = frozenset({502, 503, 504})

    NETWORK_TIMEOUT_SECONDS: ClassVar[int] = 300

    @property
    def name(self) -> str:
        """Return the name of this check."""
        return "links"

    @property
    def description(self) -> str:
        """Return a description of what this check does."""
        return "Check for broken or dead links in project files"

    def _lychee_binary(self) -> str | None:
        """Locate the lychee executable.

        Returns:
            Path to the binary, or None if it cannot be found.
        """
        found = shutil.which("lychee")
        if found:
            return found
        # lychee-bin installs into the interpreter's scripts directory, which is
        # not necessarily on PATH when preen is invoked via its own entry point.
        scripts = Path(sysconfig.get_path("scripts"))
        for candidate in (scripts / "lychee", scripts / "lychee.exe"):
            if candidate.is_file():
                return str(candidate)
        return None

    def _collect_files(self) -> list[Path]:
        """Gather the project files whose links should be checked.

        Returns:
            Sorted list of absolute paths.
        """
        paths = self.project_files()
        # Absolute, because lychee runs inside the project: a path relative to
        # the caller's directory would name a file that is not there.
        root = self.project_dir.resolve()

        return sorted(
            root / path
            for path in paths
            if any(path.match(pattern) for pattern in self.SCAN_PATTERNS)
            and not any(part.startswith(".") for part in path.parts)
            # Its exclude patterns are regexes, and lychee would extract
            # them as URLs and fetch them (issue #52). Only the root file is
            # lychee's config; one deeper is ordinary TOML.
            and path != Path("lychee.toml")
            and not self.is_lint_excluded(path)
        )

    def _run_lychee(self, files: list[Path]) -> tuple[dict | None, str]:
        """Run lychee over the given files and return its parsed JSON report.

        Args:
            files: Files to scan.

        Returns:
            The parsed report and an empty string, or ``(None, reason)`` when
            the scan did not happen. Returning an empty report for that case
            made "no links were checked" indistinguishable from "every link is
            healthy" -- the same shape as the pydoclint false pass.

        Raises:
            LycheeFailedError: lychee ran but printed no JSON report.
        """
        binary = self._lychee_binary()
        if binary is None:
            return None, "the lychee binary could not be found"

        # --scheme keeps this to web URLs. lychee will otherwise resolve
        # relative markdown links against the filesystem and report missing
        # files, which the regex this replaced never looked at. That may be
        # worth turning on, but it is a change of scope rather than a fix to
        # extraction, and it belongs in its own change.
        cmd = [
            binary,
            "--no-progress",
            "--format",
            "json",
            "--max-retries",
            "3",
            "--scheme",
            "http",
            "--scheme",
            "https",
        ]
        for pattern in self.DEFAULT_SKIP_PATTERNS:
            cmd += ["--exclude", pattern]
        cmd += [str(f) for f in files]

        try:
            # lychee exits non-zero when it finds broken links, so the exit code
            # is a result rather than a failure; the report is on stdout either
            # way.
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.NETWORK_TIMEOUT_SECONDS,
                check=False,
                # lychee reads the repo's lychee.toml and .lycheeignore from
                # the working directory and nowhere else.
                cwd=self.project_dir.resolve(),
            )
        except subprocess.TimeoutExpired:
            return None, (
                f"lychee did not finish within {self.NETWORK_TIMEOUT_SECONDS}s"
            )
        except OSError as exc:
            return None, f"lychee could not be run: {exc}"

        try:
            return json.loads(proc.stdout), ""
        except json.JSONDecodeError:
            # lychee started and gave no report: most often the repo's own
            # lychee.toml is unreadable (exit 3). That is the repo's problem,
            # unlike a missing binary, so it must not read as "not checked".
            detail = proc.stderr.strip() or f"exit code {proc.returncode}"
            raise LycheeFailedError(detail) from None

    def _get_impact_for_file(self, file_path: Path) -> Impact:
        """Determine impact level based on file location.

        Args:
            file_path: Path the link was found in.

        Returns:
            The impact level for issues in that file.
        """
        file_str = str(file_path).lower()

        # Critical files
        if any(
            critical in file_str for critical in ["readme", "docs/", "documentation"]
        ):
            return Impact.CRITICAL

        # Important files
        if (
            file_path.suffix in [".md", ".rst", ".yml", ".yaml"]
            or file_path.name == "pyproject.toml"
        ):
            return Impact.IMPORTANT

        # Everything else
        return Impact.INFORMATIONAL

    def _issue_for(self, rel_path: Path, entry: dict) -> Issue | None:
        """Turn one lychee error entry into an Issue.

        Args:
            rel_path: Project-relative path of the file the link appears in.
            entry: One element of a lychee ``error_map`` list.

        Returns:
            The Issue, or None if this status should not be reported.
        """
        url = entry.get("url", "")
        status = entry.get("status") or {}
        code = status.get("code")
        line = (entry.get("span") or {}).get("line")
        impact = self._get_impact_for_file(rel_path)

        if code is None:
            # No HTTP status at all: DNS failure, TLS failure, connection
            # refused, timeout.
            detail = status.get("details") or status.get("text") or "unreachable"
            return Issue(
                check=self.name,
                severity=Severity.ERROR,
                description=f"Dead link: {url} - {detail}",
                file=rel_path,
                line=line,
                impact=impact,
                explanation=f"Link appears to be dead or unreachable: {detail}",
            )

        if code in self.IGNORED_STATUS_CODES:
            return None

        if 400 <= code < 500:
            return Issue(
                check=self.name,
                severity=Severity.WARNING,
                description=f"Broken link: {url} (HTTP {code})",
                file=rel_path,
                line=line,
                impact=impact,
                explanation=(
                    f"Link returns HTTP {code}, indicating a client error "
                    "(page not found, forbidden, etc.)"
                ),
            )

        if code in self.TRANSIENT_STATUS_CODES:
            # Reported, but informational so --strict does not gate on it.
            # On 2026-11-30 eight Dependabot PRs across the fleet, opened
            # together, failed lint on github.com 503s for their own repos'
            # /blob/ pages, links that pass on each base branch. lychee's
            # GITHUB_TOKEN fallback does not help: for a public repo URL
            # with a path it reports
            # InvalidGithubUrl and keeps the 503 (lychee 0.24.2,
            # checker/website.rs, check_github).
            return Issue(
                check=self.name,
                severity=Severity.INFO,
                description=(
                    f"Link temporarily unavailable: {url} (HTTP {code}); "
                    "not counted as broken"
                ),
                file=rel_path,
                line=line,
                impact=Impact.INFORMATIONAL,
                explanation=(
                    f"HTTP {code} says the server, or a gateway in front of "
                    "it, could not answer right now. That describes the "
                    "moment of the check, not the link."
                ),
            )

        if 500 <= code < 600:
            return Issue(
                check=self.name,
                severity=Severity.WARNING,
                description=f"Server error for link: {url} (HTTP {code})",
                file=rel_path,
                line=line,
                impact=impact,
                explanation=f"Link returns HTTP {code}, indicating a server error",
            )

        return None

    def run(self) -> CheckResult:
        """Run the link check.

        Returns:
            The check result.
        """
        if _has_link_ignore(self.project_dir):
            return CheckResult(
                check=self.name,
                passed=False,
                issues=[
                    Issue(
                        check=self.name,
                        severity=Severity.ERROR,
                        description=(
                            "[tool.preen] link_ignore is no longer read; move "
                            "its patterns to `exclude` in lychee.toml"
                        ),
                        file=Path("pyproject.toml"),
                        impact=Impact.CRITICAL,
                        explanation=(
                            "lychee.toml at the repo root is the one place "
                            "link exclusions live, shared by preen, the "
                            "pre-commit hook and the CI link check."
                        ),
                    )
                ],
            )

        files = self._collect_files()
        if not files:
            return CheckResult(check=self.name, passed=True, issues=[])

        try:
            report, failure = self._run_lychee(files)
        except LycheeFailedError as exc:
            # Point at lychee.toml only when there is one to blame; its
            # `output` key also lands here, since the report then goes to a
            # file instead of stdout.
            hint = (
                "check lychee.toml, including any `output` key. "
                if (self.project_dir / "lychee.toml").is_file()
                else ""
            )
            return CheckResult(
                check=self.name,
                passed=False,
                issues=[
                    Issue(
                        check=self.name,
                        severity=Severity.ERROR,
                        description=(
                            "lychee ran but produced no report; "
                            f"{hint}lychee said: {exc}"
                        ),
                        impact=Impact.CRITICAL,
                        explanation=(
                            "An unreadable lychee.toml stops lychee before it "
                            "checks anything, so no link would be verified."
                        ),
                    )
                ],
            )
        if report is None:
            return CheckResult(
                check=self.name,
                passed=True,
                issues=[
                    Issue(
                        check=self.name,
                        severity=Severity.INFO,
                        description=f"Links were not checked: {failure}",
                        impact=Impact.INFORMATIONAL,
                        explanation=(
                            "No link in this repo has been verified. Install "
                            "lychee, or re-run with network access."
                        ),
                    )
                ],
            )
        error_map = report.get("error_map") or {}

        issues = []
        for raw_path, entries in error_map.items():
            path = Path(raw_path)
            try:
                rel_path = path.relative_to(self.project_dir.resolve())
            except ValueError:
                rel_path = path
            for entry in entries:
                issue = self._issue_for(rel_path, entry)
                if issue is not None:
                    issues.append(issue)

        return CheckResult(
            check=self.name,
            # Transient 502/503/504 come back as INFO and do not fail the check.
            passed=all(issue.severity == Severity.INFO for issue in issues),
            issues=issues,
        )

    def can_fix(self) -> bool:
        """Return True if this check can automatically fix issues.

        Returns:
            False; broken links have no mechanical fix.
        """
        return False
