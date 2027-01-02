# Available Checks

Every issue a check reports carries an impact level:

- **critical** — blocks release (`preen release` refuses to proceed)
- **important** — should be fixed, but can be overridden with informed consent
- **info** — advisory

## Fleet conformance

### `template`

Copier adoption and drift. Critical if the repo has no
`.copier-answers.yml`. Important if `_commit` is not a release tag at all — a
mangled value like `v1.0.1.0.1`, a `git describe` string like
`v1.2.0-3-gabc1234`, or a bare SHA — since `copier update` cannot resolve any
of them. Important if it records a moving major tag like `v1`,
which makes `copier update` compare the tag against itself and no-op — re-run
`preen adopt` to pin the concrete release tag. Drift between the recorded
concrete tag and the latest py-canon `v*` tag (queried via `git ls-remote`,
skipped gracefully offline) is **informational**: the repo did nothing wrong
when the template moves, and gating on it would turn the whole fleet red on
every py-canon release.

### `workflows`

The four canon workflow files (`ci.yml`, `docs.yml`, `release.yml`,
`dependabot-auto-merge.yml`) must be thin callers of py-canon's reusable
workflows, not materialized copies. Important for each file that exists but
does not call the matching `gojiplus/py-canon/.github/workflows/reusable-*`
workflow — a copy stops receiving fleet fixes the moment it is written.

A `ci.yml` caller must also declare a `workflow_dispatch` trigger (important).
The Dependabot auto-merge sweep merges with `GITHUB_TOKEN`, which triggers no
workflow, and then dispatches `ci.yml` so the new main commit is tested.
Without the trigger the dispatch fails and main sits on an untested commit.
A caller with no `on:` section at all is reported the same way. Whether a file
is a caller is read from its jobs' `uses:` values, so a commented-out
reference does not count and a YAML alias does.

For py-canon packages, Preen looks for a scheduled link check that also
runs on push, a docs job on push with deployment enabled, and a Sphinx
configuration that calls `py_canon.sphinx.configure(globals())` and keeps
Furo. Import aliases and a variable bound to `globals()` are supported.
Setting `html_theme = "furo"` alone misses shared settings such as page
metadata. Add package-specific settings after the call. These checks read files. They cannot evaluate
arbitrary GitHub expressions or verify that Pages is live. Open the
published site after enabling Pages and check its links. A missing or
incomplete link check is info and does not fail.

For intentionally unpublished docs, set `require_pages = false` under
`[tool.preen]` and keep `deploy: false` in the workflow. This exempts
only the deployment check. Preen never enables Pages automatically.

### `ci-matrix`

The Python versions CI actually runs must cover the `requires-python` floor.
For a canon shim (one calling
`gojiplus/py-canon/.github/workflows/reusable-ci.yml`) that means the
`python-versions` input if the shim passes one, and otherwise the reusable
workflow's own default, fetched from the ref on the `uses:` line. Important
when a version below the floor is in the matrix — that leg cannot resolve and
`uv sync` exits 2. A floor that is merely never run is advisory on a shim,
since the matrix came from py-canon rather than from the repo; on a
hand-written matrix it stays important. When the reusable workflow cannot be
fetched, the comparison is skipped with an info note rather than reported as
verified.

### `citation`

`CITATION.cff` exists, parses as YAML, and has the core CFF keys. Its `version`
must match `project.version`: important when the two disagree, info when the
key is absent. `preen fix citation` rewrites the version line in place, leaving
the rest of a hand-written file alone.

### `files`

`README` (any of the common spellings) and `.gitignore` exist
(sp-repo-review PY002/PY008). `preen fix files` writes a standard Python
`.gitignore` when it is missing.

### `precommit`

`.pre-commit-config.yaml` exists and parses as YAML. For py-canon
packages, the Lychee hook must include `--offline` and `--include-fragments`
to check local paths and anchors. A missing or
incomplete hook is info and does not fail. Codespell runs separately in CI.

### `structure`

