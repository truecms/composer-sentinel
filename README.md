# Composer Sentinel

Composer Sentinel is a Docker-based GitHub Action that performs security-only Composer remediations, maintains a durable security pull request, and keeps pipelines green by surfacing actionable warnings instead of failing workflows. The repository also ships an optional auto-merge entrypoint so security updates stay on track without human babysitting.

## Terminology
- **Source Repository**: This project (`truecms/composer-sentinel`). It contains the Sentinel action code, Docker image, documentation, and governance artifacts.
- **Target Repository**: Any repository that consumes the Sentinel action. Target repositories host Composer applications, `.github/composer-sentinel-settings.yml`, and the Sentinel/automerge workflows.
- Both docs and contracts use "consumer" and "target" interchangeably; they always refer to the Target Repository defined above.

## Why Sentinel?
- **Security-only focus** – updates Composer dependencies only when advisories or abandoned packages are flagged.
- **Durable security PR** – maintains one stable branch (`deps/composer-sentinel`, using the configured prefix) and one PR; later runs rebase it onto the base branch and update it in place, adding new fixes as new commits.
- **Schema-first policy** – every entrypoint (`sentinel`, `automerge`, `sync`) validates `.github/composer-sentinel-settings.yml` against `schemas/policy.schema.json` before doing any work (Sentinel still reads the legacy `.github/composer-sentinel.yml` when the new file is absent).
- **Always green workflows** – exits zero and emits `::warning::` annotations when manual follow-up is required (merge conflicts, policy exclusions, policy validation problems, rate limits, etc.). A missing sync workflow, `mode.abandoned: fail`, and invalid policies under `SENTINEL_POLICY_VALIDATION=error` are the exceptions and fail the run.
- **Observability & traceability** – appends structured summaries to the durable PR and maintains a single "unknown severity" escalation issue.
- **Automerge** – an optional entrypoint merges the security PR when checks succeed.
- **Runtime awareness** – detects the repository’s `config.platform.php` (or lockfile platform entry) and switches the container PHP binary before running `composer audit` so the audit mirrors production.

## Repository Layout
```
actions/
  sentinel/action.yml         # Docker Action entrypoint for Sentinel runs
  automerge/action.yml        # Docker Action entrypoint for auto-merge
src/
  sentinel.sh                 # Orchestrates Composer audit and reporting
  automerge.sh                # Evaluates durable PR readiness and merges
  null_severity_issue.sh      # Manages consolidated unknown-severity issue
  render_pr.py                # Renders and updates durable PR body sections
  renovate_guard.sh           # Detects Renovate automation conflicts
  policy.py                   # Policy accessors (filters, PR settings, guard, escalation)
  validate_policy.py          # Schema validation for policy YAML
schemas/
  policy.schema.json          # Strict schema for `.github/composer-sentinel-settings.yml`
.tests/
  contract/                   # Bats contract suites for Sentinel/Automerge/Issue
  integration/                # Pytest integration scenarios and fixtures
  unit/                       # Focused unit tests (rendering, validation, etc.)
  perf/                       # Performance guardrails (large lockfile)
  smoke/                      # Committed fixtures for `make smoke`
```

## Smoke Demo (Local + CI)

- Local quickstart:
  - `make smoke` builds the Docker image, copies the committed fixture in `.tests/smoke/min-advisory/` to a scratch directory, runs Sentinel end-to-end (T013/T014), and then runs the aggregator to demonstrate Renovate guard + PR summaries (T011/T012).
  - Outputs JSON to `smoke-nogit/min-advisory/run-output.json` and `agg-output.json` (scratch directory, gitignored).

- CI (blocking):
  - Workflow: `.github/workflows/smoke.yml`.
  - Triggers on PRs that touch the action or smoke fixtures and on manual dispatch.
  - The job fails when either run does not produce valid Sentinel JSON; artifacts upload the JSON output for inspection.

