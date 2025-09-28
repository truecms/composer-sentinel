# Quickstart: Composer Sentinel Security Automation

## Prerequisites
1. GitHub repository with Composer project and branch protection on `main` (or chosen production branch).
2. GitHub Actions permission to create and update PRs, issues, and workflow files.
3. Repository secrets/vars (optional):
   - `SENTINEL_GIT_NAME`
   - `SENTINEL_GIT_EMAIL`

## Setup Steps
1. **Install policy file**: Copy `.github/composer-sentinel.yml` template from this repo, adjust `mode`, `filters`, `branch_prefix`, and escalation metadata.
2. **Configure workflows**:
   - `.github/workflows/composer-sentinel.yml` executes `uses: truecms/composer-sentinel/actions/sentinel@v1` on schedule.
   - `.github/workflows/composer-sentinel-automerge.yml` executes `automerge` entrypoint on a staggered schedule.
   - `.github/workflows/tests.yml` runs the contract, integration, unit, and performance suites (Pytest + Bats + `.tests/perf/test_large_lockfile.sh`) on every push and pull request.
3. **Grant permissions**: Ensure workflows run with `contents: write`, `pull-requests: write`, `issues: write`.
4. **Run dry test**: Trigger the Sentinel workflow manually to populate the durable PR.
5. **Review outputs**:
   - Run `python src/render_pr.py update-pr --input <run.json> --repo owner/name --pr-number <N>` (or rely on `GITHUB_TOKEN`) to append the latest Sentinel section via the built-in retrying GitHub client.
   - Run `src/null_severity_issue.sh sync --request <unknown.json> --repo owner/name --dry-run` to confirm consolidated issue changes before dropping `--dry-run` in CI.
   - Durable PR includes run summary tables and skipped advisories with policy citations.
   - Consolidated unknown severity issue created/updated if needed.
6. **Enable self-update (optional)**: Set `self_update.enabled: true` and verify workflow glob matches consumer workflows.

> Tip: Run `.tests/perf/test_large_lockfile.sh` locally before shipping to ensure Sentinel still processes 2,000 advisories within the 10-minute SLO.

## Validation Checklist
- Durable PR branch exists with prefix `security/` and is rebased on production.
- Lockfile updates restricted to Composer security advisories or abandoned packages.
- Policy validation passes; invalid keys fail fast in logs while exiting zero.
- Logs show structured summary sections (resolved/skipped/unknown severity).
- PR body updates and issue sync succeed via the retry-aware CLI even when GitHub surfaces pagination or rate-limit warnings.
- Unknown severity issue contains current advisories and guidance.
- Auto-merge workflow merges the PR only after status checks succeed.

## Troubleshooting
- **Policy validation failures**: Logs include schema pointer path; update configuration or schema simultaneously.
- **Merge conflicts**: Sentinel logs warning and exits success; manually resolve in PR then rerun.
- **Composer version too low**: Workflow emits error annotation and aborts update with zero exit; upgrade Composer within Docker image.
- **Renovate detected**: Guard mode warn/block messaging appears; adjust policy `renovate_guard` settings.
- **GitHub rate limits**: `render_pr.py update-pr` and `null_severity_issue.sh sync` emit `::warning::` lines with the reset timestamp and retry automatically; rerun once the noted reset time passes if the update is deferred.
