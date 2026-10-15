# Refactor plan: embedded Python, duplication and CI (issue #41)

Issue #41 is delivered in two phases. Phase 1 is done. Phase 2 starts once
the open fixes for #34 to #40 have merged, because most of them touch
`entrypoint.sh`, `src/sentinel.sh` and `src/automerge.sh`. Moving those files
earlier would conflict with every one of those fixes.

## Phase 1 (done)

- **Smoke fixtures are committed.** The fixture lives in
  `.tests/smoke/min-advisory/`. `make smoke` copies it into the gitignored
  `smoke-nogit/` scratch directory before running. The smoke job now blocks
  merges, and both runs must produce valid Sentinel JSON.
- **The Docker build tests the image's own `src/`.** `docker-build.yml` now
  mounts only the request fixture, read-only, at `/fixtures`. It no longer
  mounts the checkout over `/workspace`.
- **Lint runs in CI** (`.github/workflows/lint.yml`):
  - Ruff checks the Python modules and tests against the baseline in `ruff.toml`.
  - Ruff also checks the heredoc Python for syntax errors and undefined names.
    `scripts/extract_embedded_python.py` extracts it first, keeping the
    original line numbers.
  - Mypy checks `src/*.py` with the lenient settings in `mypy.ini`.
  - ShellCheck checks every shell script.
- **Duplication removed:**
  - The unused `sort_parent_candidates` helper is removed from
    `entrypoint.sh`. On 2.x the other reverse-dependency helpers
    (`build_revdep_graph`, `find_nearest_root_parent(s)` and
    `map_to_parent_targets`) are still the live implementation, because 2.x
    has no `src/remediation.py`. They move into the package in phase 2.
  - The five `minimal_yaml_load` copies are replaced by `src/yaml_util.py`,
    which wraps PyYAML. A malformed policy file now gives `{}` (or the
    caller's existing error path) instead of a best-effort hand-parsed
    mapping.
- **Bug fixed:** `src/sentinel.sh` crashed with a `NameError` when an existing
  durable PR title had no `sec:` prefix. The warning was appended to
  `warnings` before that list existed.

### Known issue found in phase 1 (not fixed)

`entrypoint.sh` builds the sentinel request at module level from
`parent_mappings` and `warnings_list`. Both are local variables of
`perform_run()`, so the `'x' in locals()` guards always fall back to `[]`.
As a result, remediation warnings and parent-mapping rationale never reach
the request. The lines are marked `# noqa: F821`. The fix is to return these
values on `Outcome`, which belongs with the `perform_run()` split in phase 2.

## Phase 2 (after #34 to #40 merge)

### 1. One package, one CLI

Create `src/composer_sentinel/` with a single entrypoint,
`python -m composer_sentinel <command>`. The commands are `sentinel`,
`automerge`, `sync`, `request sentinel|automerge|sync` and `render-pr`.

- `entrypoint.sh` becomes a thin dispatcher that sets up `safe.directory`
  and runs `exec python3 -m composer_sentinel "$@"`.
- `src/sentinel.sh`, `src/automerge.sh` and `src/sync.sh` either become
  one-line wrappers or are removed once `actions/*/action.yml` call the CLI.
- Move one heredoc at a time, starting with the smallest: `sync.sh`, then the
  request builders, then `automerge.sh`, then `sentinel.sh`, then
  `perform_run()`. Each move is a pure move plus imports, with the existing
  integration and contract tests as the safety net.
- Split `perform_run()` (about 1,200 lines of nested closures) into
  module-level functions. They take an explicit context object (workspace,
  policy, runtime, GitHub client) instead of reading closure variables.

### 2. One policy loader

Add `composer_sentinel/policy.py` with:

- `resolve_policy_path(workspace, input_path)`, which applies the settings
  file over the legacy file rule and returns a legacy flag.
- `load_policy(path) -> Policy`, built on `yaml_util`, with optional schema
  validation through `validate_policy.py`.
- Typed accessors that replace the `extract_*` helpers currently copied
  four or more times: `pr_base`, `production_branch`, `branch_prefix`,
  `workflow_sync`, `runtime_php_version`, `merge_method` and `max_bump`.

### 3. One GitHub client

- Keep `render_pr.GitHubClient`, which has retries, honours `GITHUB_API_URL`
  and has a host allowlist. Move it to `composer_sentinel/github.py`.
- Delete `GitHubAPI` from `automerge.sh`, which has no retries and hardcodes
  `api.github.com`. Port the merge, check-run and issue calls it uses.
- `null_severity_issue.sh` uses the same client.

### 4. One runtime selector

Add `composer_sentinel/runtime.py` to replace both copies of
`install_php_runtime` and `select_php_binary` (in `entrypoint.sh` and
`sentinel.sh`). It covers the version requirement parsing, the
`update-alternatives` lookup and the `SENTINEL_SKIP_RUNTIME_INSTALL`
handling.

### 5. Test-only behaviour out of production paths

- Remove `AUTOMERGE_TEST_MODE`, which returns a fake "merged" result with a
  hash-derived SHA. Remove `--simulate pending|blocked` from `automerge.sh`.
- Remove the hash-derived PR and issue numbers in `sentinel.sh` and
  `entrypoint.sh`. When no real PR exists, return `null`.
- Commands receive a `GitHubClient` protocol through the context object.
  Tests pass a `FakeGitHubClient` loaded from JSON fixtures under
  `.tests/fixtures/github/`, covering PR states, check runs, merge responses
  and errors.
- Update the bats contract tests and the integration tests that set
  `AUTOMERGE_TEST_MODE` or `--simulate` to use the fixture-backed client
  through a test-only entrypoint, for example
  `python -m composer_sentinel --github-fixture <path>`. That flag is
  rejected unless the `COMPOSER_SENTINEL_TESTING=1` environment variable is
  set.

### 6. Tighten CI

- Drop `scripts/extract_embedded_python.py` and the embedded-Python lint step.
- Enable the deferred Ruff rules (`UP006`, `UP035`, `UP045`, `E501`) and
  `ruff format --check`.
- Run mypy on the package with `check_untyped_defs = True`, then move module
  by module to `disallow_untyped_defs`.
- Add pytest coverage reporting with a floor that ratchets upwards.

### Definition of done for #41

- No Python heredocs remain in the shell scripts.
- There is exactly one policy loader, one GitHub client and one runtime
  selector.
- No test-mode branches remain in production code.
- Ruff, mypy and ShellCheck all block in CI.