## Prerequisites
- GitHub repository with Composer-managed project and branch protection on your production branch (e.g. `main`).
- GitHub Actions permissions to create/update PRs, issues, workflow files, and trigger downstream pipelines (`contents: write`, `pull_requests: write`, `issues: write`, `workflows: write`).
- Secrets (Target Repository): `SENTINEL_GIT_NAME`, `SENTINEL_GIT_EMAIL`, `COMPOSER_SENTINEL_TOKEN`.
- Policy requires `runtime.php.version` and `production.branch` in `.github/composer-sentinel-settings.yml`; declare the Composer runtime explicitly (e.g. `8.3`) so Sentinel installs/switches to the matching PHP minor before running Composer.

## Container Image
The actions use `runs.using: docker` with `image: ../../Dockerfile`, so the GitHub runner builds the Sentinel image from this repository's `Dockerfile` on every run. No registry credentials are needed to use the action, and the image itself does not contain a Docker CLI, so Sentinel never runs `docker login` inside the container. If the runner hits Docker Hub rate limits while pulling the `python:3.11-slim` base image, authenticate the runner before the Sentinel step (for example with `docker/login-action`).

## Policy Configuration
Create `.github/composer-sentinel-settings.yml` in each consumer repository. Key sections include:

```yaml
mode:
  strategy: require           # require: may raise composer.json constraints via `composer require` when
                              #   `composer update` cannot fix an advisory; update: composer.lock only
  max_bump: patch             # patch | minor | major: largest version change allowed for every package
                              #   composer.lock changes, including shared dependencies (see Remediation safety)
  include_dev: false          # true: also audit and remediate require-dev packages (default false)
  min_severity: high          # low | medium | high | critical | unknown; packages whose highest advisory is lower are skipped
                              #   and listed under Policy Exclusions (unknown-severity advisories are always kept)
  abandoned: report           # ignore | report (warning) | fail (warning + failed run); overrides the project's audit.abandoned

filters:
  exclude_packages: []        # package names or globs (e.g. "drupal/*") never updated, even as parent targets or transitive dependencies
  only_packages: []           # when non-empty, only advisories for these packages are remediated

pr:
  branch_prefix: "deps/"
  base: renovate
  title: "chore: composer security updates"   # replaces the generated "sec: <pkg> -> <version>" title
  labels: ["security", "automated"]          # applied when the durable PR is created
  draft: true                                 # open the durable PR as a draft

production:
  branch: main
  workflow_sync: true

runtime:
  php:
    version: "8.4"

git:
  actor:
    username: security-bot
    email: security-bot@example.com
    token_secret: COMPOSER_SENTINEL_TOKEN

merge_policy:
  allow_auto_merge: true
  force: false                # set true to force merges even when allow_auto_merge is false
  merge_method: squash
  # Sentinel uses `pr.base` as both the base branch for durable PRs and the merge target.
  # Force mode still requires all required status checks to succeed; Sentinel
  # will refuse to merge if conflicts are present and will raise/update a GitHub
  # issue documenting the conflict for follow-up.
  # Automerge only merges the durable PR when all of these hold:
  #   - head branch is exactly the durable branch (deps/composer-sentinel or the
  #     legacy deps/<repo>) in this repository (fork PRs are never selected);
  #   - the PR author is the Sentinel actor (sentinel_actor below, the
  #     `sentinel-actor` input, or by default the user the token authenticates as);
  #   - only composer.json and composer.lock are changed;
  #   - the PR targets `pr.base`: a retarget that fails or does not take effect stops the merge;
  #   - the latest Sentinel run recorded a passed audit verification for the exact head
  #     commit (see Remediation safety);
  #   - CI is green on that head commit: each `required-checks` entry must be a successful
  #     check run or commit status (failed, pending or missing stops the merge); with no
  #     `required-checks` input, the combined status and every check run must succeed
  #     (pending counts as not ready) and a head commit with no statuses and no check
  #     runs at all is merged. The merge is bound to the evaluated head SHA.
  # Branch protection still applies; do not give the token bypass permissions.
  # sentinel_actor: security-bot

unknown_severity:
  create_issue: true          # false: no escalation issue for unknown-severity advisories
  labels: ["team:secops"]     # added to the default security / priority: high / tracking labels
  assignees: []
  owner: "@secops"            # shown as "Required Owner" in the issue body

renovate_guard:
  mode: warn                  # off | warn | block (block skips remediation while Renovate PRs are open)
  labels_to_detect: ["renovate"]   # open PRs with any of these labels count as Renovate activity
  branch_prefixes: ["renovate/"]   # open PRs whose head branch starts with one of these count too
```

