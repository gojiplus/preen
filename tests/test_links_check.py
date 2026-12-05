"""Tests for the link check (file collection and result mapping, not network).

Extraction and fetching are lychee's job now, so these cover the two halves
preen still owns: which files get handed to lychee, and how its report becomes
Issues. One test does run the real binary, offline, to pin the contract this
mapping depends on -- that a broken link comes back with a file, a line and a
status code.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from preen.checks.base import Impact, Severity
from preen.checks.links import LinkCheck


def _url(host_and_path: str) -> str:
    """Build an ``https://`` URL from a host+path.

    Split from the scheme so this test file's own source text never
    contains a literal URL that preen's own `links` check would try to
    reach when it scans the preen repo.

    Args:
        host_and_path: Everything after the scheme.

    Returns:
        The assembled URL.
    """
    return "https://" + host_and_path


def _report(path: Path, *entries: dict) -> dict:
    """Build a minimal lychee JSON report.

    Args:
        path: File the entries belong to.
        entries: lychee ``error_map`` entries.

    Returns:
        A report shaped like lychee's ``--format json`` output.
    """
    return {"error_map": {str(path): list(entries)}}


def _entry(url: str, *, code: int | None = None, line: int = 1, text: str = "") -> dict:
    """Build one lychee error entry.

    Args:
        url: The URL that failed.
        code: HTTP status, or None for a transport-level failure.
        line: Line the URL appeared on.
        text: Error detail, for the no-status case.

    Returns:
        An entry shaped like an element of lychee's ``error_map`` lists.
    """
    status: dict = {"code": code} if code is not None else {"details": text}
    return {"url": url, "status": status, "span": {"line": line, "column": 1}}


def _stub(monkeypatch, report: dict) -> None:
    """Make ``_run_lychee`` return a fixed report.

    Args:
        monkeypatch: pytest fixture.
        report: Report to return.
    """
    monkeypatch.setattr(LinkCheck, "_run_lychee", lambda self, files: (report, ""))


def test_no_files_no_urls_passes(tmp_path: Path) -> None:
    result = LinkCheck(tmp_path).run()
    assert result.passed
    assert result.issues == []


def test_file_with_no_urls_passes(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "README.md").write_text("Just prose, no links here.\n")
    _stub(monkeypatch, {"error_map": {}})
    result = LinkCheck(tmp_path).run()
    assert result.passed


def test_dead_link_flagged(tmp_path: Path, monkeypatch) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(f"Broken: {_url('dead.example-real.test/x')}\n")
    _stub(
        monkeypatch,
        _report(
            readme,
            _entry(_url("dead.example-real.test/x"), text="Connection refused"),
        ),
    )
    result = LinkCheck(tmp_path).run()
    assert not result.passed
    assert len(result.issues) == 1
    issue = result.issues[0]
    assert issue.severity == Severity.ERROR
    assert "Dead link" in issue.description
    assert issue.impact == Impact.CRITICAL  # README is a critical file


def test_client_error_flagged_as_warning(tmp_path: Path, monkeypatch) -> None:
    notes = tmp_path / "notes.txt"
    notes.write_text(_url("real-domain-example.test/missing") + "\n")
    _stub(
        monkeypatch,
        _report(notes, _entry(_url("real-domain-example.test/missing"), code=404)),
    )
    result = LinkCheck(tmp_path).run()
    assert not result.passed
    issue = result.issues[0]
    assert issue.severity == Severity.WARNING
    assert "HTTP 404" in issue.description


def test_server_error_flagged(tmp_path: Path, monkeypatch) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(_url("real-domain-example.test/broken") + "\n")
    _stub(
        monkeypatch,
        _report(readme, _entry(_url("real-domain-example.test/broken"), code=500)),
    )
    result = LinkCheck(tmp_path).run()
    assert not result.passed
    assert "Server error" in result.issues[0].description
    assert result.issues[0].impact == Impact.CRITICAL


@pytest.mark.parametrize("code", [502, 503, 504])
def test_transient_server_codes_are_reported_but_do_not_gate(
    tmp_path: Path, monkeypatch, code: int
) -> None:
    # A README link, where any gating finding would be critical: the
    # 2026-11-30 fleet failures were github.com 503s on README links.
    readme = tmp_path / "README.md"
    url = _url("github.com/gojiplus/preen/blob/main/LICENSE")
    readme.write_text(url + "\n")
    _stub(monkeypatch, _report(readme, _entry(url, code=code)))
    result = LinkCheck(tmp_path).run()
    assert result.passed
    (issue,) = result.issues
    assert f"HTTP {code}" in issue.description
    assert issue.severity == Severity.INFO
    assert issue.impact == Impact.INFORMATIONAL


def test_strict_check_passes_on_a_transient_503(tmp_path: Path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from preen.cli import app

    readme = tmp_path / "README.md"
    url = _url("github.com/gojiplus/preen/blob/main/LICENSE")
    readme.write_text(url + "\n")
    _stub(monkeypatch, _report(readme, _entry(url, code=503)))
    monkeypatch.chdir(tmp_path)
    ok = CliRunner().invoke(app, ["check", "--strict", "--only", "links"])
    assert ok.exit_code == 0, ok.output

    _stub(monkeypatch, _report(readme, _entry(url, code=500)))
    failed = CliRunner().invoke(app, ["check", "--strict", "--only", "links"])
    assert failed.exit_code == 1, failed.output


@pytest.mark.parametrize("code", [400, 401, 403, 405, 429])
def test_auth_and_rate_limit_codes_not_flagged(
    tmp_path: Path, monkeypatch, code: int
) -> None:
    """400/401/403/405/429 mean the server answered, not that the link is dead.

    A 400 is an API base URL saying "you gave me no parameters", which is proof
    the endpoint is alive. See IGNORED_STATUS_CODES for the worked example.
    """
    notes = tmp_path / "notes.txt"
    notes.write_text(_url("a-real-domain.test/x") + "\n")
    _stub(monkeypatch, _report(notes, _entry(_url("a-real-domain.test/x"), code=code)))
    result = LinkCheck(tmp_path).run()
    assert result.passed


def test_line_number_is_carried_through(tmp_path: Path, monkeypatch) -> None:
    notes = tmp_path / "notes.txt"
    notes.write_text("\n\n" + _url("a-real-domain.test/x") + "\n")
    _stub(
        monkeypatch,
        _report(notes, _entry(_url("a-real-domain.test/x"), code=404, line=3)),
    )
    issue = LinkCheck(tmp_path).run().issues[0]
    assert issue.line == 3
    assert issue.file == Path("notes.txt")


def test_hidden_and_excluded_dirs_skipped(tmp_path: Path) -> None:
    hidden = tmp_path / ".git"
    hidden.mkdir()
    (hidden / "config.md").write_text(_url("a-real-domain.test/hidden") + "\n")
    excluded = tmp_path / ".venv"
    excluded.mkdir()
    (excluded / "notes.txt").write_text(_url("a-real-domain.test/venv") + "\n")

    assert LinkCheck(tmp_path)._collect_files() == []


def test_collect_files_finds_scannable_files(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("x\n")
    (tmp_path / "notes.txt").write_text("x\n")
    (tmp_path / "image.png").write_bytes(b"\x89PNG")

    found = {p.name for p in LinkCheck(tmp_path)._collect_files()}
    assert found == {"README.md", "notes.txt"}


def test_collect_files_honors_gitignore(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("cache/\n")
    (tmp_path / "README.md").write_text("checked\n")
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "scraped.json").write_text(
        f'{{"url": "{_url("dead.example-real.test/x")}"}}\n'
    )

    assert LinkCheck(tmp_path)._collect_files() == [tmp_path / "README.md"]


def test_collect_files_falls_back_when_git_fails(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / "README.md").write_text("checked\n")

    def fail_git(*args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr("preen.checks.links.subprocess.run", fail_git)

    assert LinkCheck(tmp_path)._collect_files() == [tmp_path / "README.md"]


def test_missing_binary_says_the_scan_did_not_run(tmp_path: Path, monkeypatch) -> None:
    """A scan that never happened must not read as a clean bill of health.

    An empty report was indistinguishable from "every link is healthy" -- the
    same shape as the pydoclint false pass. It still must not gate: a missing
    binary is preen's problem, not the repo's.
    """
    (tmp_path / "README.md").write_text(f"{_url('a-real-domain.example.com/x')}\n")
    monkeypatch.setattr(LinkCheck, "_lychee_binary", lambda self: None)

    result = LinkCheck(tmp_path).run()

    assert result.passed
    assert len(result.issues) == 1
    assert result.issues[0].impact == Impact.INFORMATIONAL
    assert "Links were not checked" in result.issues[0].description


@pytest.mark.skipif(shutil.which("lychee") is None, reason="lychee not installed")
def test_real_lychee_extracts_urls_the_old_regex_truncated(tmp_path: Path) -> None:
    """The regression this rewrite exists for.

    The previous extractor's path class was ``[-\\w/_.~%@+]`` and its query
    class ``[-\\w&=%.]``. Parentheses, a semicolon, a comma and a colon inside
    a query value each ended the match early, yielding a *different, shorter*
    URL -- which may still answer 200 while the real link goes unchecked, or
    404 and report a healthy link as dead.

    ``--dump`` extracts without fetching, so this needs no network.
    """
    tricky = [
        _url("en.wikipedia.org/wiki/Ruby_(programming_language)"),
        _url("github.com/search?q=a+b&sort=date:desc"),
        _url("gitlab.com/api/v4/items;type=a,b"),
    ]
    doc = tmp_path / "README.md"
    doc.write_text("".join(f"see {u} here\n" for u in tricky))

    binary = shutil.which("lychee")
    assert binary is not None

    dumped = subprocess.run(
        [
            binary,
            "--no-progress",
            "--dump",
            "--scheme",
            "http",
            "--scheme",
            "https",
            str(doc),
        ],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()

    assert sorted(dumped) == sorted(tricky)


def _dump_after_excludes(doc: Path) -> list[str]:
    """URLs lychee would fetch from `doc`, with the check's own excludes applied.

    Args:
        doc: File to extract URLs from.

    Returns:
        The URLs that survive DEFAULT_SKIP_PATTERNS. ``--dump`` extracts without
        fetching, so this needs no network.
    """
    binary = shutil.which("lychee")
    assert binary is not None
    cmd = [binary, "--no-progress", "--dump", "--scheme", "http", "--scheme", "https"]
    for pattern in LinkCheck.DEFAULT_SKIP_PATTERNS:
        cmd += ["--exclude", pattern]
    cmd.append(str(doc))
    return subprocess.run(
        cmd, capture_output=True, text=True, check=False
    ).stdout.split()


def test_template_urls_are_not_fetched(tmp_path: Path) -> None:
    """A URL with a {placeholder} is source code, not a link.

    The check scans .py files, so every f-string URL is extracted verbatim and
    fetched with the braces still in it -- a 404 by construction that says
    nothing about the real URL. gojiplus/get-weather-data had five of these and
    nothing else wrong.
    """
    templates = [
        _url("www.ncei.noaa.gov/pub/data/ghcn/daily/by_year/{year}.csv.gz"),
        _url("api.example-real-host.org/v1/{station_id}/data"),
    ]
    doc = tmp_path / "fetch.py"
    doc.write_text("".join(f'URL = "{u}"\n' for u in templates))

    assert _dump_after_excludes(doc) == []


def test_urls_without_placeholders_are_still_fetched(tmp_path: Path) -> None:
    real = [_url("www.ncei.noaa.gov/pub/data/ghcn/daily/by_year/2024.csv.gz")]
    doc = tmp_path / "fetch.py"
    doc.write_text("".join(f'URL = "{u}"\n' for u in real))

    assert _dump_after_excludes(doc) == real


def test_lychee_toml_exclude_applies_whatever_the_working_directory(
    tmp_path: Path, monkeypatch
) -> None:
    """A repo's lychee.toml excludes are honored when preen runs from elsewhere.

    lychee looks for lychee.toml only in its working directory, and preen is
    often launched from outside the project (`preen check path/to/repo`).
    Real binary: the host never resolves, so without the exclude the link is
    a DNS failure whether or not the machine is online.
    """
    if shutil.which("lychee") is None and LinkCheck(tmp_path)._lychee_binary() is None:
        pytest.skip("lychee is not installed")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text(_url("nothing-here.preen-test-zz.com/x") + "\n")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    assert not LinkCheck(repo).run().passed

    (repo / "lychee.toml").write_text("exclude = ['preen-test-zz']\n")

    result = LinkCheck(repo).run()
    assert result.passed
    assert result.issues == []


def test_a_relative_project_path_is_checked(tmp_path: Path, monkeypatch) -> None:
    """`preen check repo` from the parent directory checks repo's links.

    lychee runs inside the project, so a file path relative to the caller's
    directory would name a file that does not exist there (repo/repo/...),
    lychee would print no report, and no link would be checked.
    """
    if shutil.which("lychee") is None and LinkCheck(tmp_path)._lychee_binary() is None:
        pytest.skip("lychee is not installed")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text(_url("nothing-here.preen-test-zz.com/x") + "\n")
    monkeypatch.chdir(tmp_path)

    result = LinkCheck(Path("repo")).run()

    assert not result.passed
    assert [issue.file for issue in result.issues] == [Path("README.md")]


def test_an_unreadable_lychee_toml_fails_the_check(tmp_path: Path) -> None:
    """A broken lychee.toml must not switch link checking off.

    lychee refuses to start and prints no report. That is the repo's own
    config, unlike a missing binary, so it gates, and lychee's reason is shown.
    """
    if shutil.which("lychee") is None and LinkCheck(tmp_path)._lychee_binary() is None:
        pytest.skip("lychee is not installed")
    (tmp_path / "README.md").write_text(_url("nothing-here.preen-test-zz.com/x") + "\n")
    (tmp_path / "lychee.toml").write_text("exclude = [\n")

    result = LinkCheck(tmp_path).run()

    assert not result.passed
    assert len(result.issues) == 1
    assert result.issues[0].severity == Severity.ERROR
    assert "lychee.toml" in result.issues[0].description


def test_lychee_toml_is_not_scanned(tmp_path: Path) -> None:
    """Its exclude patterns are regexes, not links (issue #52)."""
    (tmp_path / "lychee.toml").write_text("exclude = []\n")
    (tmp_path / "notes.toml").write_text("x = 1\n")

    names = [path.name for path in LinkCheck(tmp_path)._collect_files()]

    assert names == ["notes.toml"]


def test_a_nested_lychee_toml_is_scanned(tmp_path: Path) -> None:
    """lychee reads only the root file; one deeper is ordinary TOML."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "lychee.toml").write_text("x = 1\n")

    found = LinkCheck(tmp_path)._collect_files()

    assert found == [tmp_path / "sub" / "lychee.toml"]


def test_leftover_link_ignore_is_an_error(tmp_path: Path, monkeypatch) -> None:
    """Dropping the old key silently would turn its URLs into failures with no
    pointer to why."""
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\n\n[tool.preen]\nlink_ignore = ["api"]\n'
    )
    _stub(monkeypatch, {"error_map": {}})

    result = LinkCheck(tmp_path).run()

    assert not result.passed
    assert "lychee.toml" in result.issues[0].description
    assert result.issues[0].impact == Impact.CRITICAL


def test_can_fix_false(tmp_path: Path) -> None:
    assert LinkCheck(tmp_path).can_fix() is False


def test_reserved_domains_are_never_a_finding(tmp_path: Path) -> None:
    """RFC 2606 / 6761 reserve these names so they never resolve.

    Putting one in a fixture, a docstring example or a placeholder config is
    the correct thing to do, so a DNS failure from it is documented behavior
    rather than a defect. naampy had zero critical and zero important findings
    and still exited 1 under --strict on four `example.invalid` hits alone
    (issue #34).

    Run against the real binary, because the rule lives in lychee's own
    defaults rather than in `DEFAULT_SKIP_PATTERNS`. Asserting it here means
    that if lychee ever drops the default, this test says so instead of every
    fleet repo's --strict exit code. No network: lychee excludes these before
    it resolves anything.
    """
    if shutil.which("lychee") is None and LinkCheck(tmp_path)._lychee_binary() is None:
        pytest.skip("lychee is not installed")

    (tmp_path / "README.md").write_text(
        "\n".join(
            _url(host)
            for host in (
                "example.invalid/f",
                "sub.example.invalid/f",
                "svc.test/y",
                "docs.example/x",
                "api.localhost/z",
            )
        )
        + "\n"
    )

    result = LinkCheck(tmp_path).run()

    assert result.passed
    assert result.issues == []


def test_a_genuinely_dead_link_in_pyproject_is_still_reported(
    tmp_path: Path, monkeypatch
) -> None:
    """pyproject.toml is scanned like any other file."""
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n')
    _stub(
        monkeypatch,
        _report(
            tmp_path / "pyproject.toml",
            _entry(_url("gone.example.org/docs"), code=404),
        ),
    )

    result = LinkCheck(tmp_path).run()

    assert not result.passed
    assert "gone.example.org" in result.issues[0].description