Project layout: `tests/` and `examples/` at the repo root, `src/` layout,
no committed `__pycache__` or `.pyc` files. Preen flags tracked
`.python-version`, archives, and versioned drafts like `protocol_v0.2.md`
or `design-v2.pdf` in the repository root. Local untracked copies and
fixtures in subdirectories are fine. Review the paths before using
`git rm --cached` to keep the originals on disk.

### `runtime-assets`

Packaged runtime data must carry a schema. Tabular data uses Parquet;
structured records may use Protobuf. CSV, TSV, compressed variants, and opaque
archives inside import packages are critical failures. Serialized model files
are also critical: publish them on Hugging Face and resolve them at runtime.
Modules that access Hugging Face must declare a revision pinned to the full
40-character commit SHA.

A file that `[tool.uv.build-backend]` keeps out of the wheel — via
`source-exclude` or `wheel-exclude` — is reported at info instead: nothing
installs it, so it is source-tree hygiene rather than a packaging defect.
Unlike the scanning checks, this one ignores `[tool.ruff]` excludes: whether a
file ships in the wheel is not a question a lint setting gets to answer.

### `version`

`project.version` is authoritative and the matching Git tag identifies a release.
Literal `__version__ = "..."` assignments and other copies are flagged; runtime code
should read installed package metadata.

### `changelog`

`CHANGELOG.md` follows Keep a Changelog structure. Important if the file is
missing, or has neither a `## [Unreleased]` heading nor a version heading.
Info if version headings exist but there's no `[Unreleased]` section.
`preen release` refuses to tag without a changelog entry for the release.

### `license`

`[project.license]` follows PEP 639. Important: no `license` at all; the
deprecated `{ text = ... }` / `{ file = ... }` table form; a string value
that isn't a structurally valid SPDX expression; redundant `License ::`
trove classifiers alongside `license`. Info: an SPDX identifier outside
preen's allowlist (advisory — verify at spdx.org), or a missing
`license-files` when a `LICENSE`/`LICENSE`/`COPYING` file exists at the repo
root. `preen fix license` migrates unambiguous table-form values to an SPDX
string, drops the redundant classifiers, and adds `license-files`.

### `pytest-config`

pytest is configured to fail on what it should fail on: `minversion`,
`testpaths`, `log_level`, `xfail_strict`, `filterwarnings`, and `-ra`,
`--strict-config`, `--strict-markers` in `addopts` (sp-repo-review
PP301–PP309). Without `filterwarnings`, a DeprecationWarning from a dependency
is invisible until the release that removes the API; without
`--strict-markers`, a typo in a marker name silently selects nothing.

Important for each missing setting. These were informational until py-canon
1.3.0 put the whole set in the template — gating before that would have failed
every repo in the fleet for following a standard that did not ask for this yet.
`copier update` delivers them now, and `preen fix pytest-config` writes them
into a repo directly. Never critical: a missing setting is not a broken build.

`PP301` — no pytest table at all — stays informational, since a repo without
one may have no tests to configure.

### `python-floor`

`requires-python` admits nothing older than the floor the fleet standard
declares, currently 3.14. The whole specifier decides: `>3.11` still admits
3.11.1 and `~=3.12` admits 3.12, so both are flagged, while `>=3.11,>=3.14`
has an effective floor of 3.14 and passes.

A floor below the standard is an error, so `preen check --strict` fails on it.
It runs for every repo. It was opt-in during the migration, and the repos that
never opted in kept old floors unnoticed: recite/anekanta still declared
`>=3.10`, so the reusable CI linted it on 3.10. The `enforce_python_floor`
setting is gone; listing `python-floor` in `skip_checks` (or passing
`--skip python-floor`) is the only way to turn it off.

### `metadata`

