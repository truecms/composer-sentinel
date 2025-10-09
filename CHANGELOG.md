# Changelog

This document tracks notable changes to Composer Sentinel. Add new entries to the top of the file and increment semantic versions starting at 1.0.0 for each completed feature or change.

## [1.0.3] - 2025-10-07

- Added AI-assisted patch recovery that retries Composer patch failures via `src/ai_patch_recovery.py`, records investigation logs in `$RUNNER_TEMP/sentinel-ai-log.jsonl`, and keeps the workflow green when automation stops.
- Surfaced AI investigation evidence in both the GitHub Actions summary and durable PR body, and documented setup for `OPENAI_API_KEY`, log inspection, and manual fallback behaviour.

## [1.0.2] - 2025-10-05

- Introduced `.github/composer-sentinel-settings.yml` as the recommended policy file, added runtime fallback for the legacy path, and automated configuration upgrade PR creation when repositories still use the old filename.

## [1.0.1] - 2025-10-05

- Logged user request to institute mandatory change log entries for every assistant action and updated
  the constitution/templates to enforce pre-PR logging requirements.

## [1.0.0] - 2025-10-03

- Established changelog with semantic version policy.
