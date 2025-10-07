import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "patch-failure"


def _create_fail_fast_composer(bin_dir: Path, expected_workspace: Path) -> Path:
    composer_path = bin_dir / "composer"
    composer_path.write_text(
        """#!/usr/bin/env bash
set -euo pipefail

echo "Composer should not be invoked when OPENAI_API_KEY is missing" >&2
exit 99
""",
        encoding="utf-8",
    )
    composer_path.chmod(0o755)
    return composer_path


def test_ai_patch_recovery_skips_without_api_key(tmp_path):
    workspace = tmp_path / "workspace"
    shutil.copytree(FIXTURE, workspace)

    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _create_fail_fast_composer(bin_dir, workspace)

    summary_path = tmp_path / "summary.md"

    env = {**os.environ}
    env.pop("OPENAI_API_KEY", None)
    env["RUNNER_TEMP"] = str(runner_temp)
    env["GITHUB_STEP_SUMMARY"] = str(summary_path)
    env["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"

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
    assert "OPENAI_API_KEY" in result.stdout or "OPENAI_API_KEY" in result.stderr

    composer_json = json.loads((workspace / "composer.json").read_text(encoding="utf-8"))
    patches = composer_json["extra"]["patches"]["sentinel/example-module"]
    assert any(
        "patches/outdated-example.patch" in url for url in patches.values()
    ), patches

    summary_output = summary_path.read_text(encoding="utf-8")
    assert "AI Patch Recovery: Skipped (No API Key)" in summary_output
    assert "Provide OPENAI_API_KEY" in summary_output or "No API key" in summary_output

    log_path = runner_temp / "sentinel-ai-log.jsonl"
    assert not log_path.exists(), "AI log should not be created when skipping"