Three independent pyproject.toml checks. `build-system`: important if an
existing table does not use the `uv_build` backend with one requirement: a
`>=` minimum of 0.12.5 or newer and an exclusive `<` upper bound, which may be
any version. Package-name normalization and equivalent version spellings are
accepted. Extras, markers, and direct URLs are not. `preen adopt
--release-migration` applies the template default. `requires-python`:
important if it has an upper bound (`<`, `<=`, `==`, `===`, `~=`), which caps
installs on future Pythons for no benefit (sp-repo-review PP004); info if it's
absent entirely. `py.typed`: important if `[tool.pyright]` or `[tool.mypy]` is
configured but the package directory has no PEP 561 `py.typed` marker.

The file is also validated against PyPA's own schemas with
`validate-pyproject` before any of that: critical if it fails, since every
other check reads this file by key lookup and cannot otherwise tell an absent
key from a misspelled one. Reported alongside the semantic findings rather than
instead of them.

### `discoverability`

The metadata PyPI search reads. PyPI ranks a search on the package name, then
on the summary, keywords and README, and offers classifiers as filters
(`SEARCH_BOOSTS` and `SEARCH_FILTER_ORDER` in pypi/warehouse
`warehouse/search/queries.py`). Important if `[project]` has no
`description`, fewer than 3 `keywords`, no `Topic ::` classifier, no Issues
link in `[project.urls]`, or no Documentation link when the repo has a
`docs/` directory. Links count under any
well-known label or alias from the packaging spec (`docs`, `Bug Tracker`,
`bugs`, ...). A repo with no `[project]` table is not checked.

## Code quality

### `ruff`

Lint and format with ruff — the standard's only linter/formatter.

### `pyright`

Type checking in `standard` mode.

### `pydoclint`

Docstring–signature consistency (google style). Important for a docstring that
contradicts its code, informational for the `--arg-type-hints-*` option codes
(DOC106–DOC111), which report a configuration preference rather than a
docstring that misleads a reader. Never critical: a docstring is not a broken
build, and canon's CI runs bare pydoclint as its own gate, so a second veto
here would add no information.

A repo with no `[tool.pydoclint]` of its own is judged against canon's option
set, not pydoclint's stricter defaults. Otherwise the check reports "you have
not adopted" once per docstring — one fleet repo drew 218 findings that way,
of which all but 20 were the type-hints-in-docstring family canon turns off.
The `template` check reports non-adoption once, which is the right number.

### `codespell`

Common misspellings in code and docs. `preen adopt` enables American spelling
with codespell's `en-GB_to_en-US` dictionary, alongside `clear` and `rare`.
Existing dictionaries, ignored words, patterns, and skipped files are preserved.

Every misspelling is critical, whatever file it is in: it fails
`preen check --strict` and blocks `preen release`. So does a codespell run that
fails without reporting a misspelling, since the files were then not checked.

## Tests and dependencies

### `tests`

Runs the pytest suite.

### `removed-tests`

Tests a change deletes without saying what replaces them. The check lists
every `test*` function and method (in `Test*` classes and `unittest.TestCase`
subclasses, including under a module-level `if` or `try`), and every case of
a `parametrize` whose values are a literal list, on the function or its
class, at the base and in the working tree. Anything in the first list and
missing from the second is reported. Important, because coverage does not
move when this happens: the code those tests exercised is still run by other
tests, but nothing checks what they pinned.

A vanished test counts as renamed when its body reappears, exactly or with
small edits (0.8 character-level similarity), in a test that did not exist at
the base. That threshold cannot tell a variable rename from an edit that
inverts an assertion, so a rename that also changes what the test checks can
pass unreported. A parametrize case counts as kept when the surviving test
still has it or it appears in a test in the same file that gained it. Case
keys ignore spacing in argnames and the `id` of a `pytest.param`; a value
repeated in one list is counted each time.

To remove a test on purpose, name it in a git trailer on a commit in the
branch. The value is the exact id, or a pattern where `*` and `?` are the
only wildcards, and only outside the `[...]` case suffix (parametrize ids
contain brackets and may contain `*`, so a copied trailer for one case
acknowledges only that case).
Git parses the trailers, so a line in the message body that only looks like
one does not count. In a GitHub squash merge, each original commit's trailers
count:

