import json
import os
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "unknown-severity-run.json"
ENTRYPOINT = ROOT / "entrypoint.sh"


def _env_without_tokens(**extra):
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"GITHUB_TOKEN", "COMPOSER_SENTINEL_TOKEN"}
    }
    env.update(extra)
    return env


def test_unknown_severity_without_token_reports_no_issue(tmp_path):
    summary_path = tmp_path / "summary.md"
    env = _env_without_tokens(GITHUB_STEP_SUMMARY=str(summary_path))

    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel", "--request", str(FIXTURE), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)

    rollup = payload["unknown_severity"]
    # No issue was synced, so no issue number may be reported.
    assert rollup["issue_number"] is None
    assert len(rollup["items"]) == 1
    assert payload["pr"]["number"] is None

    warning_messages = payload["warnings"]
    unknown_warnings = [m for m in warning_messages if "unknown severity" in m.lower()]
    assert unknown_warnings, warning_messages
    assert all("issue not updated" in m for m in unknown_warnings), unknown_warnings
    assert not any("escalation issue updated" in m for m in warning_messages)

    summary_text = summary_path.read_text(encoding="utf-8")
    assert "### Manual Review Required" in summary_text
    assert "vendor/legacy-lib: GHSA-1111-2222-3333" in summary_text
    assert "recommended manual" in summary_text
    assert "escalation #" not in summary_text


def test_unknown_severity_invokes_escalation_script(tmp_path):
    # Run a copy of src/ whose escalation script is a stub that records its
    # input and reports a created issue.
    src_copy = tmp_path / "src"
    shutil.copytree(ROOT / "src", src_copy)
    record_path = tmp_path / "escalation-request.json"
    repo_path = tmp_path / "escalation-repo"
    stub = src_copy / "null_severity_issue.sh"
    stub.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
[[ "$1" == "sync" ]] || exit 64
shift
while [[ $# -gt 0 ]]; do
  case "$1" in
    --request) cp "$2" "{record_path}"; shift 2 ;;
    --repo) echo "$2" > "{repo_path}"; shift 2 ;;
    *) shift ;;
  esac
done
[[ -n "${{GITHUB_TOKEN:-}}" ]] || exit 65
echo '{{"status": "created", "issue_number": 4242}}'
""",
        encoding="utf-8",
    )
    stub.chmod(0o755)

    env = _env_without_tokens(GITHUB_TOKEN="test-token", SENTINEL_SKIP_RUNTIME_INSTALL="1")
    result = subprocess.run(
        [str(src_copy / "sentinel.sh"), "--request", str(FIXTURE), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])

    assert payload["unknown_severity"]["issue_number"] == 4242
    assert any(
        "escalation issue #4242 created" in m for m in payload["warnings"]
    ), payload["warnings"]

    request = json.loads(record_path.read_text(encoding="utf-8"))
    assert [item["advisory_id"] for item in request["packages"]] == ["GHSA-1111-2222-3333"]
    assert repo_path.read_text(encoding="utf-8").strip() == "truecms/example"


def _write_policy(tmp_path, body):
    policy = tmp_path / "policy.yml"
    policy.write_text(body, encoding="utf-8")
    request = json.loads(FIXTURE.read_text(encoding="utf-8"))
    request["policy_path"] = str(policy)
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    return request_path


def _stub_escalation(tmp_path):
    src_copy = tmp_path / "src"
    shutil.copytree(ROOT / "src", src_copy)
    record_path = tmp_path / "escalation-request.json"
    stub = src_copy / "null_severity_issue.sh"
    stub.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
shift
while [[ $# -gt 0 ]]; do
  case "$1" in
    --request) cp "$2" "{record_path}"; shift 2 ;;
    *) shift ;;
  esac
done
echo '{{"status": "updated", "issue_number": 77}}'
""",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return src_copy, record_path


def test_unknown_severity_issue_respects_create_issue_false(tmp_path):
    request_path = _write_policy(tmp_path, "unknown_severity:\n  create_issue: false\n")
    src_copy, record_path = _stub_escalation(tmp_path)
    env = _env_without_tokens(GITHUB_TOKEN="test-token", SENTINEL_SKIP_RUNTIME_INSTALL="1")
    result = subprocess.run(
        [str(src_copy / "sentinel.sh"), "--request", str(request_path), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["unknown_severity"]["issue_number"] is None
    assert not record_path.exists()
    assert any("disabled by policy" in m for m in payload["warnings"]), payload["warnings"]


def test_unknown_severity_issue_passes_policy_labels_and_owner(tmp_path):
    request_path = _write_policy(
        tmp_path,
        "unknown_severity:\n"
        "  create_issue: true\n"
        "  labels: [triage, deps]\n"
        "  assignees: [octocat]\n"
        "  owner: \"@security-team\"\n",
    )
    src_copy, record_path = _stub_escalation(tmp_path)
    env = _env_without_tokens(GITHUB_TOKEN="test-token", SENTINEL_SKIP_RUNTIME_INSTALL="1")
    result = subprocess.run(
        [str(src_copy / "sentinel.sh"), "--request", str(request_path), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["unknown_severity"]["issue_number"] == 77
    sent = json.loads(record_path.read_text(encoding="utf-8"))["policy"]["unknown_severity"]
    assert sent == {"labels": ["triage", "deps"], "assignees": ["octocat"], "owner": "@security-team"}
