
# Composer Sentinel: design and implementation spec

> Security-only Composer updates with one durable pull request per repo. Scheduled. Policy driven. Inspired by Renovate, but scoped to fill the security-only gap.

**Status**: implementation spec  
**Repository name**: `truecms/composer-sentinel`  
**Action entrypoints**:  
- `truecms/composer-sentinel/actions/sentinel`  
- `truecms/composer-sentinel/actions/automerge`

---

## overview

Composer Sentinel is a Docker-based GitHub Action that runs on a schedule, audits PHP dependencies with `composer audit`, applies policy-driven updates, and opens or updates a single durable pull request. A second scheduled workflow can auto-merge that pull request when your CI checks pass and branch protection allows it.

Key traits:

- Always green. The action never fails the build. It either updates one PR or does nothing.
- Security-only focus. We act only on `composer audit` and abandoned-package signals.
- Renovate-like policy that is minimal and self-documented. YAML comments are supported and are safe in YAML.
- Self-update capable. When enabled, the action can bump consumer workflows to the latest compatible tag of this action, with separate auto-merge policy.
- One PR at a time. We reuse an existing open PR that matches our branch prefix. No duplicate PRs.
- Unknown severity escalation. Advisories with `severity: null` open or update a high priority issue so humans can triage quickly.
- Renovate coexistence guard. Optional detection and safe behaviour when Renovate is present in the same repo.

