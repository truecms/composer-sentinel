import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "patch-failure"


def _write_manual_response(path: Path) -> None:
    payload = {
        "summary": {
            "status": "Manual Follow-up Needed",
            "findings": [
                "Updated patch requires major-version upgrade",
                "Automation halted before modifying composer.json",
            ],
            "links": [
                {
                    "url": "https://www.drupal.org/project/drupal/issues/456",
                    "purpose": "Patch discussion indicating major bump",
                }
            ],
            "manual_follow_up": [
                "Coordinate with maintainers to obtain a major-compatible patch.",
            ],
        },
        "candidate": {
            "original_patch_url": "patches/outdated-example.patch",
            "replacement_patch_url": None,
            "requires_major_change": True,
            "verification_notes": "Latest patch targets Drupal 11.x",
            "composer_commands": [],
        },
    }

    path.write_text(json.dumps(payload), encoding="utf-8")


def _create_mock_composer(bin_dir: Path, expected_workspace: Path) -> Path:
    composer_path = bin_dir / "composer"
    composer_path.write_text(
        """#!/usr/bin/env bash
set -euo pipefail

if [[ "$PWD" != "{workspace}" ]]; then
  echo "Unexpected working directory: $PWD" >&2
  exit 2
fi

echo "Composer invoked" >&2
exit 0
""".format(workspace=expected_workspace),
        encoding="utf-8",
    )
    composer_path.chmod(0o755)
    return composer_path


def test_ai_patch_recovery_manual_needed(tmp_path):
    workspace = tmp_path / "workspace"
    shutil.copytree(FIXTURE, workspace)

    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _create_mock_composer(bin_dir, workspace)

    response_path = tmp_path / "manual-response.json"
    _write_manual_response(response_path)

    summary_path = tmp_path / "summary.md"

    env = {
        **os.environ,
        "OPENAI_API_KEY": "test-key",
        "RUNNER_TEMP": str(runner_temp),
        "GITHUB_STEP_SUMMARY": str(summary_path),
        "SENTINEL_AI_PATCH_MOCK_RESPONSE_PATH": str(response_path),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
    }

    command = [
        sys.executable,
        "-m",
        "ai_patch_recovery",
        "--workspace",
        str(workspace),
        "--composer-command",
        "composer install --no-progress --no-ansi",
        "--failure-signature",
        "patch-failure-hash",
        "--session-id",
        str(uuid4()),
    ]

    result = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr

    # Verify composer.json still references the outdated patch (no automated edits).
    composer_json = json.loads((workspace / "composer.json").read_text(encoding="utf-8"))
    patches = composer_json["extra"]["patches"]["sentinel/example-module"]
    assert any(
        "patches/outdated-example.patch" in url for url in patches.values()
    ), patches

    summary_output = summary_path.read_text(encoding="utf-8")
    assert "AI Patch Recovery: Manual Follow-up Needed" in summary_output
    assert "### Follow-up Guidance" in summary_output
    assert "Coordinate with maintainers" in summary_output

    log_path = runner_temp / "sentinel-ai-log.jsonl"
    assert log_path.exists()
    log_lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert log_lines, "Expected log entries to be preserved"
