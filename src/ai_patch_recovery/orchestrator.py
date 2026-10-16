"""CLI orchestration for Sentinel's AI patch recovery helper."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, MutableMapping, Optional, Sequence
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sentinel_proc import run_command  # type: ignore  # noqa: E402

from .client import OpenAIClient
from .composer import GuardrailViolation, build_composer_command_sequence
from .logging import append_log_entry, resolve_log_path
from .models.candidate import PatchAdjustmentCandidate
from .models.session import (
    AIPatchInvestigationSession,
    SessionStatus,
)
from .prompt import build_prompt_messages
from .summary import render_action_summary

try:
    from security import composer_env as _composer_env  # type: ignore
except ImportError:  # pragma: no cover - src/ not on sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from security import composer_env as _composer_env  # type: ignore


DEFAULT_FAILURE_SNIPPET = "Composer patch failure detected"


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parse command-line arguments for the orchestrator."""

    parser = argparse.ArgumentParser(description="Sentinel AI patch recovery helper")
    parser.add_argument(
        "--workspace",
        type=Path,
        required=True,
        help="Path to the Composer project workspace that experienced a patch failure.",
    )
    parser.add_argument(
        "--composer-command",
        required=True,
        help="Composer command string that originally failed (e.g. 'composer install').",
    )
    parser.add_argument(
        "--failure-signature",
        required=True,
        help="Stable hash or identifier for the failure to aid deduplication.",
    )
    parser.add_argument(
        "--session-id",
        required=True,
        help="UUID identifying this AI investigation session (UUIDv4 recommended).",
    )
    parser.add_argument(
        "--failure-log-path",
        type=Path,
        help="Optional path to a file containing the Composer stderr transcript for prompt context.",
    )
    parser.add_argument(
        "--failure-snippet",
        help="Optional inline snippet describing the Composer failure (used when no log path supplied).",
    )
    parser.add_argument(
        "--policy-context",
        help="JSON object describing Sentinel policy context for this run.",
    )
    parser.add_argument(
        "--policy-context-file",
        type=Path,
        help="Path to a JSON file containing additional policy context.",
    )
    parser.add_argument(
        "--allow-major",
        action="store_true",
        help="Permit major-version composer updates when policy allows (default: disabled).",
    )
    parser.add_argument(
        "--openai-model",
        help="Override the default OpenAI model identifier.",
    )
    parser.add_argument(
        "--openai-organization",
        help="Override the OpenAI organisation identifier.",
    )
    parser.add_argument(
        "--openai-base-url",
        help="Override the OpenAI base URL (for proxies or Azure-compatible endpoints).",
    )
    parser.add_argument(
        "--dry-run-response",
        type=Path,
        help="Path to a JSON response file used to bypass live OpenAI calls.",
    )

    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Entry point for CLI execution; returns an exit status integer."""

    args = parse_args(argv)

    try:
        session_uuid = UUID(args.session_id)
    except ValueError as exc:  # pragma: no cover - guarded by argparse tests
        raise SystemExit(f"Invalid session UUID provided: {args.session_id}") from exc

    workspace = args.workspace.resolve()
    if not workspace.exists():
        raise SystemExit(f"Workspace does not exist: {workspace}")

    policy_context = _load_policy_context(args)

    session = AIPatchInvestigationSession(
        session_id=session_uuid,
        composer_command=args.composer_command,
        failure_signature=args.failure_signature,
        policy_context=policy_context,
        status=SessionStatus.PENDING,
        retries_used=0,
        created_at=datetime.now(timezone.utc),
        completed_at=None,
        summary_reference=None,
    )

    summary_path = _resolve_summary_destination()

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        _handle_missing_api_key(session, summary_path)
        return 0

    failure_transcript = _load_failure_transcript(args)
    log_path = resolve_log_path()

    log_entries: List[Dict[str, Any]] = []

    _record_log_entry(
        log_entries,
        session_id=str(session.session_id),
        action="collect-context",
        outcome="success",
        details="Captured Composer failure context for AI investigation.",
        sources=[],
        file_changes=[],
    )

    messages = build_prompt_messages(
        session=session,
        failure_transcript=failure_transcript,
        investigation_log_path=log_path,
    )

    client = OpenAIClient(
        api_key=api_key,
        model=args.openai_model,
        organization=args.openai_organization,
        base_url=args.openai_base_url,
        dry_run_path=args.dry_run_response,
    )

    try:
        response_payload = client.create_chat_completion(
            session_id=str(session.session_id),
            messages=messages,
        )
    except Exception as exc:  # pragma: no cover - defensive, exercised in integration fallback
        _record_log_entry(
            log_entries,
            session_id=str(session.session_id),
            action="abort",
            outcome="error",
            details=f"OpenAI call failed: {exc}",
            sources=[],
            file_changes=[],
            error_code="OPENAI_ERROR",
        )
        _finalise_manual_summary(
            session=session,
            summary_path=summary_path,
            log_entries=log_entries,
            log_path=log_path,
            manual_notes=[
                "AI assistant encountered an unexpected error. Review workflow logs for details.",
            ],
        )
        return 0

    try:
        summary_data, candidate = _interpret_ai_response(
            response_payload,
            session=session,
        )
    except ValueError as exc:
        _record_log_entry(
            log_entries,
            session_id=str(session.session_id),
            action="abort",
            outcome="error",
            details=str(exc),
            sources=[],
            file_changes=[],
            error_code="AI_RESPONSE_INVALID",
        )
        _finalise_manual_summary(
            session=session,
            summary_path=summary_path,
            log_entries=log_entries,
            log_path=log_path,
            manual_notes=[
                "AI response was invalid. Please investigate manually.",
            ],
        )
        return 0

    if candidate is None:
        _finalise_manual_summary(
            session=session,
            summary_path=summary_path,
            log_entries=log_entries,
            log_path=log_path,
            manual_notes=summary_data.get("manual_follow_up") or [
                "AI assistant did not provide an actionable candidate."
            ],
            summary_override=summary_data,
        )
        return 0

    allow_major = bool(session.policy_context.get("allow_major", False))

    if candidate.requires_major_change and not allow_major:
        _record_log_entry(
            log_entries,
            session_id=str(session.session_id),
            action="apply-change",
            outcome="warning",
            details="Automation halted due to major-version guardrail.",
            sources=_normalise_sources(summary_data.get("links")),
            file_changes=[],
            error_code="POLICY_GUARDRAIL",
        )
        _finalise_manual_summary(
            session=session,
            summary_path=summary_path,
            log_entries=log_entries,
            log_path=log_path,
            manual_notes=summary_data.get("manual_follow_up")
            or [
                "Proposed remediation requires a major-version change; manual follow-up needed.",
            ],
            summary_override=summary_data,
        )
        return 0

    try:
        file_changes = _apply_patch_adjustment(workspace, candidate)
    except FileNotFoundError as exc:
        _record_log_entry(
            log_entries,
            session_id=str(session.session_id),
            action="apply-change",
            outcome="error",
            details=str(exc),
            sources=_normalise_sources(summary_data.get("links")),
            file_changes=[],
            error_code="PATCH_NOT_FOUND",
        )
        _finalise_manual_summary(
            session=session,
            summary_path=summary_path,
            log_entries=log_entries,
            log_path=log_path,
            manual_notes=[
                "AI suggested a patch change that could not be located in composer.json.",
            ],
            summary_override=summary_data,
        )
        return 0

    if file_changes:
        _record_log_entry(
            log_entries,
            session_id=str(session.session_id),
            action="apply-change",
            outcome="success",
            details=candidate.verification_notes or "Composer patch adjustments applied.",
            sources=_normalise_sources(summary_data.get("links")),
            file_changes=file_changes,
        )

    try:
        commands = build_composer_command_sequence(
            original_command=session.composer_command,
            candidate=candidate,
            allow_major=allow_major,
        )
    except GuardrailViolation as exc:
        _record_log_entry(
            log_entries,
            session_id=str(session.session_id),
            action="apply-change",
            outcome="warning",
            details=str(exc),
            sources=[],
            file_changes=file_changes,
            error_code="POLICY_GUARDRAIL",
        )
        _finalise_manual_summary(
            session=session,
            summary_path=summary_path,
            log_entries=log_entries,
            log_path=log_path,
            manual_notes=summary_data.get("manual_follow_up")
            or [
                "Recommended change violated policy guardrails. Review manually.",
            ],
            summary_override=summary_data,
        )
        return 0

    commands = _deduplicate_preserve_order(commands)

    rerun_success = True
    for command in commands:
        rerun_success = _run_composer_command(
            command=command,
            workspace=workspace,
            session=session,
            log_entries=log_entries,
        )
        if not rerun_success:
            break

    if rerun_success:
        session.mark_retried_success(
            retries_used=len(commands),
            completed_at=datetime.now(timezone.utc),
        )
    else:
        _finalise_manual_summary(
            session=session,
            summary_path=summary_path,
            log_entries=log_entries,
            log_path=log_path,
            manual_notes=summary_data.get("manual_follow_up")
            or [
                "Composer retry failed after AI adjustments. Review log file for details.",
            ],
            summary_override=summary_data,
        )
        return 0

    _record_log_entry(
        log_entries,
        session_id=str(session.session_id),
        action="summary",
        outcome="success",
        details="Rendered GitHub Action summary for AI-assisted retry.",
        sources=[],
        file_changes=[],
    )

    session.summary_reference = str(summary_path) if summary_path else None

    snapshot = {
        "session_id": str(session.session_id),
        "ai_used": True,
        "retry_result": "succeeded",
        "findings": summary_data.get("findings") or [],
        "links": summary_data.get("links") or [],
        "manual_follow_up": summary_data.get("manual_follow_up") or [],
        "log_excerpt": None,
    }

    session_payload = session.to_dict()
    summary_markdown = render_action_summary(
        session=session_payload,
        snapshot=snapshot,
        investigation_steps=log_entries,
        log_path=log_path,
    )

    _write_summary(summary_path, summary_markdown)
    _emit_stdout("AI patch recovery completed successfully.")
    return 0


def _load_policy_context(args: argparse.Namespace) -> Dict[str, Any]:
    context: Dict[str, Any] = {}

    if args.policy_context:
        try:
            context.update(json.loads(args.policy_context))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"Invalid JSON supplied to --policy-context: {exc}") from exc

    if args.policy_context_file:
        if not args.policy_context_file.exists():
            raise SystemExit(f"Policy context file not found: {args.policy_context_file}")
        try:
            payload = json.loads(args.policy_context_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SystemExit(
                f"Policy context file does not contain valid JSON: {args.policy_context_file}"
            ) from exc
        context.update(payload)

    context.setdefault("allow_major", bool(args.allow_major))
    return context


def _load_failure_transcript(args: argparse.Namespace) -> str:
    if args.failure_log_path:
        if not args.failure_log_path.exists():
            raise SystemExit(f"Failure log path not found: {args.failure_log_path}")
        return args.failure_log_path.read_text(encoding="utf-8")

    if args.failure_snippet:
        return args.failure_snippet

    return f"{DEFAULT_FAILURE_SNIPPET}: {args.failure_signature}"


def _handle_missing_api_key(
    session: AIPatchInvestigationSession,
    summary_path: Optional[Path],
) -> None:
    session.mark_skipped_no_key(completed_at=datetime.now(timezone.utc))

    snapshot = {
        "session_id": str(session.session_id),
        "ai_used": False,
        "retry_result": "skipped",
        "findings": ["AI assistant skipped because OPENAI_API_KEY is not configured."],
        "links": [],
        "manual_follow_up": ["Provide OPENAI_API_KEY secret to enable AI remediation."],
        "log_excerpt": None,
    }

    session_payload = session.to_dict()
    log_path = resolve_log_path()
    summary_markdown = render_action_summary(
        session=session_payload,
        snapshot=snapshot,
        investigation_steps=[],
        log_path=log_path,
    )

    _write_summary(summary_path, summary_markdown)
    _emit_stdout("Skipping AI patch recovery; OPENAI_API_KEY is not set.")


def _record_log_entry(
    log_entries: List[Dict[str, Any]],
    *,
    session_id: str,
    action: str,
    outcome: str,
    details: str,
    sources: Iterable[Any],
    file_changes: Iterable[Mapping[str, Any]],
    error_code: Optional[str] = None,
) -> None:
    timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry: MutableMapping[str, Any] = {
        "session_id": session_id,
        "timestamp": timestamp,
        "action": action,
        "outcome": outcome,
        "details": details[:512],
        "sources": list(sources),
        "file_changes": list(file_changes),
    }
    if error_code is not None:
        entry["error_code"] = error_code

    append_log_entry(dict(entry))
    log_entries.append(dict(entry))


def _normalise_sources(raw_sources: Any) -> List[str]:
    """Convert mixed-format link data into a list of URI strings."""

    urls: List[str] = []
    if not raw_sources:
        return urls

    if isinstance(raw_sources, Mapping):
        raw_iterable = raw_sources.values()
    else:
        raw_iterable = raw_sources

    for item in raw_iterable:
        if isinstance(item, Mapping):
            url = str(item.get("url", "")).strip()
        else:
            url = str(item).strip()
        if url:
            urls.append(url)
    return urls


def _interpret_ai_response(
    payload: Mapping[str, Any],
    *,
    session: AIPatchInvestigationSession,
) -> tuple[Dict[str, Any], Optional[PatchAdjustmentCandidate]]:
    if not isinstance(payload, Mapping):
        raise ValueError("AI response must be a JSON object")

    summary_data = payload.get("summary")
    if not isinstance(summary_data, Mapping):
        raise ValueError("AI response missing 'summary' object")

    candidate_payload = payload.get("candidate")
    candidate: Optional[PatchAdjustmentCandidate] = None
    if isinstance(candidate_payload, Mapping):
        candidate = PatchAdjustmentCandidate(
            session_id=session.session_id,
            original_patch_url=str(candidate_payload.get("original_patch_url", "")),
            replacement_patch_url=(
                str(candidate_payload.get("replacement_patch_url"))
                if candidate_payload.get("replacement_patch_url") not in (None, "")
                else None
            ),
            requires_major_change=bool(candidate_payload.get("requires_major_change", False)),
            verification_notes=str(candidate_payload.get("verification_notes", "")),
            composer_commands=list(candidate_payload.get("composer_commands", []) or []),
        )
        if not candidate.original_patch_url:
            candidate = None

    return dict(summary_data), candidate


def _apply_patch_adjustment(
    workspace: Path,
    candidate: PatchAdjustmentCandidate,
) -> List[Dict[str, Any]]:
    composer_path = workspace / "composer.json"
    if not composer_path.exists():
        raise FileNotFoundError(f"composer.json not found in workspace: {workspace}")

    payload = json.loads(composer_path.read_text(encoding="utf-8"))

    patches_root = (
        payload.get("extra", {})
        .get("patches", {})
    )

    if not isinstance(patches_root, dict):
        raise FileNotFoundError("composer.json does not contain an 'extra.patches' map")

    updated = False
    file_changes: List[Dict[str, Any]] = []

    for package, entries in list(patches_root.items()):
        if not isinstance(entries, dict):
            continue
        for description, url in list(entries.items()):
            if url == candidate.original_patch_url:
                if candidate.replacement_patch_url:
                    entries[description] = candidate.replacement_patch_url
                    file_changes.append(
                        {
                            "path": "composer.json",
                            "change_type": "modify",
                            "description": f"Replaced {candidate.original_patch_url} with {candidate.replacement_patch_url}",
                        }
                    )
                else:
                    entries.pop(description, None)
                    file_changes.append(
                        {
                            "path": "composer.json",
                            "change_type": "modify",
                            "description": f"Removed patch {candidate.original_patch_url}",
                        }
                    )
                if not entries:
                    patches_root.pop(package, None)
                updated = True
                break
        if updated:
            break

    if not updated and candidate.replacement_patch_url:
        raise FileNotFoundError(
            f"Original patch reference not found in composer.json: {candidate.original_patch_url}"
        )

    if updated:
        payload.setdefault("extra", {})["patches"] = patches_root
        composer_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    return file_changes


def _deduplicate_preserve_order(items: Sequence[str]) -> List[str]:
    seen = set()
    result: List[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def _run_composer_command(
    *,
    command: str,
    workspace: Path,
    session: AIPatchInvestigationSession,
    log_entries: List[Dict[str, Any]],
) -> bool:
    args = shlex.split(command)
    # Composer plugins (e.g. composer-patches) run here, so never hand them
    # push/API tokens or the OpenAI key.
    completed = run_command(
        args,
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
        env=_composer_env(),
    )

    outcome = "success" if completed.returncode == 0 else "error"
    details = f"Ran '{command}' (exit code {completed.returncode})."
    if completed.stderr:
        details = f"{details} {completed.stderr.strip()}"

    _record_log_entry(
        log_entries,
        session_id=str(session.session_id),
        action="retry-composer",
        outcome=outcome,
        details=details,
        sources=[],
        file_changes=[],
        error_code="COMPOSER_RETRY_FAILED" if completed.returncode else None,
    )

    if completed.stdout:
        _emit_stdout(completed.stdout.rstrip())
    if completed.stderr:
        _emit_stderr(completed.stderr.rstrip())

    return completed.returncode == 0


def _finalise_manual_summary(
    *,
    session: AIPatchInvestigationSession,
    summary_path: Optional[Path],
    log_entries: List[Dict[str, Any]],
    log_path: Path,
    manual_notes: List[str],
    summary_override: Optional[Mapping[str, Any]] = None,
) -> None:
    session.mark_manual_needed(
        retries_used=len(
            [entry for entry in log_entries if entry.get("action") == "retry-composer"]
        ),
        completed_at=datetime.now(timezone.utc),
    )

    fallback_summary = {
        "findings": summary_override.get("findings") if summary_override else [],
        "links": summary_override.get("links") if summary_override else [],
        "manual_follow_up": manual_notes,
    }

    _record_log_entry(
        log_entries,
        session_id=str(session.session_id),
        action="summary",
        outcome="warning",
        details="AI assistant recommended manual follow-up.",
        sources=_normalise_sources(fallback_summary.get("links")),
        file_changes=[],
    )

    snapshot = {
        "session_id": str(session.session_id),
        "ai_used": True,
        "retry_result": "failed",
        "findings": fallback_summary.get("findings") or [],
        "links": fallback_summary.get("links") or [],
        "manual_follow_up": fallback_summary.get("manual_follow_up") or manual_notes,
        "log_excerpt": None,
    }

    session_payload = session.to_dict()

    summary_markdown = render_action_summary(
        session=session_payload,
        snapshot=snapshot,
        investigation_steps=log_entries,
        log_path=log_path,
    )

    _write_summary(summary_path, summary_markdown)
    _emit_stdout("AI patch recovery completed with manual follow-up required.")


def _write_summary(summary_path: Optional[Path], content: str) -> None:
    if summary_path is None:
        _emit_stdout(content.strip())
        return

    summary_path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if summary_path.exists() else "w"
    with summary_path.open(mode, encoding="utf-8") as handle:
        if mode == "a" and handle.tell() > 0:
            handle.write("\n")
        handle.write(content)
        if not content.endswith("\n"):
            handle.write("\n")


def _resolve_summary_destination() -> Optional[Path]:
    summary_env = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_env:
        return None
    return Path(summary_env)


def _emit_stdout(message: str) -> None:
    if message:
        print(message)


def _emit_stderr(message: str) -> None:
    if message:
        print(message, file=sys.stderr)


__all__ = ["main", "parse_args"]