> Inspiration: [Renovate](https://docs.renovatebot.com/) is excellent for general dependency hygiene, but it does not strictly separate security and non-security updates. Composer Sentinel fills that gap by acting only on audit findings, and by providing a clear policy for unknown severity and exclusions.

---

## do we ship one image or two images

**Recommendation**: one image, two action entrypoints.

- Single Docker image keeps maintenance, caching and self-update simple.
- Two action entrypoints in the same repo provide clear separation. Each entrypoint passes a different first argument to the same container binary.
- If you later want a slim auto-merge image, you can publish a new tag that contains only curl, jq and yq. Start with one image first.

Structure:

```
truecms/composer-sentinel/
  actions/
    sentinel/action.yml     # uses Dockerfile, runs entrypoint.sh sentinel
    automerge/action.yml    # uses Dockerfile, runs entrypoint.sh automerge
  Dockerfile
  entrypoint.sh             # dispatches on $1 in {sentinel, automerge}
  src/
    sentinel.sh
    automerge.sh
    renovate_guard.sh
    null_severity_issue.sh
    render_pr.py
    validate_policy.py
    self_update.py
  schemas/
    policy.schema.json
  templates/
    pr_body.md.tmpl
  .github/
    workflows/
      release.yml           # build and publish image, tag v1
  README.md
```

### Implementation updates (2025-09-28)
- `src/render_pr.py update-pr` now performs PR body updates via a shared GitHub client that automatically retries on 5xx errors, respects `Retry-After`/rate-limit headers, and paginates through linked responses before appending the latest Sentinel section. The CLI falls back to `GITHUB_TOKEN` and `GITHUB_API_URL` environment variables.
- `src/null_severity_issue.sh sync` consumes the same client to create or update the consolidated unknown-severity issue, following pagination to locate existing issues with the `composer-sentinel:unknown-severity` label and offering a `--dry-run` preview.
- `.tests/perf/test_large_lockfile.sh` executes a high-volume Sentinel run (2,000 advisories) and fails if runtime exceeds the ten minute SLO, providing a repeatable performance guardrail.
- `.github/workflows/tests.yml` runs contract, integration, unit, and performance checks on every push/PR so CI catches regressions before release.
- Sentinel now requires `runtime.php.version` in policy. The Docker image ships PHP 8.2, 8.3, and 8.4 and switches the interpreter with `update-alternatives`; when policy omits the runtime Sentinel falls back to Composer’s platform config.
- Sentinel captures dependency update metadata (from → to, advisories, Packagist metadata) and folds it into a single remediation table in the durable PR body, pairing each package with advisory links, CVE references, severity, and reported timestamps while dropping the separate dependency update grid.
- Durable PR titles are normalised to the `sec: package -> version` convention and `render_pr.py` warns when the live title diverges.
- Automerge raises or updates a labelled GitHub issue whenever merge conflicts block the durable PR—even in force mode—so operators can resolve conflicts without hunting through logs.
- Entry points attempt Docker registry authentication up-front using `SENTINEL_DOCKER_*` secrets (both Source and Target repos). Missing credentials surface as warnings rather than hard failures.

### Implementation updates (2025-10-04)
- GitHub Action summaries and durable PR bodies now share a single remediation table with headers (`Package`, `Advisory`, `CVE`, `Version`, `Severity`, `Reported`). CVE and GHSA identifiers hyperlink to the resolved `advisory_url`, `reported_at` values surface publication timestamps, and Drupal risk labels fill the severity column whenever Composer omits `severity`.
- Policy exclusions and manual review advisories move to narrative sections beneath the remediation table so the summary contains only one table while still surfacing justification, recommended versions, and Drupal risk details.

### Implementation updates (2025-10-09)
- `src/sentinel.sh` now detects Composer patch failures, calls `src/ai_patch_recovery.py`, and threads the orchestrator’s status (success, manual-needed, skipped) back into durable PR sections without failing the workflow.
- `entrypoint.sh` exposes the investigation log path through `RUNNER_TEMP` so both the AI helper and GitHub Action summary link to the same JSONL artefact.
- The Docker image pins `openai` and `httpx` versions to keep the AI helper reproducible and compliant with the spec’s audit requirements.
- `templates/pr_body.md.tmpl` and `src/render_pr.py` include an “AI Investigation” block so durable PRs surface summary links and evidence alongside the existing remediation tables.
- Documentation (`README.md`, quickstart) now calls out the `OPENAI_API_KEY` expectation, log inspection commands, and manual fallback behaviour for exhausted retries or missing credentials.
- Docker build pipeline uses Buildx/QEMU to produce a single multi-architecture manifest (`linux/amd64`, `linux/arm64`) while guarding cache scopes per architecture so tag parity stays intact.
- Tests execute on both `ubuntu-latest` (amd64) and `ubuntu-24.04-arm64`, publishing per-architecture duration metrics to the workflow summary for performance tracking.

### Implementation updates (2026-11-04)
- `mode.max_bump` is enforced on the resulting `composer.lock`, not only on the `composer require` target: every changed package, including shared dependencies moved by `--with-all-dependencies`, must stay within the limit (`src/lock_policy.py`). Added or removed packages need `minor` or `major`; branch versions and moved source references need `major`. A violating result is restored byte for byte and retried once without `--with-all-dependencies`, alongside the existing `filters.exclude_packages` guard.
- `mode.include_dev: false` (the default, as in the policy example above) runs `composer audit --no-dev`, excludes `require-dev` roots from parent targets and skips development-only findings. This replaces the earlier behaviour of auditing and targeting `require-dev` packages regardless of the setting.
- The post-change audit is a verification step rather than `|| true`: exit codes 0–3 with valid JSON are accepted, while other exit codes, timeouts, empty or malformed JSON, an unexpected structure, or a vulnerable exit code without advisories mark the run's verification as failed. Only a lock whose package lists can be inspected may skip the audit as empty: a missing or malformed `composer.lock` (no `packages` list, a present `packages-dev` that is not a list, or an entry without a non-empty `name` and string `version`) fails verification before Composer runs (malformed-lock audit guard). A failed verification commits and pushes nothing, keeps every known advisory unresolved and is reported as `verification.status: failed` in the JSON output and job summary; the workflow keeps its warning/zero-exit convention.
- Sentinel records the verification on the durable PR body as a marker bound to the audited head SHA (`src/verification.py`). Before auditing an open durable PR, the run writes a `pending` marker and confirms it by reading the PR back; if it cannot (including when the open-PR lookup fails), the run stops with `pr.status: verification-blocked` before any audit, Composer update or push. The final `passed`/`failed` marker is confirmed the same way; if it cannot be published, the `pending` marker keeps the PR out of automerge (`verification.merge_blocked: true`). Automerge, a separate workflow run, merges only a head with a `passed` record, evaluates `required-checks` live on that head (the request no longer carries a precomputed `checks_ok`), and stops when the `pr.base` retarget fails or does not take effect or when the head or base moves during evaluation. It re-reads the PR immediately before the merge call and re-applies the head, base and verification checks to that fresh copy.

## runner architecture support

- **Default matrix**: Sentinel workflows now recommend a `matrix.arch` strategy of `[amd64, arm64]`, mapping to `runs-on: ubuntu-latest` for amd64 and `runs-on: ubuntu-24.04-arm64` for arm64. Consumers can temporarily drop the arm64 entry by setting `matrix.arch: [amd64]` during phased rollouts.
- **Multi-arch image**: Docker releases must be built with `docker/setup-buildx-action` and `--platform linux/amd64,linux/arm64`, using cache scopes containing the architecture string to prevent digest collisions across runners.
- **Environment wiring**: Workflows expose `SENTINEL_RUNNER_ARCH=${{ matrix.arch }}` so durable PRs and job summaries can attribute findings to the executing architecture.
- **Cache hygiene**: Composer caches, GitHub Actions caches, and Docker layer caches must include `${{ matrix.arch }}` (or equivalent) in their keys to avoid cross-architecture reuse that would corrupt builds.
- **Operational guidance**: Downstream repositories should monitor the durable PR summary and workflow duration metrics during the ARM rollout, reverting to amd64-only if language extensions or Composer plugins lack arm64 support. Document deviations in Sentinel runbooks to feed back into future image iterations.

---

## policy file

Path in consumer repos: `.github/composer-sentinel-settings.yml` (legacy `.github/composer-sentinel.yml` remains supported as a fallback)

```yaml
# Composer Sentinel policy
# YAML comments are safe and encouraged. They will not break parsing.

mode:
  strategy: require             # require | update | lock-only
  max_bump: patch               # patch | minor | major
  include_dev: false            # include require-dev in audit if true
  min_severity: high            # low | medium | high | critical
  abandoned: report             # ignore | report | fail

runtime:
  php:
    version: '8.3'              # required: minor version Sentinel will install/switch to

# Runtime governs the PHP interpreter used for every Composer invocation. When omitted Sentinel
# falls back to composer.json/config.platform.php (or the lockfile `platform` section), but policy
# validation now requires an explicit `runtime.php.version` to avoid ambiguity across environments.

filters:
  exclude_packages:             # never update these, even if vulnerable
    - drupal/thunder_theme
    - phpunit/phpunit
  only_packages: []             # optional allow-list, usually empty

pr:
  branch_prefix: "deps/"    # prefix for PR branches created by Sentinel
  base: renovate                # durable PR targets the staging branch
  title: "chore: composer security updates"
  labels: ["security", "automated"]
  draft: true                   # open PR as draft first
  reviewers: ["alice", "bob"]   # request reviews from these users

production:
  branch: main                  # canonical production branch feeding Sentinel
  workflow_sync: true           # require scheduled sync workflow when branch != pr.base

git:
  actor:
    username: security-bot       # GitHub username with write access
    email: security-bot@example.com
    token_secret: COMPOSER_SENTINEL_TOKEN

# `production.branch` is the canonical source of truth for customer traffic.
# Repositories may set `pr.base` to a staging branch (e.g., renovate) while keeping
# Sentinel’s rebases anchored to production. When `workflow_sync` is true a
# scheduled sync workflow must exist to fast-forward `pr.base` from production.
# Sentinel fails fast with an actionable error when this workflow is absent so
# that durable security PRs never diverge from production commits.

merge_policy:
  allow_auto_merge: true
  force: false                # set true to merge even when allow_auto_merge is false
  merge_method: squash          # merge | squash | rebase
  # Sentinel uses `pr.base` as both the durable branch base and merge target.
  # Regardless of force, all required status checks must succeed; if Sentinel
  # encounters merge conflicts it skips the merge and raises/updates a GitHub issue.

self_update:
  enabled: false
  branch_prefix: "deps/update-action/"
  workflow_glob: ".github/workflows/*.yml"
  pin: "major"                  # major | exact
  action_repo: "truecms/composer-sentinel"
  merge_policy:
    allow_auto_merge: true
    merge_method: squash

unknown_severity:
  create_issue: true
  title: "composer-sentinel: advisories with unknown severity"
  labels: ["security", "priority: high", "composer-sentinel:unknown-severity"]
  assignees: []                 # optional GitHub usernames to assign
  consolidate: true             # single issue updated each run

renovate_guard:
  mode: warn                    # off | warn | block
  labels_to_detect: ["renovate"]# if open PRs carry any of these labels, guard triggers
  branch_prefixes: ["renovate/"]# open PR heads starting with any of these imply Renovate PRs

sync:
  enable: true
  source_branch: production     # branch to sync into the Sentinel PR branch
  mode: rebase                  # rebase | merge
  message: "chore: sync production into security branch before updates"
# Sentinel infers git author identity from git.actor. When `token_secret` is
# omitted the default `COMPOSER_SENTINEL_TOKEN` secret is used; workflows must
# expose that variable so durable PR pushes originate from a user token and do
# not suppress downstream workflows. Setting `merge_policy.force: true` overrides
# `allow_auto_merge` and allows the automerge workflow to proceed even when
# policy gates would normally block it (use sparingly).
```

Notes:

- The file remains self-documented. Comments use `#` which YAML ignores.
- `renovate_guard.mode` behaviour:
  - `off`: ignore Renovate signals.
  - `warn`: log a warning but continue.
  - `block`: exit 0 with a clear message and do nothing. Prevents tug-of-war with Renovate.
- `sync` lets you rebase or merge your production branch into the Sentinel branch each run, before applying updates. Useful when production is the real source of truth.

---

## configuration schema

`schemas/policy.schema.json`

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["runtime", "production"],
  "additionalProperties": false,
  "properties": {
    "mode": {
      "type": "object",
      "required": ["strategy", "max_bump", "include_dev", "min_severity", "abandoned"],
      "additionalProperties": false,
      "properties": {
        "strategy": { "enum": ["require", "update", "lock-only"] },
        "max_bump": { "enum": ["patch", "minor", "major"] },
        "include_dev": { "type": "boolean" },
        "min_severity": { "enum": ["low", "medium", "high", "critical"] },
        "abandoned": { "enum": ["ignore", "report", "fail"] }
      }
    },
    "filters": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "exclude_packages": { "type": "array", "items": { "type": "string" } },
        "only_packages": { "type": "array", "items": { "type": "string" } }
      }
    },
    "pr": {
      "type": "object",
      "required": ["branch_prefix", "base", "title", "labels", "draft", "reviewers"],
      "additionalProperties": false,
      "properties": {
        "branch_prefix": { "type": "string" },
        "base": { "type": "string" },
        "title": { "type": "string" },
        "labels": { "type": "array", "items": { "type": "string" } },
        "draft": { "type": "boolean" },
        "reviewers": { "type": "array", "items": { "type": "string" } }
      }
    },
    "production": {
      "type": "object",
      "required": ["branch"],
      "additionalProperties": false,
      "properties": {
        "branch": { "type": "string" },
        "workflow_sync": { "type": "boolean" }
      }
    },
    "merge_policy": {
      "type": "object",
      "required": ["allow_auto_merge", "merge_method"],
      "additionalProperties": false,
      "properties": {
        "allow_auto_merge": { "type": "boolean" },
        "merge_method": { "enum": ["merge", "squash", "rebase"] }
      }
    },
    "self_update": {
      "type": "object",
      "required": ["enabled", "branch_prefix", "workflow_glob", "pin", "action_repo", "merge_policy"],
      "additionalProperties": false,
      "properties": {
        "enabled": { "type": "boolean" },
        "branch_prefix": { "type": "string" },
        "workflow_glob": { "type": "string" },
        "pin": { "enum": ["major", "exact"] },
        "action_repo": { "type": "string" },
        "merge_policy": {
          "type": "object",
          "required": ["allow_auto_merge", "merge_method"],
          "additionalProperties": false,
          "properties": {
            "allow_auto_merge": { "type": "boolean" },
            "merge_method": { "enum": ["merge", "squash", "rebase"] }
          }
        }
      }
    },
    "unknown_severity": {
      "type": "object",
      "required": ["create_issue", "title", "labels", "assignees", "consolidate"],
      "additionalProperties": false,
      "properties": {
        "create_issue": { "type": "boolean" },
        "title": { "type": "string" },
        "labels": { "type": "array", "items": { "type": "string" } },
        "assignees": { "type": "array", "items": { "type": "string" } },
        "consolidate": { "type": "boolean" }
      }
    },
    "renovate_guard": {
      "type": "object",
      "required": ["mode", "labels_to_detect", "branch_prefixes"],
      "additionalProperties": false,
      "properties": {
        "mode": { "enum": ["off", "warn", "block"] },
        "labels_to_detect": { "type": "array", "items": { "type": "string" } },
        "branch_prefixes": { "type": "array", "items": { "type": "string" } }
      }
    },
    "sync": {
      "type": "object",
      "required": ["enable", "source_branch", "mode", "message"],
      "additionalProperties": false,
      "properties": {
        "enable": { "type": "boolean" },
        "source_branch": { "type": "string" },
        "mode": { "enum": ["rebase", "merge"] },
        "message": { "type": "string" }
      }
    }
  }
}
```

---

## action entrypoints

Two actions live in subfolders. Both share the same Dockerfile and image. Each passes a different mode argument to the container.

`actions/sentinel/action.yml`:

```yaml
name: "Composer Sentinel"
description: "Audit with Composer and open or update one security PR"
author: "truecms"
inputs:
  config-path:
    description: "Path to repo policy"
    default: ".github/composer-sentinel-settings.yml"
  strict:
    description: "Fail step when policy is missing or invalid"
    default: "false"
