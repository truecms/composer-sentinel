# Data Model: Composer Sentinel Security Automation

## Entity: SentinelRun
- **Purpose**: Represents a single execution of the `sentinel` entrypoint.
- **Fields**:
  - `run_id` (string, GitHub run identifier)
  - `timestamp` (ISO-8601)
  - `composer_version` (semver, MUST be ≥ 2.8.0)
  - `policy_hash` (SHA256 of `.github/composer-sentinel-settings.yml` or the legacy `.github/composer-sentinel.yml` when still present)
  - `advisories_resolved` (array<AdvisoryResolution>)
  - `advisories_skipped` (array<SkippedAdvisory>)
  - `unknown_severity` (array<UnknownSeverityItem>)
  - `warnings` (array<string> actionable guidance)
  - `status` (enum: `updated-pr`, `no-changes`, `blocked`, `skipped-existing-pr`)
  - `registry_auth` (RegistryCredentials reference indicating whether authenticated pull succeeded)
  - `skip_reason` (string optional; populated when `status` starts with `skipped-`)
- **Relationships**:
  - Links to `DurableSecurityPullRequest` (one-to-one per run)
  - Links to `UnknownSeverityIssue` (optional, updates existing issue)

## Entity: DurableSecurityPullRequest
- **Purpose**: The long-lived branch and PR holding security updates.
- **Fields**:
  - `branch_name` (string, prefix `deps/`)
  - `base_branch` (string, sourced from policy `pr.base` and defaulting to `production.branch`)
  - `head_sha` (git SHA)
  - `pr_number` (integer)
  - `run_history` (ordered list of SentinelRun references)
  - `detail_sections` (array<DependencyUpdateSummary>)
  - `title` (string current durable PR title)
  - `title_format_version` (semver string controlling how Sentinel composes the `sec:` title)
  - `sync_strategy` (enum: `rebase`, `merge`)
  - `status_checks_required` (array<string>)
  - `annotations` (array<Annotation>)
- **Relationships**:
  - Receives updates from `SentinelRun`
  - Consumed by `AutomergeWorkflow`

## Entity: AdvisoryResolution
- **Purpose**: Captures details for each resolved vulnerability.
- **Fields**:
  - `package` (string vendor/name)
  - `current_version` (string)
  - `target_version` (string)
  - `advisory_id` (string, GHSA or CVE)
  - `cve` (string optional; populated when Composer reports a CVE identifier distinct from `advisory_id`)
  - `advisory_url` (string URL to the upstream advisory or PSA; MUST be HTTPS when provided)
  - `reported_at` (ISO-8601 timestamp describing when the advisory was published)
  - `severity` (enum: `low`, `medium`, `high`, `critical`, `unknown`)
  - `drupal_risk` (enum: `critical`, `highly critical`, `moderately critical`, `less critical`, `not critical`; derived from Drupal advisory titles when `severity` is `unknown`)
  - `resolution_type` (enum: `update`, `policy-excluded`, `blocked`)
  - `notes` (string)
  - `release_notes_url` (string URL to upstream release notes/changelog; MUST be HTTPS when provided)
  - `source_link` (string URL to Packagist or repository compare view for the update)
  - `release_highlights` (string summary capturing key changes pulled into the PR body table)
- **Notes**: `cve`, `advisory_url`, `reported_at`, and `drupal_risk` populate the "Resolved advisories" tables in both the durable PR body and `GITHUB_STEP_SUMMARY`. Sentinel resolves `advisory_url` from Composer audit metadata and falls back to Drupal PSA pages when the upstream response omits a direct link.

## Entity: SkippedAdvisory
- **Purpose**: Tracks vulnerabilities left unresolved due to policy exclusions or blockers.
- **Fields**:
  - `package` (string)
  - `advisory_id` (string)
  - `cve` (string optional)
  - `advisory_url` (string URL to the upstream advisory)
  - `reported_at` (ISO-8601 timestamp)
  - `drupal_risk` (enum as above; derived when severity is null)
  - `reason` (enum: `policy-exclusion`, `dependency-conflict`, `unsupported-update`)
  - `justification` (string, derived from policy comments or run analysis)
- **Notes**: Each entry drives the "Policy exclusions" table, preserving advisory hyperlinks and reported timestamps for reviewer audit while keeping Drupal risk labels available when Composer omits severity data.

## Entity: UnknownSeverityItem
- **Purpose**: Details advisories with `severity: null`.
- **Fields**:
  - `package` (string)
  - `advisory_id` (string)
  - `cve` (string optional)
  - `advisory_url` (string URL to the upstream advisory)
  - `reported_at` (ISO-8601 timestamp)
  - `drupal_risk` (enum as above)
  - `introduced` (string version)
  - `recommended_fix` (string version or `manual`)
  - `issue_comment_url` (string)
  - `acknowledged_by` (optional string)
- **Notes**: Items populate both the "Manual review required" PR table and the persistent unknown-severity issue, ensuring advisory links, timestamps, and Drupal risk derivations stay in sync across reporting surfaces.

