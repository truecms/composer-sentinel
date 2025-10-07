"""GitHub Action summary rendering."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, List, Mapping, Sequence


PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent.parent
SPEC_ROOT = REPO_ROOT / "specs" / "003-i-need-to"

SUMMARY_TEMPLATE_PATH = SPEC_ROOT / "contracts" / "action-summary-template.md"


def render_action_summary(
    session: Mapping[str, object],
    snapshot: Mapping[str, object],
    investigation_steps: Iterable[Mapping[str, object]],
    log_path: Path,
) -> str:
    """Render the GitHub Action summary Markdown."""

    status_key = str(session.get("status", "unknown"))
    status_label = _human_status(status_key)

    manual_follow_up = list(snapshot.get("manual_follow_up") or [])
    if status_key == "manual-needed" and not manual_follow_up:
        raise ValueError("Manual follow-up guidance is required for manual-needed status")

    findings = list(snapshot.get("findings") or [])
    links = list(snapshot.get("links") or [])
    steps = list(investigation_steps)

    lines: List[str] = []
    lines.append(f"## AI Patch Recovery: {status_label}")
    lines.append("")

    lines.append("### Run Context")
    lines.extend(
        [
            f"- Composer Command: `{session.get('composer_command', '')}`",
            f"- Failure Signature: `{session.get('failure_signature', '')}`",
            f"- Session ID: `{session.get('session_id', '')}`",
            f"- Retries Used: {session.get('retries_used', 0)}",
            f"- AI Assistant Used: {'Yes' if snapshot.get('ai_used', True) else 'No'}",
        ]
    )
    lines.append("")

    lines.append("### Automated Actions")
    if findings:
        lines.extend(f"- {item}" for item in findings)
    else:
        lines.append("None")
    lines.append("")

    lines.append("### Evidence Links")
    evidence_rows = _build_evidence_rows(links, steps)
    if evidence_rows:
        lines.append("| Source | Purpose |")
        lines.append("|--------|---------|")
        lines.extend(f"| {source} | {purpose} |" for source, purpose in evidence_rows)
    else:
        lines.append("None")
    lines.append("")

    lines.append("### File Adjustments")
    file_rows = _build_file_adjustment_rows(steps)
    if file_rows:
        lines.append("| Path | Change | Reason |")
        lines.append("|------|--------|--------|")
        lines.extend(f"| {path} | {change} | {reason} |" for path, change, reason in file_rows)
    else:
        lines.append("None")
    lines.append("")

    lines.append("### Follow-up Guidance")
    if manual_follow_up:
        lines.extend(f"- {item}" for item in manual_follow_up)
    else:
        lines.append("None")
    lines.append("")

    lines.append("### Log Reference")
    lines.append(f"- Log file: `{log_path}`")
    lines.append("")

    return "\n".join(lines).strip() + "\n"


def _human_status(status: str) -> str:
    mapping = {
        "retried-success": "Success",
        "manual-needed": "Manual Follow-up Needed",
        "skipped-no-key": "Skipped (No API Key)",
        "skipped-policy": "Skipped (Policy Guardrail)",
    }
    if status in mapping:
        return mapping[status]
    return status.replace("-", " ").title()


def _build_evidence_rows(
    links: Sequence[object],
    steps: Sequence[Mapping[str, object]],
) -> List[tuple[str, str]]:
    rows: List[tuple[str, str]] = []

    for link in links:
        if isinstance(link, Mapping):
            url = str(link.get("url", ""))
            purpose = str(link.get("purpose", "Evidence reference"))
        else:
            url = str(link)
            purpose = "Evidence reference"
        if url:
            rows.append((url, purpose))

    if not rows:
        # Fallback: derive from investigation step sources if snapshot omitted links.
        for step in steps:
            for source in step.get("sources", []):
                url = str(source)
                if url:
                    rows.append((url, "Referenced in investigation step"))

    # Deduplicate while preserving order.
    seen = set()
    unique_rows: List[tuple[str, str]] = []
    for row in rows:
        if row not in seen:
            seen.add(row)
            unique_rows.append(row)
    return unique_rows


def _build_file_adjustment_rows(
    steps: Sequence[Mapping[str, object]],
) -> List[tuple[str, str, str]]:
    rows: List[tuple[str, str, str]] = []
    for step in steps:
        for change in step.get("file_changes", []) or []:
            path = str(change.get("path", ""))
            change_type = str(change.get("change_type", ""))
            description = str(change.get("description", "") or change.get("details", ""))
            if path:
                rows.append((path, change_type or "modify", description or ""))
    # Deduplicate while preserving order.
    seen = set()
    unique_rows: List[tuple[str, str, str]] = []
    for row in rows:
        if row not in seen:
            seen.add(row)
            unique_rows.append(row)
    return unique_rows

    raise NotImplementedError("Summary rendering will be implemented in T021")