The `renovate-guard-mode` action input overrides `renovate_guard.mode` when set; otherwise the policy value is used (default `warn`).

Refer to `schemas/policy.schema.json` for the exhaustive list of fields. Unknown keys are reported as validation problems. When `production.branch` differs from `pr.base`, include the provided template at `examples/workflows/composer-sentinel-sync.yml` (copy it into `.github/workflows/composer-sentinel-sync.yml` in your repository; the legacy `.github/workflows/sentinel-sync.yml` name remains supported) in your repository to sync the durable branch from production on a schedule. By default the sync action performs a merge (fast-forward when possible); set `merge-strategy: ff-only` if you require a strict fast-forward. The workflow exits early when both branches match. Sentinel fails fast with an explicit error when `production.workflow_sync: true` and the sync workflow is missing so that repositories do not drift from production. Set `merge_policy.force: true` when you need Sentinel’s auto-merge entrypoint to proceed even if `allow_auto_merge` is false (for example, on emergency remediation branches).

### Policy validation
Every entrypoint validates the policy before doing any work. The mode comes from the `policy-validation` action input, else the `SENTINEL_POLICY_VALIDATION` environment variable, else `warn`:

- `warn` (default): one `::warning::Policy validation error at <path>: <message>` annotation per problem, plus a single notice that invalid policies will fail the run starting in the next minor/major release. The run continues; invalid or unknown values fall back to the defaults (for example, a missing `runtime.php.version` falls back to the PHP version in `composer.json`/`composer.lock`, and a missing `production.branch` falls back to `main`).
- `error`: the same problems are emitted as `::error::` annotations and the run stops with exit code 78 before touching the repository.

Keys removed in this release (`self_update`, `sync`, `runtime.php.extensions`, `mode.strategy: lock-only`) are reported as validation problems and otherwise ignored; `lock-only` behaves like the default `require` strategy.