## Entity: ComposerSentinelPolicy
- **Purpose**: Configuration YAML controlling Sentinel behaviour.
- **Fields**:
  - `mode.strategy` (enum: `require`, `update`, `lock-only`)
  - `mode.max_bump` (enum: `patch`, `minor`, `major`)
  - `mode.include_dev` (bool)
  - `mode.min_severity` (enum)
  - `mode.abandoned` (enum: `ignore`, `report`, `fail`)
  - `filters.exclude_packages` (array<string>)
  - `filters.only_packages` (array<string>)
  - `pr.branch_prefix` (string)
  - `pr.base` (string durable PR base branch; defaults to `production.branch` when omitted)
  - `production.branch` (string mandatory production branch reference)
  - `production.workflow_sync` (bool requiring scheduled sync workflow when `pr.base` diverges)
  - `git.actor.username` (string GitHub login with repository write access)
  - `git.actor.email` (string email used for commits)
  - `git.actor.token_secret` (string secret name providing PAT/App token for pushes; defaults to `COMPOSER_SENTINEL_TOKEN` when omitted)
  - `merge_policy.allow_auto_merge` (bool)
  - `self_update.enabled` (bool)
  - `unknown_severity.create_issue` (bool)
  - `renovate_guard.mode` (enum: `off`, `warn`, `block`)
  - `sync.enable` (bool)
  - `sync.mode` (enum: `rebase`, `merge`)
- **Relationships**:
  - Referenced by `SentinelRun` for decisions
  - Versioned alongside `policy.schema.json`

## Entity: UnknownSeverityIssue
- **Purpose**: Consolidated GitHub issue for advisories missing severity.
- **Fields**:
  - `issue_number` (integer)
  - `title` (string)
  - `labels` (array<string> includes `security`, `priority: high`, `composer-sentinel:unknown-severity`)
  - `assignees` (array<string>)
  - `last_updated_run_id` (string)
  - `items` (array<UnknownSeverityItem>)

## Entity: AutomergeWorkflow
- **Purpose**: Scheduled workflow that merges the durable PR when safe.
- **Fields**:
  - `workflow_run_id` (string)
  - `required_checks` (array<string>)
  - `merge_method` (enum: `merge`, `squash`, `rebase`)
  - `auto_merge_enabled` (bool)
  - `result` (enum: `merged`, `skipped`, `blocked`)
- **Relationships**:
  - Depends on `DurableSecurityPullRequest`
  - Reacts to `SentinelRun` outputs
  - Merges into the policy-defined `pr.base` branch; divergence from `production.branch` requires the scheduled sync workflow to run successfully

## Entity: SelfUpdateTask
- **Purpose**: Keeps consumer workflows pinned to approved major tag.
- **Fields**:
  - `target_version` (semver tag)
  - `branch_prefix` (string `deps/update-action/`)
  - `workflow_glob` (string)
  - `merge_policy` (object mirroring policy schema)
  - `last_attempted` (timestamp)
  - `status` (enum: `not-configured`, `pending`, `updated`)

## Relationships Overview
- `SentinelRun` updates `DurableSecurityPullRequest`, `UnknownSeverityIssue`, and influences `AutomergeWorkflow` readiness.
- `ComposerSentinelPolicy` informs behaviour of all operational entities; schema updates must occur in lockstep with code.
- `SelfUpdateTask` and `AutomergeWorkflow` operate on separate branches but share the same release automation.
- `DependencyUpdateSummary` rows are generated from `AdvisoryResolution` data during each `SentinelRun` and appended to `DurableSecurityPullRequest.detail_sections` for PR body rendering via `render_pr.py` and `templates/pr_body.md.tmpl`.
- Durable PR title metadata (`DurableSecurityPullRequest.title`) is regenerated each run from `AdvisoryResolution` packages to maintain the `sec:` prefix contract without losing human edits when no updates occur.
- `RegistryCredentials` (when present) are consumed at the beginning of each `SentinelRun` to authenticate Docker pulls in both Source and Target repositories.
- `SentinelRun.status = skipped-existing-pr` indicates Sentinel detected an active durable branch + PR and short-circuited without modifying Composer artifacts.

## Entity: DependencyUpdateSummary
- **Purpose**: Represents a single table row rendered in the durable PR detailing dependency updates.
- **Fields**:
  - `package` (string vendor/name)
  - `from_version` (string)
  - `to_version` (string)
  - `advisory_ids` (array<string> of GHSA/CVE identifiers driving the update)
  - `release_notes_url` (string URL pointing to upstream release notes or changelog)
  - `source_link` (string URL to Packagist package or compare diff)
  - `release_highlights` (string summarising key changes or security notes for reviewers)

## Entity: RegistryCredentials
- **Purpose**: Captures Docker registry login inputs supplied via GitHub Actions secrets.
- **Fields**:
  - `registry` (string hostname, e.g., `ghcr.io`)
  - `username` (string; stored as secret reference in workflows)
  - `password_secret` (string name of secret/token variable; actual value never stored)
  - `authenticated` (boolean indicating whether login succeeded this run)
  - `warning` (string optional message emitted when login skipped or failed)
