import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "patch-failure"


def _write_mock_response(path: Path) -> None:
    payload = {
        "summary": {
            "status": "Success",
            "findings": [
                "Confirmed upstream patch was merged",
                "Applied updated patch before retry",
            ],
            "links": [
                {
                    "url": "https://www.drupal.org/project/drupal/issues/123",
                    "purpose": "Evidence of merged patch",
                }
            ],
            "manual_follow_up": [],
        },
        "candidate": {
            "original_patch_url": "patches/outdated-example.patch",
            "replacement_patch_url": "patches/updated-example.patch",
            "requires_major_change": False,
            "verification_notes": "Drupal 10.x compatible patch located on Drupal.org",
            "composer_commands": [
                "composer install --no-progress --no-ansi"
            ],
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

if grep -q "patches/updated-example.patch" composer.json; then
  echo "Composer install succeeded" >&2
  exit 0
fi

echo "Cannot apply patch outdated-example" >&2
exit 1
""".format(workspace=expected_workspace),
        encoding="utf-8",
    )
    composer_path.chmod(0o755)
    return composer_path


def test_ai_patch_recovery_success(tmp_path):
    workspace = tmp_path / "workspace"
    shutil.copytree(FIXTURE, workspace)

    # Provide the updated patch that the AI helper is expected to discover.
    updated_patch = workspace / "patches" / "updated-example.patch"
    updated_patch.write_text(
        """diff --git a/packages/example-module/src/Example.php b/packages/example-module/src/Example.php
index 1111111..2222222 100644
--- a/packages/example-module/src/Example.php
+++ b/packages/example-module/src/Example.php
@@ -5,7 +5,7 @@ final class Example
     public static function message(): string
     {
-        return 'legacy value';
+        return 'current value';
     }
 }
""",
        encoding="utf-8",
    )

    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _create_mock_composer(bin_dir, workspace)

    response_path = tmp_path / "mock-response.json"
    _write_mock_response(response_path)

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

    composer_json = json.loads((workspace / "composer.json").read_text(encoding="utf-8"))
    patches = composer_json["extra"]["patches"]["sentinel/example-module"]
    assert any(
        "patches/updated-example.patch" in url for url in patches.values()
    ), patches

    summary_output = summary_path.read_text(encoding="utf-8")
    assert "AI Patch Recovery: Success" in summary_output
    assert "Evidence Links" in summary_output
    assert "https://www.drupal.org/project/drupal/issues/123" in summary_output

    log_path = runner_temp / "sentinel-ai-log.jsonl"
    assert log_path.exists()
    log_lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert log_lines, "Expected investigation log entries"
    assert any("retry-composer" in line for line in log_lines)
