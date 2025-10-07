# Research: Sentinel AI Patch Recovery

## Decision 1: Orchestrate AI recovery via dedicated Python helper invoked from sentinel.sh
- **Decision**: Add a new Python entrypoint (`src/ai_patch_recovery.py`) that sentinel.sh calls when a Composer patch failure is detected, passing the failing command, logs, and policy metadata.
- **Rationale**: Python already powers existing orchestration scripts (`render_pr.py`, `validate_policy.py`) and offers mature HTTP/client libraries for OpenAI plus easier JSON handling for structured evidence logs.
- **Alternatives considered**: Extending the Bash workflow directly was rejected due to brittle string parsing and limited JSON manipulation; embedding the logic inside the Docker image as a Node script would introduce a new runtime.

## Decision 2: Persist investigation log as JSON Lines in `$RUNNER_TEMP/sentinel-ai-log.jsonl`
- **Decision**: Each AI interaction appends a JSON record (timestamp, action, outcome, sources, file_changes) to a temp-file path referenced by both the assistant and human reviewers.
- **Rationale**: JSONL supports streaming writes without locking and can be tailed within GitHub Actions; the format aligns with structured observability in the constitution.
- **Alternatives considered**: Writing to `$GITHUB_STEP_SUMMARY` only was insufficient because the AI assistant needs random access to the log while reasoning; storing logs inside the repository workspace would risk polluting the git status.

## Decision 3: Compose the AI prompt as multi-section instructions with explicit allowances
- **Decision**: Prompt sections include: Context, Failure transcript, Allowed actions (any Composer adjustments respecting major-version guardrails), Prohibited actions (no credential exposure, no ignoring policy), Evidence expectations (record sources), and Output schema for recommendations.
- **Rationale**: Structured prompts reduce hallucinations and ensure the AI produces machine-parseable responses; enumerating permissions enforces constitutional constraints.
- **Alternatives considered**: Free-form conversational prompting risks ambiguous outputs and violates the need for auditable observability.

## Decision 4: Retry handling for OpenAI rate limits uses capped exponential backoff (2 attempts)
- **Decision**: On HTTP 429/5xx errors, sleep for `2^attempt` seconds (2s then 4s), retry twice, and fall back to manual guidance if still failing.
- **Rationale**: Aligns with FR-012 and avoids long-running loops; the fallback keeps workflows green per the constitution.
- **Alternatives considered**: Unlimited retries could exceed GitHub Actions timeouts, while zero retries would produce avoidable manual work during transient outages.

## Decision 5: Patch removal runs through Composer's built-in patch handling helpers
- **Decision**: Use `composer remove` for the failing package patch entry when upstream merge is confirmed, then re-run the triggering Composer command once; re-roll composer.lock via the same command to avoid manual edits.
- **Rationale**: Leveraging Composer ensures dependency resolution stays consistent and avoids manual JSON editing errors.
- **Alternatives considered**: Editing composer.json manually risks schema mistakes; running `composer update` broadly could trigger unintended upgrades.

## Decision 6: Change log bump defaults to `1.0.3`
- **Decision**: Plan to add a new `1.0.3` entry summarizing the AI-assisted recovery capability once implementation completes, updating the changelog top entry.
- **Rationale**: Constitution mandates sequential semantic versions and current top entry is `1.0.2` dated 2025-10-05.
- **Alternatives considered**: A minor bump was deemed unnecessary because the feature extends existing behavior without breaking contracts.

