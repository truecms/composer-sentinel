# Quickstart: Composer Sentinel Security Automation

## Prerequisites
*Unless stated otherwise, steps refer to the Target Repository integrating Sentinel. Separate notes call out Source Repository requirements.*
1. GitHub repository with Composer project and branch protection on `main` (or chosen production branch).
2. GitHub Actions permission to create and update PRs, issues, and workflow files.
3. Repository secrets/vars:
   - `SENTINEL_GIT_NAME`
   - `SENTINEL_GIT_EMAIL`
   - `COMPOSER_SENTINEL_TOKEN` (classic PAT or GitHub App installation token with `contents`, `pull_requests`, and `workflow` scopes)
   - `SENTINEL_DOCKER_REGISTRY`
   - `SENTINEL_DOCKER_USERNAME`
   - `SENTINEL_DOCKER_PASSWORD` (or `SENTINEL_DOCKER_TOKEN`)
4. Dedicated automation user (service account) added to the repository with write permissions; its username/email recorded for Sentinel.

## Setup Steps
1. **Install policy file**: Copy `examples/composer-sentinel-settings.yml` into `.github/composer-sentinel-settings.yml` (legacy `.github/composer-sentinel.yml` remains supported during migration), adjust `mode`, `filters`, `branch_prefix`, escalation metadata, and populate the new `production` and `git.actor` blocks:
   ```yaml
   production:
     branch: main
     workflow_sync: true

   runtime:
     php:
       version: "8.4"

   git:
     actor:
       username: service-account
       email: security-bot@example.com
       # token_secret defaults to COMPOSER_SENTINEL_TOKEN when omitted
   ```
   Ensure the referenced secret exists, the user has write access, and the chosen `production.branch` reflects the live deployment path.
2. **Configure workflows**:
   - `.github/workflows/composer-sentinel.yml` executes `uses: truecms/composer-sentinel/actions/sentinel@v1` on schedule.
   - `.github/workflows/composer-sentinel-automerge.yml` executes `automerge` entrypoint on a staggered schedule.
   - Copy `examples/workflows/composer-sentinel-sync.yml` into `.github/workflows/composer-sentinel-sync.yml`; the scheduled run on a cron to fast-forward `pr.base` from `production.branch` when `workflow_sync: true` and the branches diverge (skips automatically when already in sync). Legacy consumers using `.github/workflows/sentinel-sync.yml` continue to work.
   - `.github/workflows/tests.yml` runs the contract, integration, unit, and performance suites (Pytest + Bats + `.tests/perf/test_large_lockfile.sh`) on every push and pull request.
3. **Grant permissions**: Ensure workflows run with `contents: write`, `pull-requests: write`, `issues: write`, `workflows: write` so the supplied token can create PRs that trigger downstream pipelines.
4. **Configure Docker registry secrets (Target Repository)**: Add GitHub Actions secrets for `SENTINEL_DOCKER_REGISTRY`, `SENTINEL_DOCKER_USERNAME`, and `SENTINEL_DOCKER_PASSWORD` (or `SENTINEL_DOCKER_TOKEN`) so Sentinel authenticates before pulling images. Recommended values for GHCR: `ghcr.io`, the GitHub username or `{{ github.actor }}`, and a PAT with `read:packages` scope.
5. **Configure Docker registry secrets (Source Repository)**: Mirror the same secret names in `truecms/composer-sentinel` so CI workflows that build/publish the Sentinel image perform authenticated pushes/pulls. Store them as repository or environment secrets; never commit credentials to the repo or policy files.
6. **Run dry test**: Trigger the Sentinel workflow manually to populate the durable PR.
7. **Review outputs**:
   - Run `python src/render_pr.py update-pr --input <run.json> --repo owner/name --pr-number <N>` (or rely on `GITHUB_TOKEN`) to append the latest Sentinel section via the built-in retrying GitHub client.
   - Run `src/null_severity_issue.sh sync --request <unknown.json> --repo owner/name --dry-run` to confirm consolidated issue changes before dropping `--dry-run` in CI.
   - Durable PR includes run summary tables and skipped advisories with policy citations.
   - Dependency update detail table displays package, version delta, advisory IDs, and release notes/changelog links sourced from Packagist or repository metadata.
   - Durable PR author shows the configured service account; GitHub UI indicates the run came from a user token (workflow triggers should fire).
   - Workflow logs include `docker login` success (or a warning explaining that credentials were missing and anonymous pulls are rate limited).
   - PR title follows `sec: Updated <package> to <version>` format, listing every dependency touched during the run.
   - Consolidated unknown severity issue created/updated if needed.
   - Auto-merge behaviour honours `merge_policy.force`; even in force mode Sentinel still requires required status checks to succeed before merging.
8. **Enable self-update (optional)**: Set `self_update.enabled: true` and verify workflow glob matches consumer workflows.

> Tip: Run `.tests/perf/test_large_lockfile.sh` locally before shipping to ensure Sentinel still processes 2,000 advisories within the 10-minute SLO.

## Validation Checklist
- Durable PR branch exists with prefix `deps/` and is rebased on `production.branch`; scheduled sync workflow pushes the fast-forward when divergence occurs.
- Lockfile updates restricted to Composer security advisories or abandoned packages.
- Policy validation passes; invalid keys fail fast in logs while exiting zero.
- Logs show structured summary sections (resolved/skipped/unknown severity), note when release notes enrichment falls back to default links, confirm when the PR title already reflects the `sec:` convention, and record Docker login outcomes (success or warning about unauthenticated pulls).
- PR body updates and issue sync succeed via the retry-aware CLI even when GitHub surfaces pagination or rate-limit warnings.
- Unknown severity issue contains current advisories and guidance.
- Auto-merge workflow merges the PR only after status checks succeed; when a conflict is detected, Sentinel skips the merge and files/updates a GitHub issue with remediation details.
- Downstream CI workflows (e.g., build/test pipelines) trigger on the durable PR because Sentinel pushed with the configured author token.
- When a durable PR already exists, Sentinel logs `skipped-existing-pr` and exits early without re-running Composer; review/merge the active PR before expecting new updates. When the sync workflow flag is enabled, confirm your `.github/workflows/composer-sentinel-sync.yml` copy succeeded recently (legacy `.github/workflows/sentinel-sync.yml` copies remain valid).

## Troubleshooting
- **Policy validation failures**: Logs include schema pointer path; update configuration or schema simultaneously.
- **Merge conflicts**: Sentinel logs warning and exits success; manually resolve in PR then rerun.
- **Composer version too low**: Workflow emits error annotation and aborts update with zero exit; upgrade Composer within Docker image.
- **Renovate detected**: Guard mode warn/block messaging appears; adjust policy `renovate_guard` settings.
- **GitHub rate limits**: `render_pr.py update-pr` and `null_severity_issue.sh sync` emit `::warning::` lines with the reset timestamp and retry automatically; rerun once the noted reset time passes if the update is deferred.
