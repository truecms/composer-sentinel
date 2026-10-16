import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import sentinel_proc  # noqa: E402


def test_command_timeout_defaults_per_kind(monkeypatch):
    for kind in ("COMPOSER", "GIT", "APT", "DEFAULT"):
        monkeypatch.delenv(f"SENTINEL_TIMEOUT_{kind}", raising=False)
    assert sentinel_proc.command_timeout(["composer", "update"]) == 900
    assert sentinel_proc.command_timeout(["/usr/bin/git", "fetch"]) == 300
    assert sentinel_proc.command_timeout(["apt-get", "install"]) == 600
    assert sentinel_proc.command_timeout(["php", "--version"]) == 120


def test_command_timeout_env_override_and_disable(monkeypatch):
    monkeypatch.setenv("SENTINEL_TIMEOUT_COMPOSER", "42")
    monkeypatch.setenv("SENTINEL_TIMEOUT_GIT", "0")
    monkeypatch.setenv("SENTINEL_TIMEOUT_APT", "not-a-number")
    assert sentinel_proc.command_timeout(["composer"]) == 42
    assert sentinel_proc.command_timeout(["git"]) is None
    assert sentinel_proc.command_timeout(["apt-get"]) == 600


def test_run_command_timeout_returns_124(capsys):
    proc = sentinel_proc.run_command(
        [sys.executable, "-c", "import time; time.sleep(5)"],
        timeout=0.2,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == sentinel_proc.TIMEOUT_EXIT_CODE
    assert "timed out" in proc.stderr
    assert "::warning::" in capsys.readouterr().err


def test_run_command_timeout_raises_when_check():
    with pytest.raises(subprocess.CalledProcessError) as excinfo:
        sentinel_proc.run_command(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            timeout=0.2,
            check=True,
            capture_output=True,
            text=True,
        )
    assert excinfo.value.returncode == sentinel_proc.TIMEOUT_EXIT_CODE


def test_run_command_explicit_none_disables_timeout(monkeypatch):
    seen = {}

    def fake_run(cmd, check, timeout, **kwargs):
        seen["timeout"] = timeout
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(sentinel_proc.subprocess, "run", fake_run)
    sentinel_proc.run_command(["composer", "update"], timeout=None)
    assert seen["timeout"] is None
    sentinel_proc.run_command(["composer", "update"])
    assert seen["timeout"] == sentinel_proc.command_timeout(["composer", "update"])


def test_ai_recovery_timeout_zero_is_unlimited(monkeypatch):
    seen = {}

    def fake_run(cmd, check, timeout, **kwargs):
        seen["timeout"] = timeout
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setenv("SENTINEL_TIMEOUT_AI_RECOVERY", "0")
    monkeypatch.setattr(sentinel_proc.subprocess, "run", fake_run)
    assert sentinel_proc.ai_recovery_timeout() is None
    sentinel_proc.run_command(["python3", "-m", "ai_patch_recovery"], timeout=sentinel_proc.ai_recovery_timeout())
    assert seen["timeout"] is None
