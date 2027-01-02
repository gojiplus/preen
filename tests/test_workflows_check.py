"""Tests for the canon-owned workflow check."""

from pathlib import Path

from preen.checks.base import Impact, Severity
from preen.checks.workflows import WorkflowsCheck

CALLER = """\
name: Dependabot auto-merge
on:
  pull_request:
  schedule:
    - cron: "37 */3 * * *"
jobs:
  auto-merge:
    uses: gojiplus/py-canon/.github/workflows/reusable-dependabot-auto-merge.yml@v1
"""

# What 22 of the fleet's 26 repos were actually holding: the logic inlined,
# and -- the part that mattered -- no schedule, so nothing re-armed the
# auto-merge GitHub silently disarms.
STALE_COPY = """\
name: Dependabot auto-merge
on:
  pull_request:
jobs:
  auto-merge:
    runs-on: ubuntu-latest
    steps:
      - uses: dependabot/fetch-metadata@v3
      - run: gh pr merge --auto --squash "$PR_URL"
"""


def _workflow(tmp_path: Path, name: str, body: str) -> None:
    d = tmp_path / ".github" / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(body)


def test_no_workflows_passes(tmp_path: Path) -> None:
    """Absence is the template/files checks' business, not this one."""
    assert WorkflowsCheck(tmp_path).run().passed


def test_caller_passes(tmp_path: Path) -> None:
    _workflow(tmp_path, "dependabot-auto-merge.yml", CALLER)
    assert WorkflowsCheck(tmp_path).run().passed


def test_stale_copy_is_flagged(tmp_path: Path) -> None:
    """The finding this check exists for.

    py-canon#19 replaced the copied auto-merge workflow with a caller and
    distributed it through the template, which reaches existing repos never.
    22 of 26 repos kept the copy, 21 of those without a schedule block, and no
    check said anything: `template` only compares the recorded _commit string
    against canon's latest tag.
    """
    _workflow(tmp_path, "dependabot-auto-merge.yml", STALE_COPY)
    result = WorkflowsCheck(tmp_path).run()

    assert not result.passed
    issue = result.issues[0]
    assert issue.severity == Severity.WARNING
    assert issue.impact == Impact.IMPORTANT
    assert "copy rather than a caller" in issue.description
    assert "skip_checks" in issue.description
    assert issue.file == Path(".github/workflows/dependabot-auto-merge.yml")


def test_self_reference_passes(tmp_path: Path) -> None:
    """py-canon itself calls by path, so a PR tests the branch under review."""
    _workflow(
        tmp_path,
        "ci.yml",
        "on: [push, workflow_dispatch]\n"
        "jobs:\n  ci:\n    uses: ./.github/workflows/reusable-ci.yml\n",
    )
    assert WorkflowsCheck(tmp_path).run().passed


def test_each_canon_workflow_is_checked(tmp_path: Path) -> None:
    for name in ("ci.yml", "docs.yml", "release.yml", "dependabot-auto-merge.yml"):
        _workflow(tmp_path, name, "jobs:\n  x:\n    runs-on: ubuntu-latest\n")
    result = WorkflowsCheck(tmp_path).run()
    assert len(result.issues) == 4


def test_a_repos_own_extra_workflow_is_none_of_our_business(tmp_path: Path) -> None:
    _workflow(tmp_path, "e2e.yml", "jobs:\n  x:\n    runs-on: ubuntu-latest\n")
    assert WorkflowsCheck(tmp_path).run().passed


def test_can_fix_false(tmp_path: Path) -> None:
    """A copy may be deliberate; replacing CI is not a lint fix."""
    assert WorkflowsCheck(tmp_path).can_fix() is False


CI_CALLER = """\
name: CI
on:
  push:
    branches: [main]
  pull_request:
{extra}jobs:
  ci:
    uses: gojiplus/py-canon/.github/workflows/reusable-ci.yml@v1
"""


