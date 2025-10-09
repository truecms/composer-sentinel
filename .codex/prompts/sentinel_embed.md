---
description: Automate embedding Composer Sentinel into another repository using supplied directory and branch arguments.
---

Arguments (in order; fill when invoking the prompt):
1. `destination_dir`
2. `production_branch`
3. `base_branch`

User input (command arguments):

$ARGUMENTS

Instructions:

1. Parse the arguments in order and validate that all three values are provided:
   - `destination_dir` ← first argument value
   - `production_branch` ← second argument value
   - `base_branch` ← third argument value
   If any argument is missing, stop and ask the user to supply it.

2. Inspect the target repository at `destination_dir`:
   - Confirm the `.github` directory exists (create it if absent, matching repo conventions).
   - Note any existing Sentinel-related files to avoid overwriting unintentionally.

3. Copy the Composer Sentinel assets from this repository into the destination:
  - `.github/composer-sentinel-settings.yml`
  - `.github/workflows/composer-sentinel.yml`
  - `.github/workflows/composer-sentinel-automerge.yml`
  - `.github/workflows/composer-sentinel-sync.yml`
  Adjust paths if the destination structures differ.

4. Prefer ARM-backed runners when editing the copied workflows:
   - Introduce a `matrix.arch: [amd64, arm64]` strategy for Sentinel jobs with `runs-on: ${{ matrix.arch == 'arm64' && 'ubuntu-24.04-arm64' || 'ubuntu-latest' }}`.
   - Include `${{ matrix.arch }}` in cache keys and expose `SENTINEL_RUNNER_ARCH` through `env` so durable PRs highlight the executing architecture.
   - If a repository cannot adopt arm64 immediately, leave a comment noting the follow-up and default temporarily to amd64-only.

5. Update the copied files to match the destination context:
   - Set `production.branch` in the policy to `production_branch`.
   - Set `pr.base` in the policy to `base_branch`.
   - Keep existing branch prefixes unless the destination dictates otherwise.
   - Ensure workflow checkout steps reference the correct branches and tokens.

6. Determine the runtime PHP version:
   - Read `composer.json` in `destination_dir` and extract `config.platform.php` if present.
   - If missing, default to `8.3.19`.
   - Write the determined version to `runtime.php.version` in the policy.

7. Preserve secrets placeholders:
   - Workflows must continue to reference `COMPOSER_SENTINEL_TOKEN`, `SENTINEL_DOCKER_REGISTRY`, `SENTINEL_DOCKER_USERNAME`, and either `SENTINEL_DOCKER_PASSWORD` or `SENTINEL_DOCKER_TOKEN` (include both if they exist).

8. Summarize the work:
   - List the files placed or updated within `destination_dir`.
   - Mention the PHP runtime version set.
   - State that repository conventions were respected and no extra docs were created.

9. Explicitly call out the environment variables the executing user must configure:
   - `COMPOSER_SENTINEL_TOKEN`
   - `SENTINEL_DOCKER_REGISTRY`
   - `SENTINEL_DOCKER_USERNAME`
   - `SENTINEL_DOCKER_PASSWORD` **or** `SENTINEL_DOCKER_TOKEN`

10. Provide next steps to activate Composer Sentinel (e.g., trigger workflows, verify durable PR) without expanding into new documentation.

Output requirements:
- Maintain concise, professional tone.
- Use bullet lists where helpful for readability.
- Ensure instructions reference absolute paths when describing file operations.