runs:
  using: "docker"
  image: "../../Dockerfile"
  args:
    - "sentinel"
    - "${{ inputs.config-path }}"
    - "${{ inputs.strict }}"
```

`actions/automerge/action.yml`:

```yaml
name: "Composer Sentinel AutoMerge"
description: "Find Sentinel PRs and merge when CI is green"
author: "truecms"
inputs:
  config-path:
    description: "Path to repo policy"
    default: ".github/composer-sentinel-settings.yml"
runs:
  using: "docker"
  image: "../../Dockerfile"
  args:
    - "automerge"
    - "${{ inputs.config-path }}"
```

---

## docker image

`Dockerfile`:

```dockerfile
FROM composer:2

# System tools
RUN if [ -f /etc/alpine-release ]; then \
      apk add --no-cache git curl jq yq python3 py3-pip ; \
    else \
      apt-get update -y && apt-get install -y --no-install-recommends git curl jq ca-certificates python3 python3-pip && \
      update-ca-certificates && \
      curl -L https://github.com/mikefarah/yq/releases/latest/download/yq_linux_amd64 -o /usr/local/bin/yq && chmod +x /usr/local/bin/yq ; \
    fi && \
    pip3 install --no-cache-dir jsonschema==4.*

COPY schemas/policy.schema.json /schemas/policy.schema.json
COPY templates/pr_body.md.tmpl /templates/pr_body.md.tmpl
COPY src /src
COPY entrypoint.sh /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
```

---

## entrypoint dispatcher

`entrypoint.sh` handles both modes. It also checks Composer version, validates policy, and dispatches to the correct script.

`entrypoint.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-sentinel}"                   # sentinel | automerge
CONFIG_PATH="${2:-.github/composer-sentinel-settings.yml}"
STRICT="${3:-false}"

