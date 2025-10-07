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
