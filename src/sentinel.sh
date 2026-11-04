#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE' >&2
Usage: sentinel --request <path> [--output json]

Required flags:
  --request   Path to JSON payload describing the run context

Optional flags:
  --output    Only "json" is supported (default: json)

The command exits non-zero when security-only guarantees are violated.
USAGE
}

REQUEST=""
OUTPUT_FORMAT="json"
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
export SENTINEL_SRC_DIR="${SCRIPT_DIR}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --request)
      if [[ $# -lt 2 ]]; then
        echo "::error::Missing value for --request" >&2
        usage
        exit 64
      fi
      REQUEST="$2"
      shift 2
      ;;
    --output)
      if [[ $# -lt 2 ]]; then
        echo "::error::Missing value for --output" >&2
        usage
        exit 64
      fi
      OUTPUT_FORMAT="$2"
      shift 2
      ;;
    --allow-non-security)
      echo "::error::security-only policy enforced; non-security updates are not permitted" >&2
      exit 65
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    --*)
      echo "::warning::Unknown flag '$1' ignored" >&2
      shift
      ;;
    *)
      echo "::warning::Ignoring positional argument '$1'" >&2
      shift
      ;;
  esac
done

if [[ -z "${REQUEST}" ]]; then
  echo "::error::Missing --request payload" >&2
  usage
  exit 64
fi

if [[ ! -f "${REQUEST}" ]]; then
  echo "::error::Request file '${REQUEST}' not found" >&2
  exit 66
fi

if [[ "${OUTPUT_FORMAT}" != "json" ]]; then
  echo "::error::Unsupported output format '${OUTPUT_FORMAT}'. Only 'json' is supported." >&2
  exit 65
fi

python3 - "${REQUEST}" <<'PY'
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SRC_DIR = Path(os.environ.get("SENTINEL_SRC_DIR", Path(__file__).parent if "__file__" in dir() else "."))
sys.path.insert(0, str(SRC_DIR))
from sentinel_proc import ai_recovery_timeout, run_command  # type: ignore
from security import is_allowed_token_env as _is_allowed_token_env  # type: ignore
from yaml_util import minimal_yaml_load  # type: ignore

if len(sys.argv) < 2:
    print("::error::Missing request path for sentinel", file=sys.stderr)
    sys.exit(64)

request_path = Path(sys.argv[1])
try:
    payload = json.loads(request_path.read_text())
except json.JSONDecodeError as exc:  # pragma: no cover - defensive
    print(f"::error::Failed to parse request JSON: {exc}", file=sys.stderr)
    sys.exit(65)

repo = payload.get("repo", "unknown/repo")
run_id = str(payload.get("run_id", "0"))
production_branch = payload.get("production_branch", "main")
production_workflow_sync = bool(payload.get("production_workflow_sync", False))
composer_audit = payload.get("composer_audit", {})
renovate_mode = payload.get("renovate_guard_mode", "off")
renovate_signals = payload.get("renovate_signals", {})
pre_warnings = payload.get("warnings", []) if isinstance(payload.get("warnings"), list) else []
verification_payload = payload.get("verification") if isinstance(payload.get("verification"), dict) else None
parent_mappings = payload.get("parent_mappings", []) if isinstance(payload.get("parent_mappings"), list) else []

warnings: list[str] = []
for w in pre_warnings:
    try:
        text = str(w).strip()
        if text:
            warnings.append(text)
    except Exception:
        pass

sync = payload.get("sync", {})
policy_path_value = payload.get("policy_path")

runtime_info: Dict[str, Any] = {}

# Feature toggle (T001): Parent remediation mode
parent_mode_raw = str(payload.get("parent_remediation_mode", "auto") or "auto").strip().lower()
parent_remediation_mode = "off" if parent_mode_raw in {"off", "disabled", "0", "false", "no"} else "auto"
runtime_info["parent_remediation_mode"] = parent_remediation_mode

raw_actor = payload.get("git_actor")
git_actor_payload: Dict[str, Any] = raw_actor if isinstance(raw_actor, dict) else {}


def resolve_pr_token(actor_block: Dict[str, Any]) -> Optional[str]:
    secret_name = actor_block.get("token_secret") if isinstance(actor_block, dict) else None
    if isinstance(secret_name, str) and secret_name.strip():
        clean = secret_name.strip()
        if not _is_allowed_token_env(clean):
            print(
                f"::warning::token_secret '{clean}' is not in the allowed pattern; ignoring",
                file=sys.stderr,
            )
        else:
            candidate = os.environ.get(clean)
            if candidate:
                return candidate
    fallback = os.environ.get("GITHUB_TOKEN")
    if fallback:
        return fallback
    return None