# Pretty errors
err() { echo "::error::$*"; }

# Minimum Composer version for --ignore-severity
MIN_COMPOSER="2.8.0"
CURR_COMPOSER="$(composer --version | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' || echo 0.0.0)"
python3 - "$MIN_COMPOSER" "$CURR_COMPOSER" <<'PY'
import sys
def ver(s): return tuple(map(int, s.split('.')[:3]))
sys.exit(0 if ver(sys.argv[2]) >= ver(sys.argv[1]) else 1)
PY
if [ $? -ne 0 ]; then
  err "Composer $MIN_COMPOSER or higher is required. Found $CURR_COMPOSER"
  exit 1
fi

# Validate policy
python3 /src/validate_policy.py "$CONFIG_PATH" "$STRICT"

# Dispatch
if [ "$MODE" = "sentinel" ]; then
  /src/sentinel.sh "$CONFIG_PATH"
  exit 0
fi

if [ "$MODE" = "automerge" ]; then
  /src/automerge.sh "$CONFIG_PATH"
  exit 0
fi

err "Unknown mode: $MODE"
exit 1
```

---

## renovate coexistence guard

`src/renovate_guard.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

CONFIG_PATH="$1"
API="https://api.github.com/repos/${GITHUB_REPOSITORY}"
AUTH=(-H "Authorization: Bearer ${GITHUB_TOKEN}" -H "Accept: application/vnd.github+json")

mode=$(yq -r '.renovate_guard.mode' "$CONFIG_PATH")
[ "$mode" = "off" ] && exit 0

labels=($(yq -r '.renovate_guard.labels_to_detect[]?' "$CONFIG_PATH"))
prefixes=($(yq -r '.renovate_guard.branch_prefixes[]?' "$CONFIG_PATH"))

found=0

# Detect Renovate config files
for f in .github/renovate.json .github/renovate.json5 .renovaterc .renovaterc.json renovate.json renovate.json5; do
  if [ -f "$f" ]; then found=1; break; fi
done
# Detect via open PRs
prs=$(curl -fsSL "${AUTH[@]}" "$API/pulls?state=open&per_page=100")
if [ "$found" -eq 0 ]; then
  head_match=$(echo "$prs" | jq -r --argjson p "$(printf '%s\n' "${prefixes[@]}" | jq -R . | jq -s .)" \
    '[.[] | select([.head.ref] | inside($p))] | length > 0')
  [ "$head_match" = "true" ] && found=1
fi
if [ "$found" -eq 0 ] && [ "${#labels[@]}" -gt 0 ]; then
  for lab in "${labels[@]}"; do
    lab_match=$(echo "$prs" | jq -r --arg l "$lab" \
      '[.[] | select(any(.labels[]?; .name==$l))] | length > 0')
    [ "$lab_match" = "true" ] && found=1 && break
  done
fi

if [ "$found" -eq 1 ]; then
  case "$mode" in
    warn)
      echo "::warning::Renovate activity detected. Proceeding with Composer Sentinel."
      ;;
    block)
      echo "::notice::Renovate activity detected. Composer Sentinel will exit without changes."
      exit 0
      ;;
  esac
fi
```

---

## sentinel core flow

`src/sentinel.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail
CONFIG_PATH="$1"

# Read policy
yqread() { yq -r "$1" "$CONFIG_PATH"; }

MODE_STRATEGY="$(yqread '.mode.strategy')"
MAX_BUMP="$(yqread '.mode.max_bump')"
INCLUDE_DEV="$(yqread '.mode.include_dev')"
MIN_SEVERITY="$(yqread '.mode.min_severity')"
ABANDONED="$(yqread '.mode.abandoned')"

PR_PREFIX="$(yqread '.pr.branch_prefix')"
PR_BASE="$(yqread '.pr.base')"
PR_TITLE="$(yqread '.pr.title')"
PR_LABELS="$(yq -r '.pr.labels | join(",")' "$CONFIG_PATH")"
PR_DRAFT="$(yqread '.pr.draft')"
PR_REVIEWERS="$(yq -r '.pr.reviewers | join(",")' "$CONFIG_PATH")"

