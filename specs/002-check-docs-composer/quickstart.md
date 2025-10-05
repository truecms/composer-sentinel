# Quickstart: Composer Sentinel Security Automation

## Prerequisites
- Docker installed locally (or GitHub Codespaces with Docker support).
- GitHub PAT with `repo` scope if you need to push branches from local environment.
- Composer ≥ 2.8.0 available on the host if running sentinel scripts directly.

## 1. Build the Sentinel Image Locally
```bash
# Run from repository root
DOCKER_BUILDKIT=1 docker build -t composer-sentinel:dev .
```

## 2. Dry-Run Sentinel in a Test Repository
```bash
# Assume TEST_REPO contains composer.json/composer.lock and policy YAML
GITHUB_TOKEN=<token> \
GITHUB_REPOSITORY=<owner>/<repo> \
SENTINEL_GIT_NAME="Composer Sentinel" \
SENTINEL_GIT_EMAIL="sentinel@example.com" \
docker run --rm \
  -e GITHUB_TOKEN \
  -e GITHUB_REPOSITORY \
  -e SENTINEL_GIT_NAME \
  -e SENTINEL_GIT_EMAIL \
  -v "$PWD":/workspace \
  -w /workspace composer-sentinel:dev \
  /entrypoint.sh sentinel .github/composer-sentinel-settings.yml false
```
- Inspect `audit.json`, `audit_after.json`, and `.pr-body.md` in the workspace to verify updates.
- Confirm that runtime stays under five minutes; if not, observe the consolidated issue update text in logs.

## 3. Trigger Consolidated Issue Update Scenario
```bash
# Simulate long runtime by exporting SENTINEL_FAKE_DURATION (planned instrumentation)
GITHUB_TOKEN=<token> \
GITHUB_REPOSITORY=<owner>/<repo> \
SENTINEL_FAKE_DURATION=360 \
 docker run --rm ...
```
- Ensure the workflow keeps a zero exit code but logs the actionable failure and posts to the consolidated issue.

## 4. Validate Automerge Workflow
- Open the durable PR generated above.
- Run the automerge entrypoint locally:
```bash
docker run --rm \
  -e GITHUB_TOKEN \
  -e GITHUB_REPOSITORY \
  -v "$PWD":/workspace \
  -w /workspace composer-sentinel:dev \
  /entrypoint.sh automerge .github/composer-sentinel-settings.yml
```
- Verify combined status fetch, merge attempt, and handling of protections in the logs.

## 5. Run Contract Tests (Planned)
```bash
# Shell contracts
bats tests/contract/sentinel.bats

# Python helpers
pytest tests/contract/test_render_pr.py
```
- Expect failures until implementation aligns with new contracts.

## 6. Clean Up
- Remove temporary branch created by Sentinel if running against a shared repository.
```bash
git push origin :deps/<slug>  # replace with actual branch name
```

## Troubleshooting
- **Renovate detected**: Confirm `renovate_guard.mode` and adjust to prevent blocks in shared environments.
- **Composer version mismatch**: Update base image or local Composer to ≥ 2.8.0 before rerunning.
- **Runtime breach handling**: Ensure consolidated issue title/labels are configured; check logs for posted payload.
