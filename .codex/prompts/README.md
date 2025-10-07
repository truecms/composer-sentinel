# Codex Prompts

This directory holds reusable Codex CLI prompt templates (Markdown `.md` files).

## sentinel_embed
- **Purpose**: Guide the automation of embedding Composer Sentinel into another repository and remind the operator which environment variables to configure.
- **Args** (provide in order when invoking `/sentinel_embed`):
  1. `destination_dir` – Path to the target repository.
  2. `production_branch` – Production branch in the target repository.
  3. `base_branch` – Base branch used for the durable Composer Sentinel pull request.
- **Output**: Includes a summary, next steps, and an explicit list of required environment variables (`COMPOSER_SENTINEL_TOKEN`, `SENTINEL_DOCKER_REGISTRY`, `SENTINEL_DOCKER_USERNAME`, plus `SENTINEL_DOCKER_PASSWORD` or `SENTINEL_DOCKER_TOKEN`).

Invoke with `/sentinel_embed` to preload these arguments and streamline setup tasks.