NULL_CREATE="$(yqread '.unknown_severity.create_issue')"

SYNC_ENABLE="$(yqread '.sync.enable')"
SYNC_SOURCE="$(yqread '.sync.source_branch')"
SYNC_MODE="$(yqread '.sync.mode')"
SYNC_MSG="$(yqread '.sync.message')"

mapfile -t EXCLUDE_PACKAGES < <(yq -r '.filters.exclude_packages // [] | .[]' "$CONFIG_PATH")
mapfile -t ONLY_PACKAGES    < <(yq -r '.filters.only_packages // [] | .[]' "$CONFIG_PATH")

# Git identity from env or fallbacks
GIT_NAME="${SENTINEL_GIT_NAME:-${GITHUB_ACTOR:-composer-sentinel}}"
GIT_EMAIL="${SENTINEL_GIT_EMAIL:-${GITHUB_ACTOR:-composer-sentinel}}@users.noreply.github.com"

git config --global --add safe.directory "$GITHUB_WORKSPACE"
git config user.name  "$GIT_NAME"
git config user.email "$GIT_EMAIL"

# Guard against Renovate conflicts
/src/renovate_guard.sh "$CONFIG_PATH"

git fetch --quiet origin "$PR_BASE"
git checkout -B "$PR_BASE" "origin/$PR_BASE"

# Build audit flags
AUDIT_FLAGS=(--format=json --locked "--abandoned=${ABANDONED}")
if [ "$INCLUDE_DEV" != "true" ]; then AUDIT_FLAGS+=(--no-dev); fi
case "$MIN_SEVERITY" in
  low) ;;
  medium)   AUDIT_FLAGS+=(--ignore-severity=low) ;;
  high)     AUDIT_FLAGS+=(--ignore-severity=low --ignore-severity=medium) ;;
  critical) AUDIT_FLAGS+=(--ignore-severity=low --ignore-severity=medium --ignore-severity=high) ;;
  *)        AUDIT_FLAGS+=(--ignore-severity=low --ignore-severity=medium) ;;
esac

# First audit
set +e
composer audit "${AUDIT_FLAGS[@]}" > audit.json
set -e

# Handle unknown severity advisories
if [ "$NULL_CREATE" = "true" ]; then
  NULLS_JSON=$(jq -c '[ ((.advisories // {})[] | .[]) | select(.severity == null) | {packageName, advisoryId, title, cve, link, reportedAt} ]' audit.json)
  if [ "$NULLS_JSON" != "[]" ]; then
    echo "::warning::Composer audit returned advisories with unknown severity. Creating or updating an issue."
    /src/null_severity_issue.sh "$CONFIG_PATH" "$NULLS_JSON"
  fi
fi

# Extract vulnerable packages
mapfile -t VULN_PKGS < <(jq -r '(.advisories // {}) | keys[]?' audit.json)

# Apply filters
filter_pkg() {
  local p="$1"
  for ig in "${EXCLUDE_PACKAGES[@]:-}"; do [ "$p" = "$ig" ] && return 1; done
  if [ "${#ONLY_PACKAGES[@]}" -gt 0 ]; then
    for ok in "${ONLY_PACKAGES[@]}"; do [ "$p" = "$ok" ] && return 0; done
    return 1
  fi
  return 0
}
TO_FIX=(); for p in "${VULN_PKGS[@]:-}"; do filter_pkg "$p" && TO_FIX+=("$p"); done

if [ "${#TO_FIX[@]}" -eq 0 ]; then
  echo "No actionable packages after filtering."
  exit 0
fi

# API helpers
API="https://api.github.com/repos/${GITHUB_REPOSITORY}"
AUTH=(-H "Authorization: Bearer ${GITHUB_TOKEN}" -H "Accept: application/vnd.github+json")

# Find existing open PR whose head.ref starts with prefix
PR_JSON=$(curl -fsSL "${AUTH[@]}" "$API/pulls?state=open&per_page=100")
EXISTING=$(echo "$PR_JSON" | jq -r --arg p "$PR_PREFIX" '[.[] | select(.head.ref|startswith($p))][0]')
PR_NUM=$(echo "$EXISTING" | jq -r '.number // empty')
PR_BRANCH=$(echo "$EXISTING" | jq -r '.head.ref // empty')

# Generate unique branch if none found
if [ -z "$PR_BRANCH" ]; then
  # slug from package basenames
  pkgbases=$(printf "%s\n" "${TO_FIX[@]}" | awk -F/ '{print $NF}' | sort -u)
  slug=$(echo "$pkgbases" | tr '\n' '_' | sed 's/__*/_/g;s/_$//' | sed 's/[^a-zA-Z0-9_-]/-/g')
  slug="${slug:0:40}"
  date=$(date -u +%Y%m%d)
  hash=$(printf "%s" "${TO_FIX[*]}" | sha1sum | cut -c1-6)
  PR_BRANCH="${PR_PREFIX}${slug}_${date}_${hash}"
  git checkout -B "$PR_BRANCH" "origin/$PR_BASE"
else
  git checkout -B "$PR_BRANCH" "origin/$PR_BRANCH" || git checkout -B "$PR_BRANCH" "origin/$PR_BASE"
fi

# Optional sync from production
if [ "$SYNC_ENABLE" = "true" ]; then
  git fetch --quiet origin "$SYNC_SOURCE" || true
  if git rev-parse --verify "origin/$SYNC_SOURCE" >/dev/null 2>&1; then
    if [ "$SYNC_MODE" = "rebase" ]; then
      git rebase "origin/$SYNC_SOURCE" || { echo "::warning::Rebase failed. Keeping original history."; git rebase --abort || true; }
    else
      git merge --no-edit -m "$SYNC_MSG" "origin/$SYNC_SOURCE" || echo "::warning::Merge from $SYNC_SOURCE had conflicts. Resolve manually."
    fi
  else
    echo "::notice::Sync source branch $SYNC_SOURCE not found. Skipping sync."
  fi