def test_a_ci_caller_without_dispatch_is_flagged(tmp_path: Path) -> None:
    # 32 of 67 FLEET repos: every auto-merge left main untested.
    _workflow(tmp_path, "ci.yml", CI_CALLER.format(extra=""))
    result = WorkflowsCheck(tmp_path).run()
    assert not result.passed
    (issue,) = result.issues
    assert "workflow_dispatch" in issue.description
    assert issue.impact is Impact.IMPORTANT


def test_a_ci_caller_with_dispatch_passes(tmp_path: Path) -> None:
    _workflow(tmp_path, "ci.yml", CI_CALLER.format(extra="  workflow_dispatch:\n"))
    assert WorkflowsCheck(tmp_path).run().passed


def test_dispatch_in_list_form_counts(tmp_path: Path) -> None:
    body = (
        "name: CI\non: [push, pull_request, workflow_dispatch]\njobs:\n  ci:\n"
        "    uses: gojiplus/py-canon/.github/workflows/reusable-ci.yml@v1\n"
    )
    _workflow(tmp_path, "ci.yml", body)
    assert WorkflowsCheck(tmp_path).run().passed


def test_only_ci_needs_dispatch(tmp_path: Path) -> None:
    # The sweep dispatches ci.yml alone; docs.yml need not be dispatchable.
    body = (
        "name: Docs\non:\n  push:\njobs:\n  docs:\n"
        "    uses: gojiplus/py-canon/.github/workflows/reusable-docs.yml@v1\n"
    )
    _workflow(tmp_path, "docs.yml", body)
    assert WorkflowsCheck(tmp_path).run().passed


def test_a_comment_mentioning_dispatch_does_not_count(tmp_path: Path) -> None:
    # Parsed, not grepped: the template's comment names the trigger.
    extra = "  # workflow_dispatch: would go here\n"
    _workflow(tmp_path, "ci.yml", CI_CALLER.format(extra=extra))
    assert not WorkflowsCheck(tmp_path).run().passed


def test_an_unrelated_date_value_does_not_crash_the_check(tmp_path: Path) -> None:
    # safe_load built a date from 2025-02-30 and raised ValueError.
    body = CI_CALLER.format(extra="  workflow_dispatch:\n") + (
        "env:\n  TEST_VALUE: 2025-02-30\n"
    )
    _workflow(tmp_path, "ci.yml", body)
    assert WorkflowsCheck(tmp_path).run().passed


def test_a_caller_with_no_on_section_is_flagged(tmp_path: Path) -> None:
    body = (
        "jobs:\n  ci:\n"
        "    uses: gojiplus/py-canon/.github/workflows/reusable-ci.yml@v1\n"
    )
    _workflow(tmp_path, "ci.yml", body)
    (issue,) = WorkflowsCheck(tmp_path).run().issues
    assert "workflow_dispatch" in issue.description


def test_an_aliased_uses_counts_as_a_caller(tmp_path: Path) -> None:
    body = (
        "on: [push, workflow_dispatch]\njobs:\n  a:\n"
        "    uses: &canon gojiplus/py-canon/.github/workflows/reusable-ci.yml@v1\n"
        "  b:\n    uses: *canon\n"
    )
    _workflow(tmp_path, "ci.yml", body)
    assert WorkflowsCheck(tmp_path).run().passed


def test_a_commented_out_uses_is_not_a_caller(tmp_path: Path) -> None:
    body = (
        "on: [push, workflow_dispatch]\njobs:\n  a:\n    runs-on: ubuntu-latest\n"
        "    # uses: gojiplus/py-canon/.github/workflows/reusable-ci.yml@v1\n"
        "    steps:\n      - run: pytest\n"
    )
    _workflow(tmp_path, "ci.yml", body)
    (issue,) = WorkflowsCheck(tmp_path).run().issues
    assert "copy rather than a caller" in issue.description


def test_a_repo_merely_ending_in_py_canon_is_not_canon(tmp_path: Path) -> None:
    body = (
        "on: [push, workflow_dispatch]\njobs:\n  ci:\n"
        "    uses: example/other-py-canon/.github/workflows/reusable-ci.yml@v1\n"
    )
    _workflow(tmp_path, "ci.yml", body)
    assert not WorkflowsCheck(tmp_path).run().passed


