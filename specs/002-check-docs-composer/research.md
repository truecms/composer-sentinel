# Research Log: Composer Sentinel Security Automation

## Decision 1: Runtime SLO Enforcement Channel
- **Decision**: Treat runs exceeding five minutes as actionable failures by updating the consolidated unknown-severity GitHub issue while keeping the workflow green.  
- **Rationale**: Aligns with spec clarification and constitution principle IV (Always-Green Automation); leverages existing issue workflow for human follow-up without breaking schedules.  
- **Alternatives Considered**:  
  - Fail the GitHub Action step (rejected; violates "always green" requirement).  
  - Emit warning logs only (rejected; lacks auditable trail).

## Decision 2: GitHub REST Coverage for Sentinel Operations
- **Decision**: Use GitHub REST v3 endpoints (`/repos/{owner}/{repo}/pulls`, `/issues`, `/commits/{sha}/status`) with `application/vnd.github+json` headers and the workflow-provided token.  
- **Rationale**: Matches existing design in `docs/composer-sentinel-spec-v3.md`; ensures consistent authentication and rate handling on GitHub-hosted runners.  
- **Alternatives Considered**:  
  - GraphQL API (rejected; higher complexity for minimal benefit).  
  - GitHub CLI invocation (rejected; adds dependency, less controllable in automation).

## Decision 3: Toolchain Availability on Runners
- **Decision**: Continue relying on Composer 2 base image bundled with PHP, installing `git`, `curl`, `jq`, `yq`, and `python3` as described in the Dockerfile; pin `jsonschema==4.*` via pip.  
- **Rationale**: Already validated in v3 spec; ensures compatibility with both alpine and debian-based layers.  
- **Alternatives Considered**:  
  - Break out into two images (rejected; adds maintenance overhead).  
  - Replace `yq` binary install with pip module (rejected; slower and inconsistent across OS).

## Decision 4: Observability Artifacts
- **Decision**: Maintain append-only PR body sections rendered by `render_pr.py`, add runtime breach summary paragraph, and ensure consolidated issue includes timestamps of breaches.  
- **Rationale**: Satisfies constitution principle V (Auditable Observability) and spec guidance for durable PR/issue telemetry.  
- **Alternatives Considered**:  
  - Overwriting PR body each run (rejected; loses historical context).  
  - Logging only to stdout (rejected; harder for reviewers to audit later).

## Decision 5: Testing Approach
- **Decision**: Use Bats for shell script contract tests and pytest for Python helpers, executing within the Docker image to match production environment.  
- **Rationale**: Provides fast feedback and parity with runtime; accommodates both shell and Python components.  
- **Alternatives Considered**:  
  - Bash unit tests via shunit2 (rejected; less adopted, adds dependency).  
  - Python-only integration tests (rejected; would not exercise shell dispatching fully).

## Decision 6: Reference Sources
- **Primary Reference**: `docs/composer-sentinel-spec-v3.md` (implementation blueprint).  
- **Secondary Reference**: `.specify/memory/constitution.md` (principles) and clarified runtime handling in `specs/002-check-docs-composer/spec.md`.