fi

# Update strategies
installed_ver() {
  jq -r --arg n "$1" '[(.packages//[]),(.packages-dev//[])]|add|map(select(.name==$n)|.version)[0]//""' composer.lock | sed 's/^v//'
}

UPDATED=(); BLOCKED=()
if [ "${#TO_FIX[@]}" -gt 0 ]; then
  case "$MODE_STRATEGY" in
    lock-only|update)
      set +e
      composer update "${TO_FIX[@]}" --with-all-dependencies --no-interaction --no-plugins --no-scripts --no-progress
      set -e
      UPDATED=("${TO_FIX[@]}")
      ;;
    require|*)
      for pkg in "${TO_FIX[@]}"; do
        cur="$(installed_ver "$pkg")"; maj="${cur%%.*}"; rest="${cur#*.}"; min="${rest%%.*}"
        cands=("^${maj}.${min}")
        [ "$MAX_BUMP" != "patch" ] && cands+=("^${maj}")
        [ "$MAX_BUMP" = "major" ] && cands+=("^$((maj+1))")
        ok=0
        for c in "${cands[@]}"; do
          if composer require "$pkg:$c" -W --no-interaction --no-plugins --no-scripts --no-progress; then ok=1; UPDATED+=("$pkg"); break; fi
        done
        if [ $ok -eq 0 ]; then
          { echo "### BLOCKED $pkg"; composer prohibits "$pkg" "${cands[-1]#^}" || true; } >> .blocked.txt
          BLOCKED+=("$pkg")
        fi
      done
      ;;
  esac
fi

# Post-change audit
composer audit "${AUDIT_FLAGS[@]}" > audit_after.json || true

# Render PR body
python3 /src/render_pr.py "$CONFIG_PATH" audit.json audit_after.json ".blocked.txt" > .pr-body.md

# Commit and push if there are changes
if ! git diff --quiet; then
  git add -A
  git commit -m "chore: apply composer security updates"
  git remote set-url origin "https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git"
  git push -u origin "$PR_BRANCH"
fi

# Create or update the PR
if [ -n "$PR_NUM" ]; then
  curl -fsSL -X PATCH "${AUTH[@]}" \
    "$API/pulls/${PR_NUM}" \
    -d @<(jq -n --arg title "$PR_TITLE" --arg body "$(cat .pr-body.md)" --argjson draft $PR_DRAFT '{title:$title, body:$body, draft:$draft}')
else
  CREATE=$(jq -n --arg title "$PR_TITLE" --arg head "$PR_BRANCH" --arg base "$PR_BASE" --arg body "$(cat .pr-body.md)" --argjson draft $PR_DRAFT \
    '{title:$title, head:$head, base:$base, body:$body, draft:$draft}')
  RESP=$(curl -fsSL -X POST "${AUTH[@]}" "$API/pulls" -d "$CREATE")
  PR_NUM=$(echo "$RESP" | jq -r '.number')
  [ -n "$PR_LABELS" ] && curl -fsSL -X POST "${AUTH[@]}" "$API/issues/${PR_NUM}/labels" \
    -d @<(jq -n --arg labels "$PR_LABELS" '{labels:($labels|split(","))}')
  [ -n "$PR_REVIEWERS" ] && curl -fsSL -X POST "${AUTH[@]}" "$API/pulls/${PR_NUM}/requested_reviewers" \
    -d @<(jq -n --arg r "$PR_REVIEWERS" '{reviewers:($r|split(","))}')
fi

echo "Sentinel run completed"
```

---

## ai patch recovery

Sentinel delegates Composer patch remediation to `src/ai_patch_recovery.py` when a durable run fails after applying patches. The helper receives the failing Composer command, failure transcript, relevant policy fragments, and retry budget from `src/sentinel.sh`. The Bash orchestrator preserves the always-green guarantee by wrapping the helper in a best-effort loop: success publishes the updated lockfile; manual-needed and skipped states record guidance without failing the workflow.

### trigger and guardrails
- Sentinel only enters AI recovery after it has exhausted the deterministic remediation path and confirmed the failure originated from a Composer patch diff (legacy fixtures keep this deterministic).
- Guardrails block any adjustment that would cross a major version boundary. The helper can propose patch removal or replacement URLs but will abort with a manual follow-up recommendation if the change violates policy.
- Missing credentials or policy exclusions short-circuit the helper into the `skipped-no-key` or `skipped-policy` terminal states so operators immediately see why automation stopped.

### session lifecycle
- `src/ai_patch_recovery/models/session.py` tracks session metadata (UUID, composer command, failure signature, retries used, summary reference) and exposes helper methods for the allowed state transitions documented in `specs/003-i-need-to/data-model.md`.
- Each AI suggestion emits structured `InvestigationStep` records via `src/ai_patch_recovery/logging.py`. Steps serialize to JSON Lines at `$RUNNER_TEMP/sentinel-ai-log.jsonl`, matching `specs/003-i-need-to/contracts/ai-investigation-log.schema.json` so downstream tools can validate the log.
- `PatchAdjustmentCandidate` instances capture proposed patch replacements and composer command sequences; the orchestrator never executes commands flagged with `requires_major_change=True`.

### evidence and reporting
- `src/ai_patch_recovery/summary.py` converts the final session snapshot plus investigation steps into Markdown shaped by `contracts/action-summary-template.md`. This content flows into both `GITHUB_STEP_SUMMARY` and the durable PR via `render_pr.py`.
- The GitHub Action summary now includes a dedicated “AI Patch Recovery” section listing the session status, automated actions, evidence links, file adjustments, and log reference. The PR body template mirrors the same surface with an “AI Investigation” block that points reviewers at the summary and evidence table.
- `entrypoint.sh` exports the resolved log path so operators can download the JSONL artefact from annotations or copy it into postmortems.

### configuration expectations
- The helper requires `OPENAI_API_KEY` when calling the OpenAI Chat Completions API. Absence of the key falls back to manual guidance without retried Composer invocations.
- Sentinel never persists the API key—`OPENAI_API_KEY` is injected via GitHub Secrets at runtime or exported locally when running the container. The log file only contains derived awareness (URLs, prompts, outcomes).
- Retry behaviour honours the research decision: two exponential backoff attempts on 429/5xx responses before emitting manual follow-up messaging.

## production ↔ durable branch sync

When `pr.base` differs from `production.branch`, repositories MUST configure a scheduled GitHub Actions workflow that syncs the durable branch from production (one way). By default, the sync action performs a regular merge, which fast-forwards when possible and creates a merge commit when necessary. Teams that require a linear history can opt into strict fast-forward with `merge-strategy: ff-only`.

The template workflow (`examples/workflows/composer-sentinel-sync.yml`, copy it to `.github/workflows/composer-sentinel-sync.yml` in the consuming repository; the legacy `.github/workflows/sentinel-sync.yml` name remains supported) performs:

1. Checkout production branch with `actions/checkout`.
2. Fetch the durable branch (from `pr.base`).
3. Merge production → durable branch (fast-forward when possible). Use `ff-only` to require fast-forward.
4. Push only when the merge introduces commits.

The workflow skips automatically when the branches already match. Sentinel’s own run continues to rebase from `production.branch`, ensuring remediation applies cleanly even if the scheduled sync lags temporarily.

### Action inputs

- `policy-path`: Path to policy file. Default: `.github/composer-sentinel-settings.yml`.
- `production-branch`: Optional override for production branch.
- `merge-strategy`: `merge` (default) or `ff-only`. Controls whether the sync allows a merge commit when a fast-forward isn’t possible.

## automerge flow

`src/automerge.sh` merges the Sentinel PR and, if enabled, the self-update PR, each with its own merge policy.

```bash
#!/usr/bin/env bash
set -euo pipefail
CONFIG_PATH="$1"