def extract_runtime_from_policy(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except ModuleNotFoundError:
        data = minimal_yaml_load(path.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover - defensive
        print(
            f"::warning::Failed to parse policy file {path}: {exc}",
            file=sys.stderr,
        )
        return None
    if not isinstance(data, dict):
        return None
    runtime_block = data.get("runtime")
    if not isinstance(runtime_block, dict):
        return None
    php_block = runtime_block.get("php")
    if not isinstance(php_block, dict):
        return None
    version = php_block.get("version")
    if isinstance(version, (str, int, float)):
        candidate = str(version).strip()
        return candidate or None
    return None


def load_policy_block(path_value: Any, key: str) -> Dict[str, Any]:
    if not isinstance(path_value, str) or not path_value.strip():
        return {}
    path = Path(path_value.strip())
    if not path.exists():
        return {}
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except ModuleNotFoundError:
        data = minimal_yaml_load(path.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover - defensive
        print(f"::warning::Failed to parse policy file {path}: {exc}", file=sys.stderr)
        return {}
    block = data.get(key) if isinstance(data, dict) else None
    return block if isinstance(block, dict) else {}


def _policy_string_list(value: Any) -> list:
    if isinstance(value, str):
        items = value.strip().strip("[]").split(",")
        return [item.strip().strip("'\"") for item in items if item.strip().strip("'\"")]
    if isinstance(value, list):
        return [str(item).strip() for item in value if isinstance(item, (str, int)) and str(item).strip()]
    return []


def _policy_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    return default


def escape_summary_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\r", " ").replace("\n", " ").strip()
    return text.replace("|", "\\|")


def format_severity(value: Any) -> str:
    if not isinstance(value, str):
        return "Unknown"
    cleaned = value.strip()
    if not cleaned:
        return "Unknown"
    normalized = cleaned.replace("_", " ").replace("-", " ")
    return normalized.title()


def write_step_summary(response: Dict[str, Any]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return

    pr_info = response.get("pr") or {}
    summary_block = response.get("summary") or {}

    resolved_entries = summary_block.get("resolved") or []
    skipped_entries = summary_block.get("skipped") or []
    unresolved_items = summary_block.get("unresolved") or []
    dependency_updates = response.get("dependency_updates") or []
    unknown_rollup = response.get("unknown_severity") or {}
    unknown_items = unknown_rollup.get("items") or []
    warnings = response.get("warnings") or []
    verification_block = response.get("verification") if isinstance(response.get("verification"), dict) else {}
    verification_status = str(verification_block.get("status") or "")

    pr_status_raw = str(pr_info.get("status") or "unknown")
    pr_status_display = pr_status_raw.replace("-", " ").strip() or "unknown"
    pr_url = pr_info.get("url")
    pr_number = pr_info.get("number")
    pr_title = pr_info.get("title") or "Durable PR"

    updates_detected = bool(resolved_entries or dependency_updates)
    if pr_status_raw == "skipped-existing-pr":
        updates_value = "Skipped (existing durable PR)"
    elif updates_detected:
        breakdown: list[str] = []
        if resolved_entries:
            count = len(resolved_entries)
            breakdown.append(f"{count} advisory{'ies' if count != 1 else ''}")
        if dependency_updates:
            count = len(dependency_updates)
            breakdown.append(f"{count} package{'s' if count != 1 else ''}")
        updates_value = "Yes" + (f" ({', '.join(breakdown)})" if breakdown else "")
    else:
        updates_value = "No"

    if pr_url:
        if pr_number:
            label = f"#{pr_number}"
        else:
            label = pr_title
        pr_value = f"[{label}]({pr_url}) — {pr_status_display}"
    else:
        pr_value = pr_status_display.capitalize()

    overview_rows: list[tuple[str, str]] = [
        ("Updates detected", updates_value),
        ("Durable PR", pr_value),
    ]
    if verification_status == "failed":
        errors = [str(e) for e in verification_block.get("errors") or [] if str(e).strip()]
        overview_rows.append(
            ("Audit verification", "Failed" + (f" — {'; '.join(errors)}" if errors else ""))
        )
    elif verification_status == "passed":
        overview_rows.append(("Audit verification", "Passed"))

    if skipped_entries:
        count = len(skipped_entries)
        overview_rows.append(
            ("Policy exclusions", f"{count} advisory{'ies' if count != 1 else ''}")
        )
    if unresolved_items:
        count = len(unresolved_items)
        overview_rows.append(
            ("Unresolved advisories", f"{count} advisor{'ies' if count != 1 else 'y'}")
        )
    if unknown_items:
        count = len(unknown_items)
        detail = f"{count} advisor{'ies' if count != 1 else 'y'}"
        issue_number = unknown_rollup.get("issue_number")
        if issue_number:
            detail += f" (escalation #{issue_number})"
        overview_rows.append(("Unknown severity", detail))
    if warnings:
        overview_rows.append(("Warnings", "; ".join(warnings)))

    summary_lines: list[str] = []

    def build_overview_table(rows: list[tuple[str, str]]) -> str:
        table_lines: list[str] = ["| Item | Details |\n", "| --- | --- |\n"]
        for key, value in rows:
            cell_value = value if value else "n/a"
            table_lines.append(
                f"| {escape_summary_cell(key)} | {escape_summary_cell(cell_value)} |\n"
            )
        return "".join(table_lines)

    def format_advisory_link(entry: Dict[str, Any]) -> str:
        identifier_raw = entry.get("advisory_id")
        identifier = str(identifier_raw).strip() if identifier_raw is not None else ""
        identifier = identifier or "n/a"
        url = entry.get("advisory_url")
        if isinstance(url, str):
            trimmed = url.strip()
            if trimmed:
                return f"[{identifier}]({trimmed})"
        return identifier

    def format_cve_link(entry: Dict[str, Any]) -> str:
        cve_raw = entry.get("cve")
        if cve_raw is None:
            return ""
        cve = str(cve_raw).strip()
        if not cve:
            return ""
        upper = cve.upper()
        if upper.startswith("CVE-"):
            return f"[{upper}](https://nvd.nist.gov/vuln/detail/{upper})"
        url = entry.get("advisory_url")
        if isinstance(url, str):
            trimmed = url.strip()
            if trimmed:
                return f"[{cve}]({trimmed})"
        return cve

    def format_reported_value(value: Any) -> str:
        if not isinstance(value, str):
            return ""
        text = value.strip()
        if not text:
            return ""
        iso_candidate = text
        if iso_candidate.endswith("Z"):
            iso_candidate = iso_candidate[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(iso_candidate)
            return dt.date().isoformat()
        except ValueError:
            if "T" in text:
                return text.split("T", 1)[0]
            return text

    def severity_with_risk(entry: Dict[str, Any]) -> str:
        severity_value = format_severity(entry.get("severity"))
        if severity_value == "Unknown":
            package_raw = entry.get("package")
            if isinstance(package_raw, str) and package_raw.strip().lower().startswith("drupal/"):
                severity_value = "Drupal"
        risk_raw = entry.get("drupal_risk")
        if isinstance(risk_raw, str):
            trimmed = risk_raw.strip()
            if trimmed:
                return f"{severity_value} ({trimmed})"
        return severity_value

    summary_lines.append("## Composer Sentinel Summary\n\n")
    summary_lines.append(build_overview_table(overview_rows))
    summary_lines.append("\n")

    if pr_status_raw == "verification-blocked":
        summary_lines.append(
            "Composer Sentinel stopped before auditing: the previous audit verification on the "
            "durable pull request could not be withdrawn. Nothing was audited, committed or pushed.\n\n"
        )
    elif verification_status == "failed":
        blocked_note = (
            " Automerge stays blocked until a later run verifies the durable pull request."
            if verification_block.get("recorded") or verification_block.get("merge_blocked")
            else ""
        )
        summary_lines.append(
            "Composer Sentinel could not verify the dependency audit in this run. No remediation was "
            "committed and known advisories are listed as unresolved." + blocked_note + "\n\n"
        )
    elif pr_status_raw == "skipped-existing-pr":
        summary_lines.append(
            "Composer Sentinel detected an existing durable pull request and did not apply new changes in this run.\n\n"
        )
    elif resolved_entries:
        summary_lines.append(
            "Composer Sentinel applied the following security updates.\n\n"
        )
    elif updates_detected:
        summary_lines.append(
            "Composer Sentinel detected dependency changes, but no remediation was applied in this run.\n\n"
        )
    else:
        summary_lines.append(
            "Composer Sentinel did not detect any security advisories requiring remediation during this run.\n\n"
        )

    update_lookup: Dict[str, Dict[str, Any]] = {}
    for update in dependency_updates:
        package_name = update.get("package")
        if isinstance(package_name, str) and package_name:
            update_lookup[package_name] = update

    if resolved_entries:
        summary_lines.append("### Remediation Details\n\n")
        summary_lines.append(
            "| Package | Advisory | CVE | Version | Severity | Reported |\n"
        )
        summary_lines.append(
            "| --- | --- | --- | --- | --- | --- |\n"
        )
        for entry in resolved_entries:
            package_name = entry.get("package")
            package_display = package_name if package_name else "n/a"
            package_meta = (
                update_lookup.get(package_name) if isinstance(package_name, str) else None
            )
            if package_meta:
                link = package_meta.get("packagist_url")
                if isinstance(link, str) and link.strip():
                    trimmed = link.strip()
                    package_display = f"[{package_display}]({trimmed})"
            advisory_cell = format_advisory_link(entry)
            cve_cell = format_cve_link(entry) or "n/a"
            severity_cell = severity_with_risk(entry)
            reported_cell = format_reported_value(entry.get("reported_at")) or "n/a"
            from_version = entry.get("from_version") or ""
            to_version = entry.get("to_version") or ""
            if from_version and to_version:
                version_display = f"{from_version} → {to_version}"
            elif to_version:
                version_display = f"→ {to_version}"
            elif from_version:
                version_display = str(from_version)
            else:
                version_display = "n/a"
            summary_lines.append(
                "| "
                + escape_summary_cell(package_display)
                + " | "
                + escape_summary_cell(advisory_cell)
                + " | "
                + escape_summary_cell(cve_cell)
                + " | "
                + escape_summary_cell(version_display)
                + " | "
                + escape_summary_cell(severity_cell)
                + " | "
                + escape_summary_cell(reported_cell)
                + " |\n"
            )
        summary_lines.append("\n")

    if skipped_entries:
        summary_lines.append("### Policy Exclusions\n\n")
        for entry in skipped_entries:
            package_display = escape_summary_cell(entry.get("package") or "n/a")
            advisory_cell = escape_summary_cell(format_advisory_link(entry))
            cve_cell = escape_summary_cell(format_cve_link(entry) or "n/a")
            reason_raw = entry.get("reason") or "policy-exclusion"
            reason_display = str(reason_raw).replace("_", " ").replace("-", " ").strip()
            reason_display = reason_display.capitalize() if reason_display else "Policy exclusion"
            reported_cell = escape_summary_cell(
                format_reported_value(entry.get("reported_at")) or "n/a"
            )
            justification = escape_summary_cell(entry.get("justification") or "n/a")
            summary_lines.append(
                f"- {package_display}: {advisory_cell} ({cve_cell}) — {reason_display}; "
                f"reported {reported_cell}; justification: {justification}\n"
            )
        summary_lines.append("\n")

    manual_review_items = list(unresolved_items) + list(unknown_items)
    if manual_review_items:
        summary_lines.append("### Manual Review Required\n\n")
        for entry in manual_review_items:
            package_display = escape_summary_cell(entry.get("package") or "n/a")
            advisory_cell = escape_summary_cell(format_advisory_link(entry))
            cve_cell = escape_summary_cell(format_cve_link(entry) or "n/a")
            recommended = escape_summary_cell(
                entry.get("recommended")
                or entry.get("recommended_version")
                or "manual"
            )
            reported_cell = escape_summary_cell(
                format_reported_value(entry.get("reported_at")) or "n/a"
            )
            drupal_risk = escape_summary_cell(entry.get("drupal_risk") or "n/a")
            notes_cell = escape_summary_cell(entry.get("notes") or "Needs review")
            severity_cell = escape_summary_cell(entry.get("severity") or "unknown")
            summary_lines.append(
                f"- {package_display}: {advisory_cell} ({cve_cell}) — severity {severity_cell}; recommended {recommended}; "
                f"reported {reported_cell}; Drupal risk: {drupal_risk}; notes: {notes_cell}\n"
            )
        summary_lines.append("\n")

    notes: list[str] = []
    if skipped_entries:
        count = len(skipped_entries)
        notes.append(
            f"{count} advisory{'ies' if count != 1 else ''} skipped per policy settings (see Policy Exclusions section)."
        )
    if unresolved_items:
        count = len(unresolved_items)
        notes.append(
            f"{count} advisor{'ies' if count != 1 else 'y'} remain unresolved after remediation "
            "(see Manual Review Required section)."
        )
    if unknown_items:
        count = len(unknown_items)
        note = f"{count} advisor{'ies' if count != 1 else 'y'} with unknown severity require manual review"
        issue_number = unknown_rollup.get("issue_number")
        if issue_number:
            note += f" (escalation #{issue_number})"
        notes.append(note + " (see Manual Review Required section.)")
    for warning in warnings:
        notes.append(warning)

    if notes:
        summary_lines.append("### Notes\n\n")
        for note in notes:
            summary_lines.append(f"- {note}\n")
        summary_lines.append("\n")

    try:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.writelines(summary_lines)
    except OSError as exc:
        print(f"::warning::Failed to write GitHub summary: {exc}", file=sys.stderr)


AI_SUMMARY_STATUS_MAP: Dict[str, str] = {
    "Success": "retried-success",
    "Manual Follow-up Needed": "manual-needed",
    "Skipped (No API Key)": "skipped-no-key",
    "Skipped (Policy)": "skipped-policy",
}


def _extract_ai_summary_block(markdown: str) -> Tuple[str, str, str]:
    if not markdown:
        return "", "unknown", "Unknown"
    text = markdown.strip()
    if not text:
        return "", "unknown", "Unknown"

    pattern = re.compile(
        r"(##\s+AI Patch Recovery:\s*[^\n]+)(.*?)(?=(?:\n##\s)|\Z)",
        re.DOTALL,
    )
    matches = list(pattern.finditer(text))
    if matches:
        block = matches[-1].group(0).strip()
        heading_line = matches[-1].group(1)
    else:
        block = text
        heading_line = text.splitlines()[0] if text else ""

    label_match = re.search(r"##\s+AI Patch Recovery:\s*([^\n]+)", heading_line)
    if label_match:
        status_label = label_match.group(1).strip()
    else:
        status_label = "Unknown"

    status_value = AI_SUMMARY_STATUS_MAP.get(status_label, "unknown")
    return block, status_value, status_label


def _derive_failure_signature(
    session_config: Dict[str, Any],
    *,
    composer_command: str,
    session_uuid: str,
) -> str:
    snippet = session_config.get("failure_snippet")
    if isinstance(snippet, str):
        snippet_value = snippet.strip()
        if snippet_value:
            return hashlib.sha256(snippet_value.encode("utf-8")).hexdigest()[:12]

    failure_log_path_value = session_config.get("failure_log_path")
    if isinstance(failure_log_path_value, str):
        path = Path(failure_log_path_value.strip())
        if path.exists():
            try:
                data = path.read_bytes()
            except OSError:
                data = b""
            if data:
                return hashlib.sha256(data).hexdigest()[:12]

    fallback = f"{composer_command}-{session_uuid}"
    return hashlib.sha256(fallback.encode("utf-8")).hexdigest()[:12]


def run_ai_patch_recovery(
    payload: Dict[str, Any],
    *,
    workspace_root: Path,
) -> Tuple[Optional[Dict[str, Any]], List[str], List[str]]:
    ai_payload = payload.get("ai_patch_recovery")
    if not isinstance(ai_payload, dict):
        return None, [], []

    sessions_config = ai_payload.get("sessions")
    if not isinstance(sessions_config, list) or not sessions_config:
        return None, [], []

    try:
        from ai_patch_recovery.logging import load_log_entries, resolve_log_path
    except ModuleNotFoundError:
        return None, [], [
            "AI patch recovery package is not available; skipping automated investigation.",
        ]
    except Exception as exc:  # pragma: no cover - defensive
        print(
            f"::warning::Unable to initialise AI patch recovery helpers: {exc}",
            file=sys.stderr,
        )
        return None, [], []

    annotations: List[str] = []
    warnings: List[str] = []
    result_sessions: List[Dict[str, Any]] = []

    log_path_obj = resolve_log_path()
    summary_env = os.environ.get("GITHUB_STEP_SUMMARY")
    summary_path = Path(summary_env) if summary_env else None

    for raw_config in sessions_config:
        if not isinstance(raw_config, dict):
            warnings.append(
                "AI patch recovery session skipped because configuration block is invalid."
            )
            continue

        composer_command_raw = raw_config.get("composer_command")
        if not isinstance(composer_command_raw, str) or not composer_command_raw.strip():
            warnings.append(
                "AI patch recovery session skipped due to missing composer command."
            )
            continue
        composer_command = composer_command_raw.strip()

        workspace_value = raw_config.get("workspace")
        workspace_path: Path
        if isinstance(workspace_value, str) and workspace_value.strip():
            candidate = Path(workspace_value.strip())
            if not candidate.is_absolute():
                workspace_path = (workspace_root / candidate).resolve()
            else:
                workspace_path = candidate
        else:
            workspace_path = workspace_root

        if not workspace_path.exists():
            warnings.append(
                f"AI patch recovery skipped for '{composer_command}': workspace '{workspace_path}' not found."
            )
            continue

        session_uuid = str(uuid.uuid4())
        failure_signature_raw = raw_config.get("failure_signature")
        if isinstance(failure_signature_raw, str) and failure_signature_raw.strip():
            failure_signature = failure_signature_raw.strip()
        else:
            failure_signature = _derive_failure_signature(
                raw_config,
                composer_command=composer_command,
                session_uuid=session_uuid,
            )

        policy_context_raw = raw_config.get("policy_context")
        policy_context = dict(policy_context_raw) if isinstance(policy_context_raw, dict) else {}

        before_size = 0
        if summary_path and summary_path.exists():
            before_size = summary_path.stat().st_size

        args: List[str] = [
            sys.executable,
            "-m",
            "ai_patch_recovery",
            "--workspace",
            str(workspace_path),
            "--composer-command",
            composer_command,
            "--failure-signature",
            failure_signature,
            "--session-id",
            session_uuid,
        ]

        failure_log_path_value = raw_config.get("failure_log_path")
        failure_log_path: Optional[Path] = None
        if isinstance(failure_log_path_value, str) and failure_log_path_value.strip():
            candidate_path = Path(failure_log_path_value.strip())
            if not candidate_path.is_absolute():
                candidate_path = workspace_path / candidate_path
            if candidate_path.exists():
                failure_log_path = candidate_path
                args.extend(["--failure-log-path", str(candidate_path)])

        failure_snippet_value = raw_config.get("failure_snippet")
        if isinstance(failure_snippet_value, str) and failure_snippet_value.strip():
            args.extend(["--failure-snippet", failure_snippet_value.strip()])

        if policy_context:
            try:
                policy_json = json.dumps(policy_context, separators=(",", ":"), sort_keys=True)
                args.extend(["--policy-context", policy_json])
            except (TypeError, ValueError):
                warnings.append(
                    "AI patch recovery policy context contained non-serialisable values; omitting context."
                )

        policy_context_file_value = raw_config.get("policy_context_file")
        if isinstance(policy_context_file_value, str) and policy_context_file_value.strip():
            context_path = Path(policy_context_file_value.strip())
            if not context_path.is_absolute():
                context_path = workspace_path / context_path
            if context_path.exists():
                args.extend(["--policy-context-file", str(context_path)])

        allow_major_value = raw_config.get("allow_major")
        if isinstance(allow_major_value, bool) and allow_major_value:
            args.append("--allow-major")

        openai_model_value = raw_config.get("openai_model")
        if isinstance(openai_model_value, str) and openai_model_value.strip():
            args.extend(["--openai-model", openai_model_value.strip()])

        openai_org_value = raw_config.get("openai_organization")
        if isinstance(openai_org_value, str) and openai_org_value.strip():
            args.extend(["--openai-organization", openai_org_value.strip()])

        openai_base_url_value = raw_config.get("openai_base_url")
        if isinstance(openai_base_url_value, str) and openai_base_url_value.strip():
            args.extend(["--openai-base-url", openai_base_url_value.strip()])

        dry_run_response_value = raw_config.get("dry_run_response")
        if isinstance(dry_run_response_value, str) and dry_run_response_value.strip():
            response_path = Path(dry_run_response_value.strip())
            if not response_path.is_absolute():
                response_path = workspace_path / response_path
            if response_path.exists():
                args.extend(["--dry-run-response", str(response_path)])

        try:
            result = run_command(
                args,
                capture_output=True,
                text=True,
                check=False,
                timeout=ai_recovery_timeout(),
            )
        except FileNotFoundError as exc:
            warnings.append(
                f"AI patch recovery could not start because python executable was unavailable: {exc}"
            )
            continue

        appended_summary = ""
        if summary_path and summary_path.exists():
            with summary_path.open("r", encoding="utf-8") as handle:
                handle.seek(before_size)
                appended_summary = handle.read()

        stdout_text = (result.stdout or "").strip()
        stderr_text = (result.stderr or "").strip()

        if not appended_summary and stdout_text:
            appended_summary = stdout_text

        summary_block, status_value, status_label = _extract_ai_summary_block(appended_summary)

        if result.returncode != 0 and status_value == "unknown":
            status_value = "error"
            status_label = "Error"

        if not summary_block and stdout_text:
            summary_block = stdout_text

        if stderr_text:
            print(stderr_text, file=sys.stderr)

        try:
            entries = load_log_entries()
        except Exception as exc:  # pragma: no cover - defensive
            entries = []
            warnings.append(f"Failed to read AI investigation log: {exc}")

        session_entries = [
            entry
            for entry in entries
            if str(entry.get("session_id")) == session_uuid
        ]
        retries_used = sum(1 for entry in session_entries if entry.get("action") == "retry-composer")

        ai_used = status_value in {"retried-success", "manual-needed"}

        session_result: Dict[str, Any] = {
            "session_id": session_uuid,
            "status": status_value,
            "status_label": status_label,
            "composer_command": composer_command,
            "failure_signature": failure_signature,
            "ai_used": ai_used,
            "summary_markdown": summary_block,
            "retries_used": retries_used,
            "workspace": str(workspace_path),
            "log_path": str(log_path_obj),
            "returncode": result.returncode,
        }

        if summary_path:
            session_result["summary_reference"] = str(summary_path)
        if policy_context:
            session_result["policy_context"] = policy_context
        if failure_log_path is not None:
            session_result["failure_log_path"] = str(failure_log_path)
        if status_value in {"error", "unknown"} and stdout_text:
            session_result["stdout"] = stdout_text
        if status_value in {"error", "unknown"} and stderr_text:
            session_result["stderr"] = stderr_text

        result_sessions.append(session_result)

        if status_value == "retried-success":
            annotations.append(
                f"AI patch recovery succeeded for '{composer_command}'."
            )
        elif status_value == "manual-needed":
            warnings.append(
                "AI patch recovery recommended manual follow-up; refer to summary and investigation log."
            )
        elif status_value == "skipped-no-key":
            warnings.append(
                "AI patch recovery skipped because OPENAI_API_KEY is not configured."
            )
        elif status_value == "skipped-policy":
            warnings.append(
                "AI patch recovery skipped due to policy guardrail constraints."
            )
        elif status_value == "error":
            warnings.append(
                "AI patch recovery encountered an unexpected error. Review orchestrator logs for details."
            )
        elif status_value == "unknown":
            warnings.append(
                "AI patch recovery completed with an unknown status. Review the generated summary section."
            )

    if not result_sessions:
        return None, annotations, warnings

    payload_out: Dict[str, Any] = {
        "sessions": result_sessions,
        "log_path": str(log_path_obj),
        "ai_used": any(session.get("ai_used") for session in result_sessions),
    }
    if summary_path:
        payload_out["summary_path"] = str(summary_path)

    return payload_out, annotations, warnings


def list_php_alternatives() -> list[str]:
    try:
        proc = run_command(
            ["update-alternatives", "--list", "php"],
            capture_output=True,
            text=True,
            check=True,
        )
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []


def install_php_runtime(version: str) -> bool:
    if not re.fullmatch(r"[\d.]+", version.strip()):
        print(f"::warning::Rejected invalid PHP version string: {version!r}", file=sys.stderr)
        return False
    match = re.search(r"(\d+)\.(\d+)", version)
    if not match:
        return False
    major, minor = match.groups()
    version_label = f"{major}.{minor}"
    packages = [
        f"php{version_label}-cli",
        f"php{version_label}-zip",
        f"php{version_label}-xml",
        f"php{version_label}-curl",
        f"php{version_label}-gd",
        f"php{version_label}-mbstring",
        f"php{version_label}-intl",
    ]
    try:
        # Skip installation gracefully if apt-get is unavailable (non-Debian hosts)
        if not shutil.which("apt-get"):
            print(
                "::notice::Skipping PHP runtime installation: 'apt-get' not available",
                file=sys.stderr,
            )
            return False
        print(
            f"::warning::PHP {version_label} is not bundled in the Composer Sentinel image; "
            "falling back to a runtime apt-get install. This adds several minutes and depends "
            "on third-party package mirrors. Pin runtime.php to a bundled version (8.2, 8.3, 8.4) "
            "or set SENTINEL_SKIP_RUNTIME_INSTALL=1 to disable.",
            file=sys.stderr,
        )
        run_command(["apt-get", "update"], check=True, capture_output=True, text=True)
        run_command(
            ["apt-get", "install", "-y", "--no-install-recommends", *packages],
            check=True,
            capture_output=True,
            text=True,
        )
        alternative_path = Path(f"/usr/bin/php{version_label}")
        if alternative_path.exists():
            priority = int(major) * 10 + int(minor)
            run_command(
                [
                    "update-alternatives",
                    "--install",
                    "/usr/bin/php",
                    "php",
                    str(alternative_path),
                    str(priority),
                ],
                check=False,
                capture_output=True,
                text=True,
            )
        return True
    except Exception as exc:  # catch CalledProcessError and FileNotFoundError
        print(
            "::warning::"
            + f"Failed to install PHP runtime {version_label}: {getattr(exc, 'stderr', '') or exc}",
            file=sys.stderr,
        )
    return False


def select_php_binary(requirement: str, alternatives: list[str]) -> Optional[str]:
    match = re.search(r"\d+\.\d+(?:\.\d+)?", requirement)
    if not match:
        return alternatives[0] if alternatives else None
    version = match.group(0)
    parts = version.split(".")
    major = parts[0]
    minor = parts[1] if len(parts) > 1 else "0"
    patch = parts[2] if len(parts) > 2 else None
    candidates = []
    if patch:
        candidates.append(f"/usr/bin/php{major}.{minor}.{patch}")
    candidates.extend([
        f"/usr/bin/php{major}.{minor}",
        f"/usr/bin/php{major}{minor}",
    ])
    for candidate in candidates:
        if Path(candidate).exists() or candidate in alternatives:
            return candidate
    for alternative in alternatives:
        candidate = alternative.lower()
        if f"php{major}.{minor}" in candidate or f"php{major}{minor}" in candidate:
            return alternative
        if f"{major}.{minor}" in candidate:
            return alternative
    return alternatives[0] if alternatives else None


durable_pr_payload = payload.get("durable_pr", {})
durable_pr_base = None
if isinstance(durable_pr_payload, dict):
    base_value = durable_pr_payload.get("base")
    if isinstance(base_value, str) and base_value.strip():
        durable_pr_base = base_value.strip()
if not durable_pr_base:
    fallback_base = payload.get("pr_base")
    if isinstance(fallback_base, str) and fallback_base.strip():
        durable_pr_base = fallback_base.strip()
    else:
        durable_pr_base = production_branch

workspace_root = Path(os.environ.get("GITHUB_WORKSPACE", "/github/workspace"))
if production_workflow_sync and durable_pr_base != production_branch:
    sync_candidates = [
        workspace_root / ".github" / "workflows" / "composer-sentinel-sync.yml",
        workspace_root / ".github" / "workflows" / "sentinel-sync.yml",
    ]
    if not any(candidate.exists() for candidate in sync_candidates):
        print(
            "::error::Policy requires .github/workflows/composer-sentinel-sync.yml when production.branch differs from pr.base (legacy .github/workflows/sentinel-sync.yml is also accepted)",
            file=sys.stderr,
        )
        sys.exit(67)

requested_runtime = None
runtime_payload = payload.get("runtime")
if isinstance(runtime_payload, dict):
    runtime_candidate = runtime_payload.get("php") or runtime_payload.get("requested")
    if isinstance(runtime_candidate, (str, int, float)):
        requested_runtime = str(runtime_candidate).strip()

if not requested_runtime and isinstance(policy_path_value, str) and policy_path_value.strip():
    requested_runtime = extract_runtime_from_policy(Path(policy_path_value.strip()))
skip_install = str(os.environ.get("SENTINEL_SKIP_RUNTIME_INSTALL", "")).lower() in {"1", "true", "yes"}

php_alternatives = list_php_alternatives()
if requested_runtime:
    runtime_info["requested"] = requested_runtime
    if not skip_install:
        desired_php = select_php_binary(requested_runtime, php_alternatives)
        if not desired_php:
            if install_php_runtime(requested_runtime):
                php_alternatives = list_php_alternatives()
                desired_php = select_php_binary(requested_runtime, php_alternatives)
        if desired_php:
            try:
                run_command(
                    ["update-alternatives", "--set", "php", desired_php],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                runtime_info["binary"] = desired_php
                try:
                    version_proc = run_command(
                        ["php", "--version"],
                        capture_output=True,
                        text=True,
                        check=True,
                    )
                    first_line = (version_proc.stdout or "").strip().splitlines()[0]
                    match = re.search(r"PHP\s+(\d+\.\d+(?:\.\d+)?)", first_line)
                    runtime_info["php"] = match.group(1) if match else first_line
                except subprocess.CalledProcessError:
                    runtime_info.setdefault("php", requested_runtime)
            except subprocess.CalledProcessError as exc:
                print(
                    f"::warning::Failed to switch PHP runtime to {desired_php}: {exc.stderr or exc}",
                    file=sys.stderr,
                )
        else:
            runtime_info.setdefault("php", requested_runtime)

suffix = repo.split("/")[-1]

branch_name = durable_pr_payload.get("branch") or f"deps/{suffix}"

pr_number_actual = None
if isinstance(durable_pr_payload, dict):
    number_value = durable_pr_payload.get("number")
    if isinstance(number_value, int):
        pr_number_actual = number_value if number_value > 0 else None
    elif isinstance(number_value, str) and number_value.strip().isdigit():
        parsed_value = int(number_value.strip())
        pr_number_actual = parsed_value if parsed_value > 0 else None

# Only report a PR number that actually exists; never fabricate one.
pr_number = pr_number_actual
pr_url = durable_pr_payload.get("url")
existing_title = durable_pr_payload.get("title") if isinstance(durable_pr_payload, dict) else None
existing_pr_state = durable_pr_payload.get("status") if isinstance(durable_pr_payload, dict) else None
skip_existing_pr = existing_pr_state in {"open", "existing", "skipped-existing-pr"}

_SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "unknown": 0}

resolved_entries = []
dependency_updates = []
for advisory in composer_audit.get("advisories", []):
    package = advisory.get("package", "")
    advisory_id = advisory.get("advisory_id", "")
    from_version = advisory.get("current_version", "")
    to_version = advisory.get("target_version", "")
    severity = advisory.get("severity", "unknown") or "unknown"

    resolved_entries.append(
        {
            "package": package,
            "advisory_id": advisory_id,
            "from_version": from_version,
            "to_version": to_version,
            "severity": severity,
            "cve": advisory.get("cve", ""),
            "advisory_url": advisory.get("advisory_url", ""),
            "reported_at": advisory.get("reported_at", ""),
            "drupal_risk": advisory.get("drupal_risk", ""),
            "rationale": "Updated via Composer Sentinel",
        }
    )

    packagist_meta = advisory.get("packagist")
    packagist_url = None
    if isinstance(packagist_meta, dict):
        candidate_url = packagist_meta.get("url")
        if isinstance(candidate_url, str) and candidate_url.strip():
            packagist_url = candidate_url.strip()
    if not packagist_url and package:
        packagist_url = f"https://packagist.org/packages/{package}"

    existing_update = next(
        (
            item
            for item in dependency_updates
            if item.get("package") == package
            and item.get("to_version") == to_version
        ),
        None,
    )
    if existing_update is not None:
        if advisory_id and advisory_id not in existing_update["advisories"]:
            existing_update["advisories"].append(advisory_id)
        if _SEVERITY_RANK.get(severity, 0) > _SEVERITY_RANK.get(existing_update.get("severity"), 0):
            existing_update["severity"] = severity
        continue

    dependency_updates.append(
        {
            "package": package,
            "from_version": from_version,
            "to_version": to_version,
            "advisories": [advisory_id] if advisory_id else [],
            "severity": severity,
            "packagist": packagist_meta if isinstance(packagist_meta, dict) else {},
            "packagist_url": packagist_url,
        }
    )

# Deterministic ordering for parent update title components
dependency_updates.sort(
    key=lambda d: (
        (d.get("package") or "").lower(),
        (d.get("to_version") or "").lower(),
    )
)
title_entries = [
    f"{item['package']} -> {item['to_version']}"
    for item in dependency_updates
    if item.get("package") and item.get("to_version")
]
pr_settings_payload = payload.get("pr_settings") if isinstance(payload.get("pr_settings"), dict) else {}
policy_pr_title = pr_settings_payload.get("title")
if isinstance(policy_pr_title, str) and policy_pr_title.strip():
    pr_title = policy_pr_title.strip()
elif title_entries:
    pr_title = "sec: " + ", ".join(title_entries)
else:
    pr_title = "sec: security posture"

expected_title_prefix = "sec:" if not policy_pr_title else None
if (
    existing_title
    and expected_title_prefix
    and not existing_title.lower().startswith(expected_title_prefix)
):
    warnings.append(
        "Durable PR title does not follow the expected `sec:` prefix convention."
    )

if skip_existing_pr:
    pr_title = existing_title or pr_title
    dependency_updates = []
elif existing_title and existing_title.lower().startswith("sec:"):
    # The durable PR title accumulates entries across runs; prefer it.
    pr_title = existing_title

skipped_entries = [
    {
        "package": skipped.get("package", ""),
        "advisory_id": skipped.get("advisory_id", ""),
        "reason": skipped.get("reason", "policy-exclusion"),
        "justification": skipped.get("justification", ""),
        "cve": skipped.get("cve", ""),
        "advisory_url": skipped.get("advisory_url", ""),
        "reported_at": skipped.get("reported_at", ""),
        "severity": skipped.get("severity", "unknown"),
        "drupal_risk": skipped.get("drupal_risk", ""),
    }
    for skipped in composer_audit.get("skipped", [])
]

unresolved_entries = [
    {
        "package": item.get("package", ""),
        "advisory_id": item.get("advisory_id", ""),
        "notes": item.get("notes", "Needs review"),
        "recommended": item.get("recommended_fix")
        or item.get("recommended")
        or "manual",
        "cve": item.get("cve", ""),
        "advisory_url": item.get("advisory_url", ""),
        "reported_at": item.get("reported_at", ""),
        "severity": item.get("severity", "unknown"),
        "drupal_risk": item.get("drupal_risk", ""),
    }
    for item in composer_audit.get("unresolved", []) or []
]

unknown_entries = [
    {
        "package": item.get("package", ""),
        "advisory_id": item.get("advisory_id", ""),
        "notes": item.get("notes", "Needs review"),
        "recommended": item.get("recommended_fix")
        or item.get("recommended")
        or "manual",
        "cve": item.get("cve", ""),
        "advisory_url": item.get("advisory_url", ""),
        "reported_at": item.get("reported_at", ""),
        "severity": item.get("severity", "unknown"),
        "drupal_risk": item.get("drupal_risk", ""),
    }
    for item in composer_audit.get("unknown", [])
]

src_dir = Path(os.environ.get("SENTINEL_SRC_DIR", ""))
if src_dir and src_dir.exists():
    sys.path.insert(0, str(src_dir))

try:
    import render_pr  # type: ignore
except ModuleNotFoundError:
    render_pr = None

sync_status = sync.get("status", "clean")
ai_patch_result: Optional[Dict[str, Any]] = None

abandoned_payload = payload.get("abandoned") if isinstance(payload.get("abandoned"), dict) else {}
abandoned_mode = str(abandoned_payload.get("mode") or "ignore").strip().lower()
abandoned_packages = (
    abandoned_payload.get("packages") if isinstance(abandoned_payload.get("packages"), dict) else {}
)
abandoned_failure = False
if abandoned_packages and abandoned_mode in {"report", "fail"}:
    rendered = ", ".join(
        f"{name} (replacement: {replacement})" if replacement else name
        for name, replacement in sorted(abandoned_packages.items())
    )
    warnings.append(f"Abandoned packages detected: {rendered}")
    if abandoned_mode == "fail":
        abandoned_failure = True

base_branch_label = durable_pr_base or production_branch

if sync_status == "conflict":
    annotations = [
        f"Rebase from {base_branch_label} blocked by conflicts",
        "Manual rebase required before rerunning Composer Sentinel",
    ]
    warnings.append(
        f"Merge conflicts detected while rebasing from {base_branch_label}; resolve conflicts on the durable security branch and rerun Sentinel."
    )
    resolved_entries = []
    skipped_entries = []
    unresolved_entries = []
    unknown_entries = []
elif sync_status == "rebuilt":
    annotations = [
        f"Rebase from {base_branch_label} failed; durable branch rebuilt from {base_branch_label}",
    ]
elif sync_status == "fast-forward":
    annotations = [
        f"Rebase from {base_branch_label} completed",
        f"Branch fast-forwarded to latest {base_branch_label} commit",
    ]
else:
    annotations = [f"Rebase from {base_branch_label} completed"]

if skipped_entries:
    annotations.append("Policy exclusions documented in summary and PR body")

if verification_payload and verification_payload.get("status") == "failed":
    annotations.append("Audit verification failed; remediation not committed")

if unresolved_entries:
    count = len(unresolved_entries)
    warnings.append(
        f"{count} advisor{'ies' if count != 1 else 'y'} remain unresolved after remediation; manual review required."
    )

# T020: Always-green residual handling — emit actionable warning summarizing
# residual advisories (policy exclusions + unknown) with severity distribution.
def _norm_severity(value: Any) -> str:
    if not isinstance(value, str):
        return "unknown"
    raw = value.strip().lower()
    return raw if raw in {"critical", "high", "medium", "low", "unknown"} else "unknown"

residual_pool = list(skipped_entries) + list(unresolved_entries) + list(unknown_entries)
if residual_pool:
    sev_order = ["critical", "high", "medium", "low", "unknown"]
    counts = {k: 0 for k in sev_order}
    for item in residual_pool:
        counts[_norm_severity(item.get("severity"))] += 1
    total = sum(counts.values())
    parts = ", ".join(f"{k}: {counts[k]}" for k in sev_order)
    warnings.append(f"Residual advisories remaining: {total} ({parts})")
    annotations.append("Residual advisories remain; see summary for details")

open_prs = renovate_signals.get("open_prs", [])
guard_info = None
guard_script = src_dir / "renovate_guard.sh" if src_dir else None
if guard_script and guard_script.exists():
    signals_path = None
    if renovate_signals:
        with tempfile.NamedTemporaryFile(
            mode="w",
            prefix="sentinel-renovate-signals-",
            suffix=".json",
            dir=str(Path.cwd()),
            delete=False,
            encoding="utf-8",
        ) as tmp_file:
            tmp_file.write(json.dumps(renovate_signals))
            signals_path = Path(tmp_file.name)

    try:
        args = [str(guard_script), "check", "--mode", renovate_mode]
        if signals_path:
            args.extend(["--signals", str(signals_path)])
        completed = run_command(
            args,
            check=True,
            capture_output=True,
            text=True,
        )
        guard_info = json.loads(completed.stdout.strip() or "{}")
    except subprocess.CalledProcessError as exc:
        print(
            f"::warning::Renovate guard invocation failed: {exc.stderr.strip() if exc.stderr else exc}",
            file=sys.stderr,
        )
    finally:
        if signals_path and signals_path.exists():
            signals_path.unlink()

if guard_info:
    status = guard_info.get("status")
    message = guard_info.get("message")
    if status in {"warn", "block"} and message:
        warnings.append(message)
        annotations.append(message)
else:
    if open_prs and renovate_mode in {"warn", "block"}:
        action = "blocked" if renovate_mode == "block" else "warned"
        warnings.append(
            f"Renovate guard {action} due to {len(open_prs)} Renovate pull request(s)."
        )
        annotations.append(f"Renovate guard {action} due to open Renovate activity")

ai_patch_payload, ai_annotations, ai_warnings = run_ai_patch_recovery(
    payload,
    workspace_root=workspace_root,
)
if ai_annotations:
    annotations.extend(ai_annotations)
if ai_warnings:
    warnings.extend(ai_warnings)
if ai_patch_payload is not None:
    ai_patch_result = ai_patch_payload

status = "updated" if (resolved_entries or skipped_entries or unresolved_entries or unknown_entries) else "unchanged"
status_override = None
if isinstance(durable_pr_payload, dict):
    status_override = durable_pr_payload.get("status")
if skip_existing_pr:
    resolved_entries = []
    skipped_entries = []
    # Findings that could not be verified as fixed are never dropped.
    if not (verification_payload and verification_payload.get("status") == "failed"):
        unresolved_entries = []
        unknown_entries = []
    dependency_updates = []
    annotations.append("Existing durable PR detected; skipping remediation run")
    warnings.append(
        "Existing durable PR remains open; Composer Sentinel skipped running to avoid duplicate updates."
    )
    status = "skipped-existing-pr"
elif status_override:
    status = status_override

def sync_unknown_severity_issue(entries: list) -> Optional[int]:
    """Create or update the consolidated unknown-severity escalation issue.

    Returns the real issue number, or None when the issue could not be
    synced. A warning describing the outcome is always recorded.
    """
    count = len(entries)
    prefix = f"{count} unknown severity advisor{'ies' if count != 1 else 'y'} detected"
    unknown_policy = load_policy_block(policy_path_value, "unknown_severity")
    if not _policy_bool(unknown_policy.get("create_issue"), True):
        warnings.append(f"{prefix}; escalation issue disabled by policy (unknown_severity.create_issue: false).")
        return None
    script = src_dir / "null_severity_issue.sh" if src_dir else None
    if not script or not script.exists():
        warnings.append(f"{prefix}; escalation script unavailable, issue not updated.")
        return None
    if not repo or repo == "unknown/repo" or "/" not in repo:
        warnings.append(f"{prefix}; repository unknown, escalation issue not updated.")
        return None
    token_value = resolve_pr_token(git_actor_payload)
    if not token_value:
        warnings.append(f"{prefix}; no GitHub token available, escalation issue not updated.")
        return None

    server_url = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    gh_run_id = os.environ.get("GITHUB_RUN_ID")
    issue_request = {
        "run_id": run_id,
        "timestamp": payload.get("timestamp"),
        "packages": entries,
        "policy": {
            "unknown_severity": {
                "labels": _policy_string_list(unknown_policy.get("labels")),
                "assignees": _policy_string_list(unknown_policy.get("assignees")),
                "owner": str(unknown_policy.get("owner") or "").strip() or None,
            }
        },
        "durable_pr": {"url": pr_url} if pr_url else {},
        "action_url": f"{server_url}/{repo}/actions/runs/{gh_run_id}" if gh_run_id else None,
    }
    request_file = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            prefix="sentinel-unknown-severity-",
            suffix=".json",
            delete=False,
            encoding="utf-8",
        ) as handle:
            handle.write(json.dumps(issue_request))
            request_file = Path(handle.name)
        completed = run_command(
            [str(script), "sync", "--request", str(request_file), "--repo", repo],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "GITHUB_TOKEN": token_value},
        )
    except OSError as exc:
        warnings.append(f"{prefix}; failed to run escalation script ({exc}).")
        return None
    finally:
        if request_file and request_file.exists():
            request_file.unlink()

    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        reason = detail[-1][:160] if detail else f"exit {completed.returncode}"
        warnings.append(f"{prefix}; escalation issue sync failed: {reason}")
        return None

    result: Dict[str, Any] = {}
    for line in (completed.stdout or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                result = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    number = result.get("issue_number")
    if not isinstance(number, int) or number <= 0:
        warnings.append(f"{prefix}; escalation issue sync returned no issue number.")
        return None
    action = "created" if result.get("status") == "created" else "updated"
    warnings.append(f"{prefix}; escalation issue #{number} {action}.")
    return number


issue_number: Optional[int] = None
if unknown_entries:
    issue_number = sync_unknown_severity_issue(unknown_entries)

summary = {
    "resolved": resolved_entries,
    "skipped": skipped_entries,
    "unresolved": unresolved_entries,
    "annotations": annotations,
}

unknown_rollup = {
    "issue_number": issue_number,
    "items": unknown_entries,
    "run_id": run_id,
}

pr_body_update: Optional[Dict[str, Any]] = None

if render_pr:
    pr_tables = render_pr.build_pr_tables(
        resolved_entries,
        skipped_entries,
        list(unresolved_entries) + list(unknown_entries),
        dependency_updates,
    )
    pr_section = render_pr.render_run_section(
        run_id=run_id,
        timestamp=payload.get("timestamp"),
        tables=pr_tables,
        annotations=annotations,
        warnings=warnings,
        ai_summary=ai_patch_result,
    )
    # Only record a run section when this run changed the durable PR.
    if pr_section and pr_number_actual and status not in {"unchanged", "rebased", "push-failed", "verification-blocked"}:
        token_value = resolve_pr_token(git_actor_payload)
        if token_value:
            try:
                api_url = os.environ.get("GITHUB_API_URL", "https://api.github.com")
                client = render_pr.GitHubClient(token=token_value, api_url=api_url)
                pr_record = client.get_pull_request(repo, pr_number_actual)
                existing_body = pr_record.get("body") or ""
                if existing_body.strip() in {
                    "",
                    "Automated Composer Sentinel security updates.",
                    "Automated Composer Sentinel security updates",
                }:
                    existing_body = ""
                new_body = render_pr.append_run_section(existing_body, pr_section)
                if new_body.strip() != existing_body.strip():
                    client.update_pull_request_body(repo, pr_number_actual, new_body)
                    pr_body_update = {"status": "updated", "length": len(new_body)}
                else:
                    pr_body_update = {"status": "noop", "length": len(existing_body)}
            except render_pr.GitHubError as exc:
                warnings.append(
                    f"Failed to update durable PR body via GitHub API (status {exc.status}): {str(exc)[:160]}"
                )
            except ValueError as exc:
                warnings.append(f"Failed to initialise GitHub client for PR update: {exc}")
            except Exception as exc:  # pragma: no cover - defensive
                warnings.append(f"Unexpected error updating durable PR body: {exc}")
        else:
            warnings.append("Unable to update durable PR body; no GitHub token available.")
else:
    def combine(label, items, formatter):
        return f"{label}: " + (", ".join(formatter(entry) for entry in items) if items else "None")

    pr_tables = {
        "resolved": combine(
            "Resolved advisories",
            resolved_entries,
            lambda entry: f"{entry['advisory_id']} ({entry['package']} → {entry['to_version']})",
        ),
        "skipped": combine(
            "Skipped advisories",
            skipped_entries,
            lambda entry: f"{entry['advisory_id']} ({entry.get('justification', '').strip() or 'pending justification'})",
        ),
        "unresolved": combine(
            "Unresolved advisories",
            unresolved_entries,
            lambda entry: f"{entry['advisory_id']} ({entry['package']}, {entry.get('severity', 'unknown')})",
        ),
        "unknown": combine(
            "Unknown severity advisories",
            unknown_entries,
            lambda entry: f"{entry['advisory_id']} (recommended: {entry['recommended']})",
        ),
        "dependency_updates": combine(
            "Dependency updates",
            dependency_updates,
            lambda entry: f"{entry['package']} {entry.get('from_version', '')} → {entry.get('to_version', '')}",
        ),
    }
    pr_section = None

response = {
    "pr": {
        "number": pr_number,
        "branch": branch_name,
        "base": durable_pr_base,
        "status": status,
        "url": pr_url,
        "title": pr_title,
    },
    "summary": summary,
    "unknown_severity": unknown_rollup,
    "warnings": warnings,
    "pr_tables": pr_tables,
    "dependency_updates": dependency_updates,
}

if verification_payload is not None:
    response["verification"] = verification_payload

if parent_mappings:
    response["parent_mappings"] = parent_mappings

if pr_section:
    response["pr_body_section"] = pr_section
    if pr_body_update:
        response["pr_body_update"] = pr_body_update

if runtime_info:
    response["runtime"] = runtime_info

if ai_patch_result is not None:
    response["ai_patch_recovery"] = ai_patch_result

try:
    write_step_summary(response)
except Exception as exc:  # pragma: no cover - safety
    print(f"::warning::Failed to write run summary: {exc}", file=sys.stderr)

print(json.dumps(response))

if abandoned_failure:
    print(
        "::error::Abandoned packages detected and mode.abandoned is 'fail': "
        + ", ".join(sorted(abandoned_packages)),
        file=sys.stderr,
    )
    sys.exit(1)
PY