### Remediation safety
- **`mode.max_bump` covers the whole lockfile.** After every `composer update` and `composer require`, Sentinel compares `composer.lock` with its previous state. Each changed package, including shared dependencies moved by `--with-all-dependencies`, must stay within the limit: `patch` allows changes within the same `major.minor` line, `minor` within the same major version, `major` anything. Downgrades are classified like upgrades. Added or removed packages need `minor` or `major`; branch versions (`dev-*`) and a version whose source reference moved need `major`. A violating result is reverted byte for byte and retried once without `--with-all-dependencies`; if that still violates the policy (or `filters.exclude_packages`), the files are restored and the advisories are listed under Policy Exclusions with the rejected changes. One violating package rejects the whole batch update for that run.
- **`mode.include_dev`** (default `false`) runs `composer audit --no-dev`, never uses `require-dev` roots as update targets and skips development-only findings. Set it to `true` to audit and remediate `require-dev` packages; a `require-dev` package raised by the `composer require` fallback stays in `require-dev`.
- **Audit verification.** A run only counts an advisory as fixed when both `composer audit` calls succeed. Exit codes 0–3 (the vulnerable/abandoned bitmask) are accepted with valid JSON, and a lock that lists no packages to audit is clean without calling Composer. A missing, unreadable or malformed `composer.lock` (no `packages` list, a `packages-dev` section that is not a list, or an entry without a non-empty `name` and string `version`) is a verification failure without calling Composer, never an empty lock; any other exit code (including timeouts and transport errors), empty or malformed JSON, an unexpected structure, or a vulnerable exit code without advisories is a verification failure. Sentinel then discards its lockfile changes, commits and pushes nothing (not even a rebase), reports every known advisory as unresolved, and sets `verification.status: failed` (with `verification.errors`) in the JSON output and the job summary. The run still exits 0 with warnings.
- **Verification record.** The result is written to the durable PR body as a hidden `composer-sentinel-verification` marker bound to the head SHA that was audited. Automerge refuses a PR whose marker is missing, duplicated, not `passed`, or for a different head. Before auditing, a run that finds an open durable PR replaces its marker with a `pending` record and reads the PR back to confirm it; if that cannot be confirmed (or GitHub cannot say whether a durable PR is open), the run stops with `pr.status: verification-blocked` before any audit, Composer update or push. The final `passed` or `failed` record is confirmed the same way, so a run whose result cannot be published leaves the PR `pending` and blocked until a later run records a verification. Automerge re-reads the PR immediately before merging, so a record withdrawn while checks were evaluated also stops the merge. After upgrading, an open durable PR is therefore only merged after the next Sentinel run records its verification.

## Using Sentinel in Another Repository (Target Repository)
1. **Expose this private action** – in `Settings → Actions → General` of `truecms/composer-sentinel`, allow the action to be used by selected repositories (or the entire organization).
2. **Pin to a commit SHA (recommended)** – reference a release by its full commit SHA with the version in a trailing comment. A SHA is immutable, so a later push or a moved tag cannot change the code that runs with your write-capable token. Dependabot and Renovate understand this format and propose upgrades:
   ```yaml
   # Recommended: immutable commit SHA of a release tag
   uses: truecms/composer-sentinel/actions/sentinel@<40-char-commit-sha> # v1.2.3
   # Convenience only: the moving major tag, which follows every tested release on its `<major>.x` branch
   uses: truecms/composer-sentinel/actions/sentinel@v1
   # Testing a branch
   uses: truecms/composer-sentinel/actions/sentinel@001-implement-composer-sentinel
   ```
   Resolve the SHA for a release with `gh api repos/truecms/composer-sentinel/commits/v1.2.3 --jq .sha`. The same applies to the `ref:` input when checking the action out with `actions/checkout`, and to third-party actions such as `actions/checkout` itself.
3. **Create workflows in the consumer repo**:
   - `.github/workflows/composer-sentinel.yml`
   - `.github/workflows/composer-sentinel-automerge.yml`
   - (optional) `.github/workflows/tests.yml` to run the contract/integration/unit suites if you vendor them.
4. **Add `.github/composer-sentinel-settings.yml` policy** tailored to the repository (copy `examples/composer-sentinel-settings.yml` into place and adjust as needed).
5. **Trigger a dry run** via the Actions UI or manual workflow dispatch and confirm the durable PR, PR body append, and unknown severity issue appear as expected.

