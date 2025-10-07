# Data Model: Sentinel AI Patch Recovery

## AI Patch Investigation Session
- **Description**: Runtime container for a single AI-assisted remediation attempt.
- **Fields**:
  - `session_id` (UUID v4) — generated when Sentinel hands control to the AI helper.
  - `composer_command` (string) — failing Composer command string.
  - `failure_signature` (string) — hashed message digest of stderr to aid deduplication.
  - `policy_context` (object) — subset of Sentinel policy relevant to the failure (project type, allowed repositories, version constraints).
  - `status` (enum: `pending`, `retried-success`, `manual-needed`, `skipped-no-key`, `skipped-policy`).
  - `retries_used` (integer, 0-2) — number of AI-triggered retries performed.
  - `created_at` (ISO 8601 timestamp, UTC).
  - `completed_at` (ISO 8601 timestamp, nullable) — present when the session exits.
  - `summary_reference` (string) — path to the GitHub Actions summary artefact entry for this session.
- **Relationships**:
  - 1-to-many with `InvestigationStep` ordered by `timestamp`.
  - 0..1-to-1 with `PatchAdjustmentCandidate` when the AI proposes an edit.

## InvestigationStep
- **Description**: Atomic log entry recorded in the JSONL investigation log.
- **Fields**:
  - `session_id` (UUID v4) — foreign key to AI Patch Investigation Session.
  - `timestamp` (ISO 8601, UTC).
  - `action` (enum: `collect-context`, `search`, `fetch-url`, `evaluate-patch`, `apply-change`, `retry-composer`, `abort`, `rate-limit`, `summary`).
  - `input_excerpt` (string) — truncated snippet of the prompt data relevant to the action.
  - `outcome` (enum: `success`, `warning`, `error`).
  - `details` (string) — human-readable explanation limited to 512 chars.
  - `sources` (array[string]) — URLs or references consulted (empty allowed).
  - `file_changes` (array[object]) — each with `path`, `change_type` (`modify`, `delete`), `description`.
  - `error_code` (string, nullable) — e.g., `OPENAI_RATE_LIMIT`, `PATCH_UNSAFE`.

## PatchAdjustmentCandidate
- **Description**: Proposal to modify Composer patches prior to retry.
- **Fields**:
  - `session_id` (UUID v4) — link to owning session.
  - `original_patch_url` (string).
  - `replacement_patch_url` (string, nullable) — absent when removal recommended.
  - `requires_major_change` (boolean) — true when adjustment would breach major version guardrails. Drives decision to halt or proceed.
  - `verification_notes` (string) — justification returned by AI assistant.
  - `composer_commands` (array[string]) — commands the helper will run (e.g., `composer remove`, retry command).

## ActionSummarySnapshot
- **Description**: Captures the content rendered into the GitHub Actions Summary tab.
- **Fields**:
  - `session_id` (UUID v4).
  - `ai_used` (boolean).
  - `retry_result` (enum: `succeeded`, `failed`, `skipped`).
  - `findings` (array[string]) — bullet list of discoveries.
  - `links` (array[string]) — subset of `sources` curated for humans.
  - `manual_follow_up` (array[string]) — actionable next steps when automation stops.
  - `log_excerpt` (string) — pointer to key segments or appended Markdown snippet.
- **Relationships**:
  - 1-to-1 with AI Patch Investigation Session via `session_id`.

## State Transitions
1. `pending` → `retried-success` when the Composer rerun exits 0.
2. `pending` → `manual-needed` when retries exhausted or change deemed unsafe.
3. `pending` → `skipped-no-key` when `OPENAI_API_KEY` absent.
4. `pending` → `skipped-policy` when policy disallows AI usage for the failure type.
5. Terminal states keep historical data for observability; no backwards transitions.