def test_adopted_package_workflows(tmp_path: Path) -> None:
    (tmp_path / ".copier-answers.yml").write_text("_src_path: gh:gojiplus/py-canon")
    check = WorkflowsCheck(tmp_path)
    assert {issue.file.name for issue in check.run().issues if issue.file} == {
        "docs.yml",
        "link-check.yml",
        "conf.py",
    }
    (tmp_path / "docs").mkdir()
    conf = tmp_path / "docs/conf.py"
    conf.write_text("from py_canon.sphinx import configure\nconfigure(globals())\n")
    docs = """on: {push: null}
jobs:
  docs:
    uses: gojiplus/py-canon/.github/workflows/reusable-docs.yml@v1
    with:
      deploy: ${{ github.event_name == 'push' }}
"""
    links = """on:
  push:
  schedule: [{cron: "0 6 * * 1"}]
jobs:
  links:
    uses: gojiplus/.github/.github/workflows/reusable-link-check.yml@v1
"""
    _workflow(tmp_path, "link-check.yml", links)
    _workflow(tmp_path, "docs.yml", docs)
    assert check.run().passed
    for broken in (
        docs.split("    with:")[0],
        docs.split("deploy:")[0] + "deploy: ${{false}}",
        docs.replace("push: null", "pull_request: null"),
        docs.split("deploy:")[0] + "deploy: false",
        docs.replace("    uses:", "    if: false\n    uses:"),
    ):
        _workflow(tmp_path, "docs.yml", broken)
        assert not check.run().passed
    (tmp_path / "pyproject.toml").write_text("[tool.preen]\nrequire_pages = false")
    _workflow(tmp_path, "docs.yml", docs.split("deploy:")[0] + "deploy: false")
    assert check.run().passed
    _workflow(tmp_path, "docs.yml", docs)
    _workflow(tmp_path, "link-check.yml", links.replace("schedule:", "# schedule:"))
    result = check.run()
    assert result.passed
    assert [i.impact for i in result.issues] == [Impact.INFORMATIONAL]
    _workflow(tmp_path, "link-check.yml", links)
    conf.write_text('html_theme = "furo"')
    assert not check.run().passed
    conf.write_text('# html_theme = "furo"')
    assert not check.run().passed


def test_alternate_docs_shim_and_theme_spellings(tmp_path: Path) -> None:
    (tmp_path / ".copier-answers.yml").write_text("_src_path: gh:gojiplus/py-canon")
    _workflow(
        tmp_path,
        "docs.yaml",
        """on: push
jobs:
  docs:
    uses: gojiplus/py-canon/.github/workflows/reusable-docs.yml@v1
    with:
      docs-dir: docsrc
      deploy: true
""",
    )
    conf = tmp_path / "docsrc/conf.py"
    conf.parent.mkdir()
    for source in (
        "import py_canon.sphinx; py_canon.sphinx.configure(globals())",
        "from py_canon import sphinx; sphinx.configure(globals())",
        "import py_canon.sphinx as shared; shared.configure(globals())",
        "from py_canon.sphinx import configure as conf; ns = globals(); conf(ns)",
        'from py_canon.sphinx import configure; configure(globals(), html_title="A")',
    ):
        conf.write_text(source)
        issues = WorkflowsCheck(tmp_path).run().issues
        assert [i.file.name for i in issues if i.file] == ["link-check.yml"]
    for source in (
        'html_theme: str = "furo"',
        "from py_canon.sphinx import configure",
        "from py_canon.sphinx import configure; configure({})",
        "from py_canon.sphinx import configure; ns = {}; configure(ns)",
        'from py_canon.sphinx import configure as c; c(globals(), html_theme="basic")',
        'from py_canon.sphinx import configure as c; c(globals()); html_theme="basic"',
    ):
        conf.write_text(source)
        result = WorkflowsCheck(tmp_path).run()
        assert not result.passed, source
        assert any(i.file == Path("docsrc/conf.py") for i in result.issues)