### Example Sentinel Workflow
```yaml
name: Composer Sentinel

on:
  schedule:
    - cron: "0 16 * * WED"  # 02:00 AEST Thursday
    - cron: "0 17 * * WED"  # 03:00 AEST Thursday
    - cron: "0 18 * * WED"  # 04:00 AEST Thursday
    - cron: "0 19 * * WED"  # 05:00 AEST Thursday
    - cron: "0 20 * * WED"  # 06:00 AEST Thursday
    - cron: "0 19 * * SUN"  # 05:00 AEST Monday
    - cron: "0 19 * * MON"  # 05:00 AEST Tuesday
    - cron: "0 19 * * TUE"  # 05:00 AEST Wednesday
  workflow_dispatch:

jobs:
  sentinel:
    runs-on: ubuntu-latest
    permissions:
      contents: write
      pull-requests: write
      issues: write
      workflows: write
    steps:
      - name: Checkout
        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262  # v4.4.0
        with:
          token: ${{ secrets.COMPOSER_SENTINEL_TOKEN }}

      - name: Run Composer Sentinel
        uses: truecms/composer-sentinel/actions/sentinel@v1
        with:
          policy-path: .github/composer-sentinel-settings.yml
        env:
          COMPOSER_SENTINEL_TOKEN: ${{ secrets.COMPOSER_SENTINEL_TOKEN }}
          GITHUB_TOKEN: ${{ secrets.COMPOSER_SENTINEL_TOKEN }}
          SENTINEL_GIT_NAME: "Security Bot"
          SENTINEL_GIT_EMAIL: "security-bot@example.com"
```

### Example Automerge Workflow
```yaml
name: Composer Sentinel Automerge

on:
  schedule:
    - cron: "30 16 * * WED"  # 02:30 AEST Thursday
    - cron: "0 17 * * WED"   # 03:00 AEST Thursday
    - cron: "30 17 * * WED"  # 03:30 AEST Thursday
    - cron: "0 18 * * WED"   # 04:00 AEST Thursday
    - cron: "30 18 * * WED"  # 04:30 AEST Thursday
    - cron: "0 19 * * WED"   # 05:00 AEST Thursday
    - cron: "30 19 * * WED"  # 05:30 AEST Thursday
    - cron: "0 20 * * WED"   # 06:00 AEST Thursday
    - cron: "30 20 * * WED"  # 06:30 AEST Thursday
    - cron: "0 21 * * WED"   # 07:00 AEST Thursday
    - cron: "30 19 * * SUN"  # 05:30 AEST Monday
    - cron: "0 20 * * SUN"   # 06:00 AEST Monday
    - cron: "30 19 * * MON"  # 05:30 AEST Tuesday
    - cron: "0 20 * * MON"   # 06:00 AEST Tuesday
    - cron: "30 19 * * TUE"  # 05:30 AEST Wednesday
    - cron: "0 20 * * TUE"   # 06:00 AEST Wednesday
  workflow_dispatch:

jobs:
  automerge:
    runs-on: ubuntu-latest
    permissions:
      contents: write
      pull-requests: write
      workflows: write
    steps:
      - name: Checkout
        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262  # v4.4.0
        with:
          token: ${{ secrets.COMPOSER_SENTINEL_TOKEN }}

      - name: Run automerge entrypoint
        uses: truecms/composer-sentinel/actions/automerge@v1
        env:
          COMPOSER_SENTINEL_TOKEN: ${{ secrets.COMPOSER_SENTINEL_TOKEN }}
          GITHUB_TOKEN: ${{ secrets.COMPOSER_SENTINEL_TOKEN }}
```

## Local & Pre-Release Testing
- **Entry point smoke test**:
  ```bash
  ./entrypoint.sh sentinel --request .tests/integration/fixtures/vulnerable-run.json --output json
  ./entrypoint.sh automerge --request .tests/integration/fixtures/automerge-ready.json --output json
  ```
- **Docker validation**:
  ```bash
  docker build -t composer-sentinel .
  docker run --rm \
    -e GITHUB_TOKEN=dummy \
    -v "$PWD":/workspace \
    composer-sentinel /entrypoint.sh sentinel --request /workspace/.tests/integration/fixtures/vulnerable-run.json --output json
  ```
- **Automated tests**:
  ```bash
  pytest .tests/unit
  pytest .tests/integration
  bats .tests/contract
  bash .tests/perf/test_large_lockfile.sh
  ```

