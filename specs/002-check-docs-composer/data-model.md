# Data Model: Composer Sentinel Security Automation

## Composer Sentinel Policy
- **Location**: `.github/composer-sentinel-settings.yml` (legacy `.github/composer-sentinel.yml` remains readable for migration windows)
- **Key Fields**:  
  - `mode.strategy` (`require|update|lock-only`) – dictates update approach.  
  - `mode.max_bump` (`patch|minor|major`) – sets version bump ceiling.  
  - `mode.include_dev` (boolean) – include `require-dev` packages in audits.  
  - `mode.min_severity` (`low|medium|high|critical`) – maps to `composer audit --ignore-severity`.  
  - `mode.abandoned` (`ignore|report|fail`) – determines abandoned package handling.  
  - `filters.exclude_packages[]` – packages Sentinel never touches.  
  - `filters.only_packages[]` – optional allow-list.  
  - `pr.*` – branch prefix, durable base branch, title, labels, draft flag, reviewers.  
  - `production.branch` – canonical production branch used for rebases.  
  - `production.workflow_sync` – boolean requiring the scheduled sync workflow (copy `examples/workflows/composer-sentinel-sync.yml` into `.github/workflows/composer-sentinel-sync.yml`; the legacy `.github/workflows/sentinel-sync.yml` name remains supported) when `pr.base` diverges.  
  - `merge_policy.*` – auto-merge enablement, method.  
  - `self_update.*` – optional workflow self-update settings.  
  - `unknown_severity.*` – consolidated issue metadata and consolidation flag.  
  - `renovate_guard.*` – mode (`off|warn|block`), detection labels, branch prefixes.  
  - `sync.*` – enable flag, source branch, mode (`rebase|merge`), commit message.  
- **Validation**: Enforced via `schemas/policy.schema.json` (JSON Schema draft 2020-12).  
- **Relationships**: Inputs to both sentinel and automerge entrypoints; drives PR metadata, issue creation, and runtime SLO behavior.

## Security Update Pull Request
- **Branch Name**: `${pr.branch_prefix}{slug}_{date}_{hash}` reused if already open.  
- **States**: `draft` (default) → `ready for review` → `merged`.  
- **Metadata**: Title, labels, reviewers derived from policy; PR body append-only sections summarizing vulnerabilities fixed, skipped, blocked, and runtime breach notes.  
- **Sync Behaviour**: Rebases/merges from `sync.source_branch` when enabled before updates.  
- **Relationships**: Receives commits from Sentinel run, references consolidated issues, linked to auto-merge workflow.

## Consolidated Unknown-Severity Issue (also used for Runtime Breach Alerts)
- **Identification**: Title, labels, assignees pulled from `unknown_severity` block.  
- **Content**: JSON payload appended with advisories lacking severity plus runtime breach entries (timestamp, duration, affected packages).  
- **State Transitions**: `open` (managed by Sentinel) → `updated` each run; optionally closed manually once human triage completes.  
- **Relationships**: Created/updated by Sentinel when advisories with `severity: null` exist or runtime exceeds five minutes; linked from PR body for audit trail.

## Audit Run Artifact
- **Source**: `composer audit --format=json` output saved as `audit.json` and `audit_after.json`.  
- **Fields**: `advisories` map keyed by package, each entry includes `advisoryId`, `title`, `cve`, `link`, `severity`, `reportedAt`.  
- **Usage**: Feeds filtering logic, PR body rendering, consolidated issue updates, and runtime SLO decision-making.  
- **Relationships**: Inputs to Python renderers and shell scripts; stored temporarily within workflow workspace.

## Runtime Breach Record
- **Trigger**: Sentinel execution duration > 5 minutes.  
- **Representation**: Structured entry appended to consolidated issue (`runtime_breach` list with fields: `timestamp`, `duration_seconds`, `packages_in_progress`, `notes`).  
- **Notification**: Mentioned in PR body runtime section and workflow logs (notice-level).  
- **Relationships**: Bound to consolidated issue and durable PR; informs maintainers of long-running audits without failing workflow.

## Auto-merge Workflow Context
- **Inputs**: Policy merge settings (`merge_policy.*`, `self_update.*`).  
- **States**: `idle` → `merge attempt` → `merged` or `deferred`.  
- **Data Elements**: Combined status from `/commits/{sha}/status`, PR reference, merge method, policy-driven durable base branch.  
- **Relationships**: Consumes security PR metadata; may open GitHub notifications on merge success or deferral.