yqread() { yq -r "$1" "$CONFIG_PATH"; }

# Sentinel PR settings
S_PREFIX="$(yqread '.pr.branch_prefix')"
S_METHOD="$(yqread '.merge_policy.merge_method')"
S_ALLOW="$(yqread '.merge_policy.allow_auto_merge')"

# Self-update PR settings
U_ENABLED="$(yqread '.self_update.enabled')"
U_PREFIX="$(yqread '.self_update.branch_prefix')"
U_METHOD="$(yqread '.self_update.merge_policy.merge_method')"
U_ALLOW="$(yqread '.self_update.merge_policy.allow_auto_merge')"

API="https://api.github.com/repos/${GITHUB_REPOSITORY}"
AUTH=(-H "Authorization: Bearer ${GITHUB_TOKEN}" -H "Accept: application/vnd.github+json")

merge_if_green() {
  local prefix="$1" method="$2" allow="$3" kind="$4"
  [ "$allow" != "true" ] && echo "$kind auto-merge disabled." && return 0

  PRS=$(curl -fsSL "${AUTH[@]}" "$API/pulls?state=open&per_page=100")
  PR=$(echo "$PRS" | jq -r --arg p "$prefix" '[.[] | select(.head.ref|startswith($p))][0]')
  NUM=$(echo "$PR" | jq -r '.number // empty')
  REF=$(echo "$PR" | jq -r '.head.sha // empty')
  BASE=$(echo "$PR" | jq -r '.base.ref // empty')

  [ -z "$NUM" ] && echo "No open $kind PR found." && return 0

  STATE=$(curl -fsSL "${AUTH[@]}" "$API/commits/${REF}/status" | jq -r '.state')
  echo "$kind combined status for ${REF}: ${STATE}"
  [ "$STATE" != "success" ] && echo "Checks not green for $kind. Skipping merge." && return 0

  curl -fsSL -X PUT "${AUTH[@]}" "$API/pulls/${NUM}/merge" \
    -d @<(jq -n --arg m "$method" '{merge_method:$m}') || {
      echo "$kind merge attempt failed. Branch protection or conflicts may prevent it."
      return 0
    }
  echo "Merged $kind PR #$NUM into $BASE"
}

merge_if_green "$S_PREFIX" "$S_METHOD" "$S_ALLOW" "Sentinel"
if [ "$U_ENABLED" = "true" ]; then
  merge_if_green "$U_PREFIX" "$U_METHOD" "$U_ALLOW" "Self-update"
fi
```

---

## scheduled workflows for a consumer repo

### 1) sentinel updater

`.github/workflows/composer-sentinel.yml`:

```yaml
name: composer sentinel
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

permissions:
  contents: write
  pull-requests: write
  issues: write

concurrency:
  group: composer-sentinel
  cancel-in-progress: true

jobs:
  update:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: check for security updates and create a PR
        uses: truecms/composer-sentinel/actions/sentinel@v1
        with:
          config-path: .github/composer-sentinel-settings.yml
          strict: "false"
```

### 2) auto-merge runner

`.github/workflows/composer-sentinel-automerge.yml`:

```yaml
name: composer sentinel auto-merge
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

permissions:
  contents: write
  pull-requests: write

jobs:
  merge-if-green:
    runs-on: ubuntu-latest
    steps:
      - name: auto-merge sentinel PRs if green
        uses: truecms/composer-sentinel/actions/automerge@v1
        with:
          config-path: .github/composer-sentinel-settings.yml