## GitHub Actions Runner Architecture
- **Prefer ARM64 + AMD64**: The published Docker image ships as a multi-arch manifest. Run Sentinel workflows on both `ubuntu-latest` (amd64) and `ubuntu-24.04-arm64` to catch platform-specific issues and benefit from ARM runner availability.
- **Matrix template**:
  ```yaml
  strategy:
    matrix:
      arch: [amd64, arm64]
    fail-fast: false
  runs-on: ${{ matrix.arch == 'arm64' && 'ubuntu-24.04-arm64' || 'ubuntu-latest' }}
  env:
    SENTINEL_RUNNER_ARCH: ${{ matrix.arch }}
  ```
  Remove `arm64` temporarily if a dependency blocks the rollout, but plan to re-enable once upstream support lands.
- **Cache hygiene**: Append `${{ matrix.arch }}` to Composer cache keys, Docker build cache scopes, and any workflow matrix outputs to avoid cross-architecture pollution.
- **Monitoring**: Workflow summaries now report per-architecture duration metrics, and Sentinel surfaces `SENTINEL_RUNNER_ARCH` in durable PR summaries so teams can correlate findings with the executing runner.

## AI Patch Recovery
Sentinel can hand Composer patch failures to the AI patch recovery helper. Provide an OpenAI API key, inspect the JSONL investigation log, and review fallback messaging when automation stops.

### Provide `OPENAI_API_KEY`
- **Target repositories** – add an `OPENAI_API_KEY` secret alongside the existing Sentinel secrets. The sentinel workflow automatically passes it through; no YAML changes are required.
- **Local smoke tests** – export the key before running the Docker image:
  ```bash
  export OPENAI_API_KEY="sk-your-key"
  docker run --rm \
    -e GITHUB_TOKEN=dummy \
    -e OPENAI_API_KEY="$OPENAI_API_KEY" \
    -v "$PWD":/workspace \
    composer-sentinel /entrypoint.sh sentinel fixtures/patch-failure/settings.yml false
  ```
- **No-key mode** – omit the secret to verify that Sentinel skips AI remediation while keeping the workflow green. The durable PR summary and workflow logs call out that manual follow-up is required.

### Inspect investigation logs
- Sentinel writes each AI interaction to `$RUNNER_TEMP/sentinel-ai-log.jsonl`. On GitHub-hosted runners this path appears in the workflow logs and the GitHub Action summary.
- When testing locally, mount a temp directory and tail the file after the run:
  ```bash
  TEMP_DIR="$(mktemp -d)"
  docker run --rm \
    -e GITHUB_TOKEN=dummy \
    -e OPENAI_API_KEY="$OPENAI_API_KEY" \
    -e RUNNER_TEMP=/tmp/sentinel \
    -v "$TEMP_DIR":/tmp/sentinel \
    -v "$PWD":/workspace \
    composer-sentinel /entrypoint.sh sentinel fixtures/patch-failure/settings.yml false
  tail -n 20 "$TEMP_DIR/sentinel-ai-log.jsonl"
  ```
- The JSONL schema matches `specs/003-i-need-to/contracts/ai-investigation-log.schema.json`; use `jq` or `python -m json.tool` to pretty-print individual entries when debugging.

### Failure fallback behaviour
- Sentinel attempts one AI-assisted retry. If the helper exhausts retries, proposes an unsafe major upgrade, or lacks an API key, Sentinel exits zero and flags the session as **Manual Follow-up Needed** or **Skipped (No API Key)** in the GitHub summary and durable PR.
- The summary also links to the investigation log so operators can audit attempted changes.
- Durable PRs continue to show the standard remediation tables; the new AI investigation block keeps the latest summary and evidence links visible for reviewers.

## Observability & Escalations
- **PR Body Append** – `render_pr.py update-pr` appends a new section for every run while preserving history and handles GitHub API retries/pagination.
- **Unknown Severity Issue** – `null_severity_issue.sh sync` finds or creates a consolidated issue (`composer-sentinel:unknown-severity`) and supports a `--dry-run` preview mode.
- **Annotations & Logs** – Sentinel emits annotations for branch sync status, policy exclusions, Renovate guard messaging, durable PR skip notices, and rate-limit warnings while keeping the workflow exit code zero.

