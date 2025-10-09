# Quickstart: Verifying AI Patch Recovery Flow

## Prerequisites
- Repository contains a Composer project with a failing patch scenario (e.g., fixture under `fixtures/patch-failure` that references an outdated Drupal.org patch).
- `OPENAI_API_KEY` secret configured in the GitHub Actions environment used for the Sentinel workflow.
- Local environment has Docker available for running the Sentinel container.

## Steps
1. **Trigger Sentinel with the fixture**
   ```bash
   docker run --rm \
     -e GITHUB_TOKEN=dummy \
     -e OPENAI_API_KEY="$OPENAI_API_KEY" \
     -v "$PWD":/workspace \
     composer-sentinel /entrypoint.sh sentinel fixtures/patch-failure/settings.yml false
   ```
2. **Observe investigation log**
   - After the Composer failure, confirm that `$RUNNER_TEMP/sentinel-ai-log.jsonl` (or the local temp mirror printed in stdout) is created with structured entries matching `contracts/ai-investigation-log.schema.json`.
3. **Verify retry behaviour**
   - Ensure the helper attempts one Composer rerun after applying the recommended patch adjustment. If the patch was merged upstream, confirm the removal logic executes without breaching major version constraints.
4. **Check summary output**
   - Inspect the rendered Markdown summary (stdout segment or uploaded artefact) and validate it conforms to `contracts/action-summary-template.md` with evidence links populated.
5. **Non-key path**
   - Re-run the container without `OPENAI_API_KEY` and confirm the workflow exits with the existing failure report, logging that AI remediation was skipped.

## Expected Outcome
- Successful or manual-needed status is clearly reported without failing the overall workflow.
- All automated changes are traceable via the investigation log and GitHub Action summary.

## ARM Runner Rollout Checklist
1. **Enable matrix** – Add `matrix.arch: [amd64, arm64]` to Sentinel workflows with `runs-on: ${{ matrix.arch == 'arm64' && 'ubuntu-24.04-arm64' || 'ubuntu-latest' }}`.
2. **Cache keys** – Include `${{ matrix.arch }}` (or an equivalent environment variable) in Composer caches, Docker build caches, and any workflow-level caches to avoid cross-architecture reuse.
3. **Secrets parity** – Reconfirm that all required secrets (`COMPOSER_SENTINEL_TOKEN`, `SENTINEL_DOCKER_*`, optional `OPENAI_API_KEY`) are scoped to repository-level access for both runner types.
4. **Monitoring** – Watch per-architecture duration metrics in the workflow summary and ensure durable PRs show the `SENTINEL_RUNNER_ARCH` environment value.
5. **Rollback plan** – If a dependency fails on arm64, temporarily remove `arm64` from the matrix, document the failure in the Sentinel runbook, and open an issue to revisit once upstream support lands.