```
Removed-test: tests/test_lit.py::test_redirects_are_rechecked
Removed-tests: tests/test_old_api.py::*
```

The base is `$PREEN_BASE_REF`; when the checkout is GitHub's pull-request merge
commit (`GITHUB_REF` is `refs/pull/N/merge` and HEAD is `GITHUB_SHA`), that
commit's first parent, which is the target it was built against; otherwise the merge base with `origin/$GITHUB_BASE_REF`, the branch's
upstream, or `origin/HEAD`. With none resolvable, as in a shallow clone, the
check passes with a note. py-canon's lint job checks out full history from the
release that pins this version of preen.

Not seen: cases built at run time (non-literal `argvalues`,
`pytest_generate_tests`) and tests in symlinked files. Misread: tests outside a
sparse checkout read as removed; a class whose name ends in `TestCase` counts
as a unittest class without its bases being resolved; a repeated value split
between two tests can read as a removed case. Tests under `if TYPE_CHECKING:`
are not tests.

### `skip-on-error`

A broad `except` in a test or `conftest.py` that skips unconditionally:

```python
try:
    assert fit(x).monotone
except Exception:
    pytest.skip("solver not available")
```

`AssertionError` is an `Exception`, so the failed assertion is reported as a
skip and CI stays green. Important. Bare `except`, and the builtin
`Exception`, `BaseException` and `AssertionError` (alone, in a tuple, or as
`builtins.X`) count as broad. The handler must skip as one of its own
statements, alone or returned: `pytest.skip`,
`pytest.xfail` (also through `import pytest as ...` or `from pytest import
skip as ...`) or `self.skipTest`. `pytest.mark.skip(...)` builds a mark and is
not a skip. A handler whose earlier statement is `if not isinstance(err, T):
raise`, with `T` narrower than `Exception`, lets only `T` reach the skip and is
not reported; any other `raise` before the skip does not exempt it. An earlier handler on the same `try` that catches
`AssertionError` changes the diagnosis from a hidden assertion to a hidden
error. Catch the exception that means "unavailable" (`ImportError`, a network
error), or use `pytest.importorskip`. Mark a deliberate one with a `# preen:
allow-skip-on-error` comment on the `except` line; the marker counts only in a
comment.

### `deps`

Dependency hygiene via deptry (unused/missing/transitive dependencies).

### `deptree`

Circular imports within the package.

### `depgroups`

PEP 735 `[dependency-groups]` usage. Important: no `[dependency-groups]`
section; one with no `dev` group; a dev-type extra (`test`, `docs`, `lint`,
etc.) left in `[project.optional-dependencies]` instead of
`[dependency-groups]`. Info: a name defined in both sections. No auto-fix —
move entries manually or with `uv add --group`.

### `dropped-args`

A parameter the caller accepts and then fails to forward. Function `f` takes
`p` and calls `g`, which also takes `p` and gives it a default; the call omits
`p`, so `g` uses its default and `f`'s `p` reaches nothing. Important, because
the failure is silent: the code runs, the tests pass, and a documented knob
does nothing.

ruff's `ARG001` does not cover this. `ARG001` fires when a parameter is never
read in the body, but here `f` may read `p` elsewhere and the call to `g` has
a valid signature. Only comparing the two signatures shows it.

The check resolves callees by name within the package and skips a name defined
more than once, since a bare call cannot then be attributed with confidence. A
`**kwargs` forward counts as passing everything. No auto-fix: forwarding the
parameter is usually right, but sometimes the callee is meant to use its own
default, and only the author knows which. Mark a deliberate one with `# preen:
allow-dropped-arg` on the call or in the comment block directly above it; the
marker may open a rationale that runs to several lines.

### `audit`