## Releasing & Versioning
1. Run the full test suite and publish a release branch.
2. Push to the `<major>.x` branch (e.g. `1.x`). The `Tag Release` workflow runs only after the `Tests` workflow succeeds for that push. It then creates the next patch tag (e.g. `v1.0.2`) on the tested commit and moves the major tag (`v1`) to it. It is the only workflow that moves the major tag, and it skips commits that are no longer the branch tip. GitHub reads `workflow_run` workflows from the default branch, so the `main` copy of `release-tag.yml` gates every release branch.
3. Create a GitHub Release referencing the tag; optionally publish to the GitHub Marketplace for discoverability.
4. Consumers should pin to the release commit SHA (see above); the moving `v1` tag remains available for convenience.

### Build supply chain
- Third-party actions in this repository are pinned to full commit SHAs with a `# vX.Y.Z` comment. Resolve new SHAs with `gh api repos/<owner>/<repo>/git/ref/tags/<tag>` (dereference annotated tags via `git/tags/<sha>`).
- The Docker base image is pinned by digest in `Dockerfile`; bump it deliberately.
- Python dependencies are pinned with hashes in `requirements.txt` (image runtime) and `requirements-dev.txt` (Tests workflow) and installed with `--require-hashes`. Edit the matching `.in` file and regenerate with the `uv pip compile` command noted at its top.

### Prebuilt action image
The actions currently build the `Dockerfile` on every run. A prebuilt image is also published so they can switch to `docker://ghcr.io/truecms/composer-sentinel:v2` once the package can be made public. `.github/workflows/publish-image.yml` builds a multi-arch (`linux/amd64`, `linux/arm64`) image and pushes `vX.Y.Z`. It moves the `vX` image tag only when that version is the newest release of its major, so rebuilding an older release never rolls consumers back. `release-tag.yml` moves the git `vX` tag only after the image is published, and a rerun on an already-tagged commit retries the publish. It runs automatically after `release-tag.yml` creates a release, when a maintainer pushes a `vX.Y.Z` tag, or manually via `workflow_dispatch` with an existing tag. The GHCR package must be **public**: Docker action images are pulled before any step runs, so consumer workflows cannot log in first.

Rollout order when changing the image reference: publish the image for the current release (`workflow_dispatch`), confirm `docker pull ghcr.io/truecms/composer-sentinel:v2` works anonymously, then merge the `action.yml` change and release.

### Runtime limits
- Composer runs with `--no-install`; only `composer.json` and `composer.lock` change, and `composer audit --locked` checks the lockfile once before and once after remediation. `vendor/` is never required.
- Every external command has a timeout. AI patch recovery sessions use `SENTINEL_TIMEOUT_AI_RECOVERY` (default 1800s). Override the others with `SENTINEL_TIMEOUT_COMPOSER` (default 900s), `SENTINEL_TIMEOUT_GIT` (300s), `SENTINEL_TIMEOUT_APT` (600s) or `SENTINEL_TIMEOUT_DEFAULT` (120s); `0` disables a limit. A timed-out command is reported as a warning and treated as a failure (exit 124).
- The image bundles PHP 8.2, 8.3 and 8.4. Any other `runtime.php.version` triggers a slow runtime `apt-get` install with a warning; set `SENTINEL_SKIP_RUNTIME_INSTALL=1` to disable it.
- The example workflows set `timeout-minutes`. Sentinel and automerge share the `composer-sentinel-<repo>` concurrency group (`cancel-in-progress: false`) so they queue instead of racing on the durable branch; sync only pushes `pr.base` and uses its own per-workflow group.

## Security Hardening

### Breaking Change: `token_secret` Allowlist

Starting with this release, the `git.actor.token_secret` field in your policy YAML is validated against an allowlist. Only the following environment variable names are accepted:

