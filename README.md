# Composer Sentinel

Composer Sentinel is a Docker-based GitHub Action that performs security-only Composer remediations, maintains a durable security pull request, and keeps pipelines green by surfacing actionable warnings instead of failing workflows. The repository also ships an optional auto-merge entrypoint and self-update helper so security updates stay on track without human babysitting.

## Why Sentinel?
- **Security-only focus** – updates Composer dependencies only when advisories or abandoned packages are flagged.
- **Durable security PR** – maintains a single branch (e.g. `deps/<repo>`) that is rebased from production before every lockfile change.
- **Schema-first policy** – validates `.github/composer-sentinel.yml` against a strict JSON schema to keep documentation and runtime aligned.
- **Always green workflows** – exits zero and emits `::warning::` annotations when manual follow-up is required (merge conflicts, policy exclusions, rate limits, etc.).
- **Observability & traceability** – appends structured summaries to the durable PR and maintains a single "unknown severity" escalation issue.
- **Automerge & self-update** – optional entrypoints merge the security PR when checks succeed and keep consumer workflows pinned to approved versions.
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
  self_update.py              # Keeps downstream workflows pinned to latest tag
  validate_policy.py          # Schema validation for policy YAML
schemas/
  policy.schema.json          # Strict schema for `.github/composer-sentinel.yml`
templates/
  pr_body.md.tmpl             # Append-only PR body template
.tests/
  contract/                   # Bats contract suites for Sentinel/Automerge/Issue
  integration/                # Pytest integration scenarios and fixtures
  unit/                       # Focused unit tests (rendering, validation, etc.)
  perf/                       # Performance guardrails (large lockfile)
```

## Prerequisites
- GitHub repository with Composer-managed project and branch protection on your production branch (e.g. `main`).
- GitHub Actions permissions to create/update PRs, issues, workflow files, and trigger downstream pipelines (`contents: write`, `pull_requests: write`, `issues: write`, `workflows: write`).
- Secrets: `SENTINEL_GIT_NAME`, `SENTINEL_GIT_EMAIL` for commit authorship, plus `COMPOSER_SENTINEL_TOKEN` (PAT or GitHub App token with `repo` + `workflow` scopes) used to push the durable PR as an authorized user.
- Recommended: declare your PHP runtime in `composer.json` (`"config": { "platform": { "php": "8.3.12" } }`) so Sentinel can match the interpreter before running `composer audit`.

## Policy Configuration
Create `.github/composer-sentinel.yml` in each consumer repository. Key sections include:

```yaml
mode:
  strategy: require           # require | update | lock-only
  max_bump: patch             # max allowed bump (patch/minor/major)
  include_dev: false          # whether to include require-dev packages
  min_severity: high          # minimum advisory severity to act on
  abandoned: report           # how to react to abandoned packages

filters:
  exclude_packages: []
  only_packages: []

pr:
  branch_prefix: "deps/"
  base: main
  title: "chore: composer security updates"
  labels: ["security", "automated"]
  draft: true

git:
  actor:
    username: security-bot
    email: security-bot@example.com
    token_secret: COMPOSER_SENTINEL_TOKEN

merge_policy:
  allow_auto_merge: true
  merge_method: squash
  target_branch: main

unknown_severity:
  create_issue: true
  labels: ["security", "priority: high", "composer-sentinel:unknown-severity"]
  assignees: []

renovate_guard:
  mode: warn                  # off | warn | block

self_update:
  enabled: false
  branch_prefix: "deps/update-action/"
  workflow_glob: ".github/workflows/*.yml"
```

Refer to `schemas/policy.schema.json` for the exhaustive list of fields. The Sentinel run fails fast (but exits zero) when validation errors are detected and prints actionable schema pointers.

## Using Sentinel in Another Repository
1. **Expose this private action** – in `Settings → Actions → General` of `truecms/composer-sentinel`, allow the action to be used by selected repositories (or the entire organization).
2. **Reference by branch/commit** – while testing, pin to the feature branch or commit SHA:
   ```yaml
   uses: truecms/composer-sentinel/actions/sentinel@001-implement-composer-sentinel
   # or
   uses: truecms/composer-sentinel/actions/sentinel@<commit-sha>
   ```
3. **Create workflows in the consumer repo**:
   - `.github/workflows/composer-sentinel.yml`
   - `.github/workflows/composer-sentinel-automerge.yml`
   - (optional) `.github/workflows/tests.yml` to run the contract/integration/unit suites if you vendor them.
4. **Add `.github/composer-sentinel.yml` policy** tailored to the repository.
5. **Trigger a dry run** via the Actions UI or manual workflow dispatch and confirm the durable PR, PR body append, and unknown severity issue appear as expected.

### Example Sentinel Workflow
```yaml
name: Composer Sentinel

on:
  schedule:
    - cron: "0 6 * * 1"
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
        uses: actions/checkout@v4

      - name: Run Composer Sentinel
        uses: truecms/composer-sentinel/actions/sentinel@001-implement-composer-sentinel
        with:
          policy-path: .github/composer-sentinel.yml
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          COMPOSER_SENTINEL_TOKEN: ${{ secrets.COMPOSER_SENTINEL_TOKEN }}
          SENTINEL_GIT_NAME: "Security Bot"
          SENTINEL_GIT_EMAIL: "security-bot@example.com"
```

### Example Automerge Workflow
```yaml
name: Composer Sentinel Automerge

on:
  schedule:
    - cron: "30 6 * * 1"
  workflow_dispatch:

jobs:
  automerge:
    runs-on: ubuntu-latest
    permissions:
      contents: write
      pull-requests: write
    steps:
      - name: Checkout
        uses: actions/checkout@v4

      - name: Run automerge entrypoint
        uses: truecms/composer-sentinel/actions/automerge@001-implement-composer-sentinel
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          COMPOSER_SENTINEL_TOKEN: ${{ secrets.COMPOSER_SENTINEL_TOKEN }}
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

## Observability & Escalations
- **PR Body Append** – `render_pr.py update-pr` appends a new section for every run while preserving history and handles GitHub API retries/pagination.
- **Unknown Severity Issue** – `null_severity_issue.sh sync` finds or creates a consolidated issue (`composer-sentinel:unknown-severity`) and supports a `--dry-run` preview mode.
- **Annotations & Logs** – Sentinel emits annotations for branch sync status, policy exclusions, Renovate guard messaging, and rate-limit warnings while keeping the workflow exit code zero.

## Self-Update Workflow (Optional)
When `self_update.enabled: true`, Sentinel emits tasks for `src/self_update.py` to keep downstream workflows pinned to the latest major tag. Combine with branch protection and the automerge entrypoint to keep the automation stack up to date automatically.

## Releasing & Versioning
1. Run the full test suite and publish a release branch.
2. Tag the Docker image with a semantic version (e.g. `v1.0.0`) and push the tag.
3. Create a GitHub Release referencing the tag; optionally publish to the GitHub Marketplace for discoverability.
4. Maintain a moving major tag (`v1`) so consumers can pin without adopting breaking changes.

## Contributing
- Follow the project’s constitution and task checklist in `specs/001-implement-composer-sentinel/tasks.md`.
- Keep schema, documentation, and behaviour changes in the same pull request.
- Ensure `composer update` operations remain security-only and respect policy exclusions.

For deeper design context, review `docs/composer-sentinel-spec-v3.md` and the feature-specific artifacts under `specs/001-implement-composer-sentinel/`.
