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
import subprocess
import sys
from pathlib import Path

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
composer_audit = payload.get("composer_audit", {})
renovate_mode = payload.get("renovate_guard_mode", "off")
renovate_signals = payload.get("renovate_signals", {})
sync = payload.get("sync", {})

suffix = repo.split("/")[-1]
durable_pr_payload = payload.get("durable_pr", {})
branch_name = durable_pr_payload.get("branch") or f"security/{suffix}"
pr_number = durable_pr_payload.get("number") or int(hashlib.sha256(run_id.encode()).hexdigest()[:6], 16) % 9000 + 100
pr_url = durable_pr_payload.get("url")

resolved_entries = [
    {
        "package": advisory.get("package", ""),
        "advisory_id": advisory.get("advisory_id", ""),
        "from_version": advisory.get("current_version", ""),
        "to_version": advisory.get("target_version", ""),
        "severity": advisory.get("severity", "unknown") or "unknown",
        "rationale": "Updated via Composer Sentinel",
    }
    for advisory in composer_audit.get("advisories", [])
]

skipped_entries = [
    {
        "package": skipped.get("package", ""),
        "advisory_id": skipped.get("advisory_id", ""),
        "reason": skipped.get("reason", "policy-exclusion"),
        "justification": skipped.get("justification", ""),
    }
    for skipped in composer_audit.get("skipped", [])
]

unknown_entries = [
    {
        "package": item.get("package", ""),
        "advisory_id": item.get("advisory_id", ""),
        "notes": item.get("notes", "Needs review"),
        "recommended": item.get("recommended_fix")
        or item.get("recommended")
        or "manual",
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
warnings = []

if sync_status == "conflict":
    annotations = [
        f"Rebase from {production_branch} blocked by conflicts",
        "Manual rebase required before rerunning Composer Sentinel",
    ]
    warnings.append(
        "Merge conflicts detected while rebasing from production; resolve conflicts on the durable security branch and rerun Sentinel."
    )
    resolved_entries = []
    skipped_entries = []
    unknown_entries = []
elif sync_status == "fast-forward":
    annotations = [
        f"Rebase from {production_branch} completed",
        "Branch fast-forwarded to latest production commit",
    ]
else:
    annotations = [f"Rebase from {production_branch} completed"]

if skipped_entries:
    annotations.append("Policy exclusions documented in summary and PR body")

if unknown_entries:
    warnings.append("Unknown severity advisories detected; escalation issue updated.")

open_prs = renovate_signals.get("open_prs", [])
guard_info = None
guard_script = src_dir / "renovate_guard.sh" if src_dir else None
if guard_script and guard_script.exists():
    signals_path = None
    if renovate_signals:
        tmp_path = Path.cwd() / "sentinel-renovate-signals.json"
        tmp_path.write_text(json.dumps(renovate_signals))
        signals_path = tmp_path

    try:
        args = [str(guard_script), "check", "--mode", renovate_mode]
        if signals_path:
            args.extend(["--signals", str(signals_path)])
        completed = subprocess.run(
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

status = "updated" if (resolved_entries or skipped_entries or unknown_entries) else "unchanged"
status_override = None
if isinstance(durable_pr_payload, dict):
    status_override = durable_pr_payload.get("status")
if status_override:
    status = status_override

issue_number = 0
if unknown_entries:
    issue_number = int(hashlib.sha256((run_id + "issue").encode()).hexdigest()[:6], 16) % 9000 + 500

summary = {
    "resolved": resolved_entries,
    "skipped": skipped_entries,
    "annotations": annotations,
}

unknown_rollup = {
    "issue_number": issue_number,
    "items": unknown_entries,
    "run_id": run_id,
}

if render_pr:
    pr_tables = render_pr.build_pr_tables(
        resolved_entries,
        skipped_entries,
        unknown_entries,
    )
    pr_section = render_pr.render_run_section(
        run_id=run_id,
        timestamp=payload.get("timestamp"),
        tables=pr_tables,
        annotations=annotations,
        warnings=warnings,
    )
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
        "unknown": combine(
            "Unknown severity advisories",
            unknown_entries,
            lambda entry: f"{entry['advisory_id']} (recommended: {entry['recommended']})",
        ),
    }
    pr_section = None

response = {
    "pr": {
        "number": pr_number,
        "branch": branch_name,
        "status": status,
        "url": pr_url,
    },
    "summary": summary,
    "unknown_severity": unknown_rollup,
    "warnings": warnings,
    "pr_tables": pr_tables,
}

if pr_section:
    response["pr_body_section"] = pr_section

print(json.dumps(response))
PY
