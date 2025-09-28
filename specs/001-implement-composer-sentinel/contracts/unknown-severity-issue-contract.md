# Contract: Unknown Severity Escalation Issue

## Purpose
Ensure Composer Sentinel consolidates advisories lacking severity into a maintained GitHub issue aligned with constitution principles inside the Target Repository (consumer).

## Issue Metadata
- **Title**: `composer-sentinel: advisories with unknown severity - <Replace with Package Name>`
- **Labels**: `security`, `priority: high`, `composer-sentinel:unknown-severity`
- **Assignees**: Configurable array from policy; default empty
- **State**: MUST remain open while unresolved items exist

## Issue Body Template (append-only)
```
## Sentinel Run {{ run_id }} ({{ timestamp }})
- Packages: {{ package_list }}
- Action: {{ action_link }}
- Durable PR: {{ pr_link }}
- Required Owner: {{ owner_or_todo }}

| Package | Advisory | Current | Recommended | Notes |
|---------|----------|---------|-------------|-------|
| {{ package }} | {{ advisory_id }} | {{ version }} | {{ suggested_fix }} | {{ guidance }} |
```

## Update Rules
1. Sentinel MUST upsert issue comment or body section per run instead of overwriting prior entries.
2. When consolidated list becomes empty, Sentinel MUST close the issue with summary comment.
3. Action logs MUST include issue URL and the count of outstanding advisories.
4. Policy changes to `unknown_severity` section MUST update this contract and templates/pr_body.md.tmpl in the same change set.

## Validation
- Action test suite MUST assert issue body contains section with latest run_id and timestamp.
- Integration test MUST verify labels persist after updates.
- Failure to create/update issue MUST surface `::warning::` with remediation steps while exiting zero.