```

> GitHub schedules are UTC and run on the default branch. If you want a stable Melbourne time across daylight saving, add two cron expressions that cover both offsets.

---

## environment variables and secrets

- `GITHUB_TOKEN` is provided by GitHub and is enough to create and update PRs and to open issues. Events created with this token do not trigger other workflows. Use a PAT or a GitHub App token if you want pushes from the action to trigger other workflows.
- `SENTINEL_GIT_NAME` and `SENTINEL_GIT_EMAIL` are optional. If unset, the action falls back to `GITHUB_ACTOR@users.noreply.github.com`.
- Job permissions:
  ```yaml
  permissions:
    contents: write
    pull-requests: write
    issues: write
  ```

---

## publishing and versioning

Consumers can call the actions as:

```yaml
- uses: truecms/composer-sentinel/actions/sentinel@v1
- uses: truecms/composer-sentinel/actions/automerge@v1
```

Steps to publish:

1. Make the repository public with the two `action.yml` files in subfolders.
2. Tag stable releases with semantic tags, plus a moving major tag `v1` that you update on each compatible release.
3. Draft a GitHub Release and publish to the Marketplace.
4. Publish a prebuilt container image to GHCR so teams that prefer job-level containers can run it:

Action repo workflow `.github/workflows/release.yml`:

```yaml
name: release
on:
  push:
    tags:
      - 'v*.*.*'

permissions:
  contents: read
  packages: write

jobs:
  build-and-push-image:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: log in to ghcr
        uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}

      - name: build and push
        uses: docker/build-push-action@v6
        with:
          context: .
          push: true
          tags: |
            ghcr.io/truecms/composer-sentinel:${{ github.ref_name }}
            ghcr.io/truecms/composer-sentinel:latest

  move-major-tag:
    runs-on: ubuntu-latest
    needs: build-and-push-image
    steps:
      - name: update moving major tag v1
        uses: actions/github-script@v7
        with:
          script: |
            const tag = process.env.GITHUB_REF_NAME; // eg v1.2.3
            const major = tag.split('.')[0];         // v1
            await github.rest.git.updateRef({
              owner: context.repo.owner,
              repo: context.repo.repo,
              ref: `tags/${major}`.replace('refs/tags/', ''),
              sha: context.sha,
              force: true
            });
```

Consumers who prefer a job container can then write:

```yaml
jobs:
  sentinel:
    runs-on: ubuntu-latest
    container:
      image: ghcr.io/truecms/composer-sentinel:1.0.0
    steps:
      - uses: actions/checkout@v4
      - run: /entrypoint.sh sentinel .github/composer-sentinel-settings.yml false
```

### option 1 vs option 2

- **Option 1: `uses: truecms/composer-sentinel/...@v1`**  
  Pros: clean inputs, no extra YAML, easy upgrades via tags, best developer experience, works with composite tooling.  
  Cons: the container builds on the fly per run if not cached, but GitHub caches layers well in practice.

- **Option 2: run jobs in your container**  
  Pros: deterministic environment across multiple steps, good when your pipeline has additional steps that rely on the same Composer and PHP stack, faster cold start in a monorepo if many jobs reuse the same image, enables offline or network-restricted runners.  
  Cons: fewer niceties with inputs and outputs, you need to publish and maintain the image, and debugging can be trickier.  
  If you choose option 2, this repo already includes a release workflow that pushes `ghcr.io/truecms/composer-sentinel:<tag>` so teams can reference it directly.

---

## readme excerpt for the action repo

```markdown
# Composer Sentinel

Security-only Composer updates with one durable PR per repo. Scheduled. Policy driven.

Inspired by [Renovate](https://docs.renovatebot.com/). Renovate is great for general updates, but it does not strictly differentiate between security and non-security upgrades. Composer Sentinel focuses on security-only updates discovered by `composer audit` and abandoned-package signals.

## quick start

1. Add `.github/composer-sentinel-settings.yml` in the target repository by copying `examples/composer-sentinel-settings.yml` from this repo. The file is self-documented with YAML comments (the action still accepts `.github/composer-sentinel.yml` if you are migrating an existing repository).
2. Add the two example workflows:
   - `.github/workflows/composer-sentinel.yml`
   - `.github/workflows/composer-sentinel-automerge.yml`
3. Ensure job permissions include `contents: write`, `pull-requests: write`, and `issues: write`.
4. Optional: set `SENTINEL_GIT_NAME` and `SENTINEL_GIT_EMAIL` repository variables.

## renovate coexistence

If Renovate is active, set `renovate_guard.mode` to `warn` or `block`. In `block` mode, Sentinel exits cleanly to avoid conflicts. Sentinel detects Renovate via common config files, branch name prefixes like `renovate/`, or PR labels like `renovate`.

## sync with production

Enable the `sync` block to rebase or merge from your production branch into the Sentinel PR branch at each run. This keeps the security PR aligned with what is actually deployed.

## unknown severity

Sentinel escalates advisories with `severity: null`. It emits a workflow warning and creates or updates a consolidated high priority issue so a human can triage.

## tokens and CI triggers

We default to `GITHUB_TOKEN`. It can create and update PRs and issues. It does not trigger downstream workflows on push. Use a PAT or GitHub App token if you need those workflows to run as a result of Sentinel pushes.
```

---

## acceptance checklist

- One open PR only. Subsequent runs update the same PR until it merges.
- Exclude list is respected even when vulnerabilities exist.
- Update strategy can be switched between `require` and `lock-only`.
- PR body lists before and after audit state and shows blockers via `composer prohibits`.
- Auto-merge merges only when combined status is success and GitHub allows it.
- Self-update creates or updates a dedicated PR using its own prefix and auto-merge policy.
- Composer version check fails fast when Composer is older than 2.8.0.
- Advisories with `severity: null` create or update a high priority issue and emit a warning.
- Renovate guard warns or blocks as configured.
- Optional sync from a production branch is applied before updates and is visible in history.

---

## notes for the coder implementing this repo

- The Docker-based actions must implement all features described here. If any gap or ambiguous behaviour is discovered, stop and raise a clear error or TODO in code with guidance, then report it in the PR description. Do not silently skip features.
- Keep logs clear. Use `::notice`, `::warning`, and `::error` annotations to surface key decisions and problems.
- Prefer primary APIs and flags. For Composer use `--format=json`, `--locked`, `--ignore-severity`, and `--abandoned` only.
- Keep the policy schema tight. `additionalProperties: false` is deliberate.
- Write unit-like smoke tests where practical in bash or Python to validate templating and JSON parsing.
```