Known vulnerabilities in locked dependencies, via `pip-audit` over a `uv
export --all-groups --all-extras` of the project. Extras are scanned because
they ship to users: `pip install pkg[web]` installs whatever `[web]` pulls in.
When `[tool.uv] conflicts` declares conflicting extras, uv cannot export them
together, so each extra is exported and scanned on its own and the findings
merged; an extra that fails to export fails the check rather than going
unscanned. Important: a locked package has a
known vulnerability with a fixed release (reports the CVE/GHSA ids and the
fix version). Info: a vulnerability with no fixed release yet, which starts
failing once one exists. Info: a dependency pinned via a direct git/file/URL
reference, which `pip-audit --disable-pip` can't hash-verify and so is
skipped rather than scanned. Skips entirely (info, non-blocking) if there's
no `uv.lock`, `uv export` fails, or `pip-audit` isn't installed. No
auto-fix — bumping a vulnerable dependency needs manual review.

When a fixed release exists but the repo cannot take it yet, it lists the
advisory ids in `[tool.preen] audit_ignore`. Those are reported as info rather than failing
the check, naming the package, version and id, so the exception stays visible
and the entry is removed once the repo can upgrade. Skipping the whole check
to silence one advisory would stop every other dependency being scanned.

## Documentation

### `links`

Dead links in README and docs, extracted and resolved by lychee. Placeholder
hosts are skipped, as are the RFC 2606 / RFC 6761 reserved names — `.invalid`,
`.test`, `.example`, `.localhost`, `example.com` and friends — which exist
precisely so that they never resolve, so a fixture using one is doing the right
thing.

A repo lists URLs it knows are alive but fail a bare GET, such as an API base
that needs a path, under `exclude` in `lychee.toml` at its root. That is the
file lychee reads by itself, so the same list serves preen, the pre-commit
hook and the CI link check. Patterns are regexes; write them as TOML literal
strings. preen runs lychee from the repo root, which is the only place lychee
looks for that file, and does not scan `lychee.toml` for links. A leftover
`[tool.preen] link_ignore` fails the check with a pointer to `lychee.toml`.

HTTP 502, 503 and 504 are reported at info as "temporarily unavailable" and
do not fail `--strict`: they say the server, or a gateway in front of it,
could not answer at the moment of the check, not that the link is dead.
github.com returned 503 for repos' own `/blob/` pages on a burst of fleet
Dependabot PRs while the same links passed on every base branch. HTTP 400,
401, 403, 405 and 429 are not reported at all (an API base or an anti-bot
wall, not a dead page). Other 4xx and 5xx responses, HTTP 500 included, stay
warnings; like every finding, they fail `--strict` according to the file they
are in (a README or docs page is critical).

A scan that could not run — no lychee binary, or a timeout — reports that
fact at info rather than passing silently: no link having been checked is not
the same as every link being healthy. When lychee runs but prints no report,
most often because `lychee.toml` cannot be loaded, the check fails and shows
lychee's message, since that file is the repo's own.

### `examples`

The documentation still names symbols the package has. Every fenced Python
block in README.md and under docs/ is parsed with `ast`, the attributes and
imports reached for on the package are collected, and each is looked up in
what the package exposes: the names its `__init__` defines, relative star
imports followed, plus every child module and subpackage. Nothing is imported
or executed, so this works against a repo whose dependencies are not
installed. Informational in 0.6.0: an example naming something that no
longer exists fails for the first person who copies it, and nothing else in
the suite reads documentation, but a static reading of examples has corners,
and a false positive here fails someone else's CI. It gates once a release
has gone through a fleet sweep without one.

Permissive where it cannot be sure. A fragment that does not parse is skipped,
a name the enclosing scope binds itself (a fixture parameter or loop
variable that happens to share the package's name) is not the package there,
dunders are language protocol
rather than API, and a star import that cannot be resolved statically or a
module-level `__getattr__` makes the exports unknown rather than empty.

Opt in to also executing `>>>` examples under the repo's own `.venv`:

```toml
[tool.preen]
run_doctests = true
```

Off by default because, measured across the fleet, the only doctest failures
were illustrative blocks that depend on state from an earlier block or on a
live API. A document that takes longer than two minutes is reported as a
failure rather than aborting the run.

## Running subsets

```bash
preen check --only template --only ci-matrix
preen check --skip links
```