- `GITHUB_TOKEN`
- `COMPOSER_SENTINEL_TOKEN`
- `SENTINEL_<NAME>_TOKEN` (any name matching `SENTINEL_[A-Z_]+_TOKEN`)

**If your policy uses a custom `token_secret` name that does not match these patterns**, Sentinel will emit a warning and fall back to `COMPOSER_SENTINEL_TOKEN` / `GITHUB_TOKEN`.

#### Migration Steps

1. Check your `.github/composer-sentinel-settings.yml` for the `git.actor.token_secret` value.
2. If it matches one of the allowed patterns above, no action is needed.
3. If it uses a custom name (e.g. `MY_DEPLOY_TOKEN`), rename the GitHub Actions secret to use one of the allowed patterns:
   - Rename the secret to `SENTINEL_DEPLOY_TOKEN` (or any `SENTINEL_*_TOKEN` pattern).
   - Update `token_secret` in your policy file to match.
   - Update your workflow `env:` block to pass the secret under the new name.

**Example migration:**
```yaml
# Before (will be rejected):
git:
  actor:
    token_secret: MY_DEPLOY_TOKEN

# After:
git:
  actor:
    token_secret: SENTINEL_DEPLOY_TOKEN
```

### Other Security Improvements (Non-Breaking)

- **Token no longer embedded in git remote URLs** — credentials are passed to git through `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`/`GIT_CONFIG_VALUE_n` environment variables (never on the command line), failed git commands are logged as exit code plus redacted stderr, and the base64 auth value is registered with `::add-mask::`.
- **Composer runs without credentials** — Composer commands run with an environment stripped of `*_TOKEN`, `*_PASSWORD`, `*_SECRET` and `*_API_KEY` variables (`COMPOSER_AUTH` is kept); Sentinel's own audit and show calls also pass `--no-plugins`.
- **GITHUB_OUTPUT sanitisation** — newline characters are stripped from values written to `$GITHUB_OUTPUT` to prevent delimiter injection.
- **PHP version validation** — the `runtime.php.version` value is validated against a strict digits-and-dots pattern before being used in package installation.
- **Token passed via environment** — the null-severity-issue sync command no longer passes the GitHub token as a CLI argument (visible in `/proc`); it uses an environment variable instead.
- **SHA-256 for merge identifiers** — the automerge hash function has been upgraded from SHA-1 to SHA-256.
- **Repository name validation** — `GITHUB_REPOSITORY` is validated against `owner/repo` format to prevent injection through malformed values.
- **yq checksum verification** — the Dockerfile now verifies the SHA-256 checksum of the downloaded `yq` binary.
- **Composer installer signature verification** — the Dockerfile now verifies the SHA-384 signature of the Composer installer before execution.
- **GitHub API URL validation** — API base URLs are validated for HTTPS, non-private IP, and host allowlisting before attaching bearer tokens. Set `SENTINEL_ALLOWED_GITHUB_API_HOSTS` for custom approved hosts.
- **Workflow command escaping** — `notice()`, `warning()`, `error()`, and `group()` messages are escaped to prevent `%`, `\r`, and `\n` injection into GitHub Actions workflow commands.
- **Randomised request files** — transient request JSON files now use `mktemp` with randomised suffixes instead of predictable paths.
- **Secure temporary files** — renovate signal files use `tempfile.NamedTemporaryFile` for safer temporary file handling.
- **Multiline-safe GITHUB_OUTPUT** — output writes use heredoc delimiters to prevent value injection across output boundaries.

## Contributing
- Follow the project’s constitution and task checklist in `specs/001-implement-composer-sentinel/tasks.md`.
- Keep schema, documentation, and behaviour changes in the same pull request.
- Ensure `composer update` operations remain security-only and respect policy exclusions.

For deeper design context, review `docs/composer-sentinel-spec-v3.md` and the feature-specific artifacts under `specs/001-implement-composer-sentinel/`.
