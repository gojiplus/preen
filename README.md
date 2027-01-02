<!-- py-canon:title:start -->
# preen: keep Python packages up to standard
<!-- py-canon:title:end -->

[![PyPI version](https://img.shields.io/pypi/v/preen.svg)](https://pypi.org/project/preen/)
[![Downloads](https://static.pepy.tech/badge/preen)](https://pepy.tech/project/preen)
[![CI](https://github.com/gojiplus/preen/actions/workflows/ci.yml/badge.svg)](https://github.com/gojiplus/preen/actions/workflows/ci.yml)
[![Documentation](https://github.com/gojiplus/preen/actions/workflows/docs.yml/badge.svg)](https://gojiplus.github.io/preen/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Preen is the conformance-and-adoption CLI for the
[py-canon](https://github.com/gojiplus/py-canon) fleet standard. py-canon
defines the standard — a copier template, reusable GitHub workflows, and
shared Sphinx configuration. Preen is how repos enter the fleet and stay in
it: it scaffolds new packages, retrofits existing ones, pulls template
updates, checks conformance, and cuts tag-driven releases.

preen requires Python >=3.14, matching the floor the fleet standard sets for
every repo it checks.

## Install

```bash
uv tool install preen   # or: pipx install preen
```

## Use with Claude Code

```
/plugin marketplace add gojiplus/preen
/plugin install preen@gojiplus
```

The bundled skill teaches Claude Code to reach for the preen CLI —
scaffolding, adoption, checks, and releases — instead of reimplementing
its logic.

## Authority and assessment scope

[py-canon STANDARD.md](https://github.com/gojiplus/py-canon/blob/main/STANDARD.md)
defines fleet requirements. Preen implements checks and adoption for that
standard; its version identifies the implementation, not a new standard
revision. The bundled skill guides use of the CLI and does not duplicate its
checks or establish conformance by itself. Appellation separately governs
name-analysis results and empirical evidence.

A check run reports the checks executed and explicit exclusions. `--only`
is a partial assessment. Excluding every check exits with an error, and a
successful subset reports only that the executed checks passed. Individual
checks may also report unavailable subchecks; retain those notices in evidence.
Record the consumer commit, preen version, resolved canon/template revision,
configuration, and command alongside the output. A waiver or skip does not
prove the underlying requirement is satisfied.

Check implementations live in `src/preen/checks`; behavioral tests live in
`tests/test_*_check.py` and `tests/test_cli.py`. Adoption/update fixtures test
managed files and preservation of project-owned content. Changes to a fleet
rule must coordinate the py-canon requirement and template with the preen
implementation and regression tests. Synchronization tests detect copied
policy drift; if their remote source cannot be checked, report that test as
unverified rather than treating its skip as proof of synchronization.

## Commands

| Command | What it does |
|---|---|
| `preen new NAME` | Scaffold a new package from the py-canon copier template |
| `preen adopt [PATH]` | Retrofit an existing repo: mine answers from the repo, copy in the managed files, rewrite `[tool.*]` in pyproject.toml |
| `preen update [PATH]` | Pull the latest template changes into an adopted repo (`copier update`) |
| `preen check [PATH]` | Run conformance checks (detection only); `--strict` for CI |
| `preen fix [CHECK]` | Apply fixes for issues the checks found |
| `preen release [X.Y.Z]` | Guided release: run checks, confirm, `git tag vX.Y.Z`, push — the tag triggers the release workflow |

### Adopting an existing repo

```bash
cd my-package
preen adopt
# review the ADOPTION REPORT, then:
uv lock && uv sync --all-groups
preen check
```

`preen adopt` mines the copier answers from the repo itself (name,
description, and authors from `pyproject.toml`; org from the git remote),
renders the template into a temp directory, and copies in **only the managed
files**: the CI/docs/release workflow shims, `.pre-commit-config.yaml` and
dependabot config (if absent), `docs/conf.py` (old one backed up),
`.copier-answers.yml`, `py.typed`, plus `LICENSE` and `CITATION.cff` if
missing. It rewrites the `[tool.ruff]` (preserving any repo-specific lint
ignores already present, and setting `target-version` from the repo's own
`requires-python` floor), `[tool.pyright]`, and
`[tool.pydoclint]` sections to the standard with tomlkit (comments elsewhere
survive) and deletes legacy `[tool.black]`, `[tool.isort]`, `[tool.flake8]`,
and `[tool.mypy]` sections.

If the requirement is missing or invalid, Preen uses `py314`. A valid
requirement with no lower bound (such as `<4`) leaves the Ruff target alone.

Pass `--release-migration` to also convert the build backend to the fleet's
current `uv_build` series. The minimum is the latest tested release and the upper
bound prevents an unreviewed backend-series upgrade. The metadata check accepts
newer minimums within that series, including Dependabot patch updates. An existing `project.version`
is preserved; a legacy dynamic-version project takes its current version from its
latest `v*` tag.

### Checks

`preen check` runs: `template` (copier adoption + drift against the latest
py-canon tag), `workflows` (the four canon workflows are callers of the
reusable workflows, with checks for Pages, shared Sphinx settings, Furo and scheduled links), `ruff`, `tests`, `citation`,
`changelog` (Keep a Changelog structure), `deps` (deptry), `deptree`
(circular imports), `depgroups` (PEP 735 dependency-groups usage),
`dropped-args` (a parameter a caller accepts but never forwards),
`removed-tests` (tests deleted since the merge base without a `Removed-test:`
trailer), `skip-on-error` (a broad `except` in a test that turns failures into
skips),
`duplicate-code` (12+ lines of package code copied within or across modules), `audit`
(pip-audit over the locked dependencies, extras included), `ci-matrix` (canon shim, or a
matrix covering the requires-python floor), `structure`, `runtime-assets`
(schema-bearing data formats, pinned Hugging Face revisions), `files`
(README and `.gitignore` exist), `precommit` (`.pre-commit-config.yaml`
includes offline Lychee for py-canon packages), `pytest-config` (pytest settings the standard requires), `examples` (documented examples still name symbols the package defines), `python-floor` (requires-python meets the floor the standard declares; runs for every repo), `version` (hardcoded version strings), `license` (PEP
639 license metadata), `links`, `metadata` (build backend, requires-python
upper bound, PEP 561 `py.typed`), `discoverability` (the summary, keywords,
Topic classifier and links PyPI search reads), `pydoclint`, `pyright`, and `codespell`
(typos and British spellings; the standard is US English).

Issues carry an impact level: **critical** blocks release, **important** can
be overridden with informed consent, **info** is advisory. `preen release`
walks that ladder interactively before tagging. Most checks are
detection-only; `preen fix license` migrates the deprecated
`{ text = ... }` license table form to an SPDX string where the mapping is
unambiguous, drops redundant `License ::` classifiers, and adds a missing
`license-files` entry.

### Releasing

The fleet standard keeps one explicit version in `pyproject.toml`, set with
`uv version X.Y.Z`; the matching `vX.Y.Z` tag identifies the release. `preen release`
runs the checks, then refuses to proceed unless the version is committed in
`pyproject.toml`, is PEP 440-valid, the tag doesn't already exist, and
CHANGELOG.md has an entry for it (offering to rename `[Unreleased]` to the new
version and commit that rename if the Unreleased section has content).
It then asks for confirmation, tags `vX.Y.Z`, and pushes the tag; the repo's
release workflow does the rest (build, PEP 740 attestations, PyPI trusted
publishing, GitHub Release). Use `--dry-run` to see the plan without
acting.

## Configuration

Preen reads an optional `[tool.preen]` section in `pyproject.toml`:

```toml
[tool.preen]
src_layout = true        # expect src/ layout (default: true)
tests_at_root = true     # expect tests/ at the repo root (default: true)
examples_at_root = true  # expect examples/ at the repo root (default: true)
skip_checks = ["links"]  # checks to skip by default
require_pages = true     # set false for intentionally unpublished docs
run_doctests = false     # execute `>>>` examples too (default: false)

# Advisory ids `audit` should report but not fail on, for a fix this project
# cannot take yet. Advisories with no fixed release never fail.
audit_ignore = ["GHSA-8mgp-746c-j5xp"]
```

URLs the `links` check should not fetch go in `lychee.toml` at the repo root,
the file lychee itself reads:

```toml
# An API base that 404s without a path.
exclude = ['^https://api\.example\.org/$']
```

## Notes

- `pydoclint` covers docstring-signature consistency for now; ruff ships
  equivalent `DOC` rules (`[tool.ruff.lint] external = ["DOC"]` reserves
  the codes), but they're still preview-only, so `pydoclint` stays until
  ruff stabilizes them.
- `codespell` stays: ruff has no spelling-check rules.
- `duplicate-code` runs jscpd: ruff has no duplicate detector. It finds
  copies within a module and copies with consistently renamed variables.
  Mark a deliberate copy with `# jscpd:ignore-start` and
  `# jscpd:ignore-end`.

## License

MIT
