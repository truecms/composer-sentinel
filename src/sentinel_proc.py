"""Subprocess helper that applies per-command timeouts.

Every external command Composer Sentinel runs goes through ``run_command`` so a
hung Composer resolve, git fetch or apt mirror cannot stall a workflow until the
job-level limit. Defaults can be overridden with environment variables:

- ``SENTINEL_TIMEOUT_COMPOSER`` (default 900 seconds)
- ``SENTINEL_TIMEOUT_GIT`` (default 300 seconds)
- ``SENTINEL_TIMEOUT_APT`` (default 600 seconds)
- ``SENTINEL_TIMEOUT_DEFAULT`` (default 120 seconds, any other command)

A value of ``0`` disables the timeout for that command kind.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

TIMEOUT_EXIT_CODE = 124

# Distinguishes "no timeout argument" from an explicit ``None`` (no limit).
_UNSET: Any = object()

DEFAULT_TIMEOUTS = {
    "composer": 900.0,
    "git": 300.0,
    "apt": 600.0,
    "default": 120.0,
}

_KIND_BY_BINARY = {
    "composer": "composer",
    "git": "git",
    "apt-get": "apt",
    "apt": "apt",
}


def command_kind(cmd: Sequence[str]) -> str:
    if not cmd:
        return "default"
    return _KIND_BY_BINARY.get(Path(str(cmd[0])).name, "default")


def command_timeout(cmd: Sequence[str]) -> Optional[float]:
    """Return the timeout in seconds for ``cmd`` or ``None`` when disabled."""
    kind = command_kind(cmd)
    default = DEFAULT_TIMEOUTS[kind]
    raw = (os.environ.get(f"SENTINEL_TIMEOUT_{kind.upper()}") or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        print(
            f"::warning::Ignoring invalid SENTINEL_TIMEOUT_{kind.upper()}={raw!r}; using {int(default)}s",
            file=sys.stderr,
        )
        return default
    return value if value > 0 else None


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def run_command(
    cmd: Sequence[str],
    *,
    check: bool = False,
    timeout: Any = _UNSET,
    **kwargs: Any,
) -> subprocess.CompletedProcess:
    """Run ``cmd`` with a timeout, mapping expiry onto the normal error paths.

    On timeout a ``::warning::`` is emitted and the call behaves like a command
    that exited with status 124: ``CalledProcessError`` when ``check`` is true,
    otherwise a ``CompletedProcess`` with that return code.
    """
    effective = command_timeout(cmd) if timeout is _UNSET else timeout
    try:
        return subprocess.run(list(cmd), check=check, timeout=effective, **kwargs)
    except subprocess.TimeoutExpired as exc:
        label = " ".join(str(part) for part in cmd[:3])
        message = f"Command '{label}' timed out after {int(effective or 0)}s"
        print(f"::warning::{message}", file=sys.stderr, flush=True)
        stdout = _as_text(exc.stdout)
        stderr = (_as_text(exc.stderr) + "\n" + message).strip()
        if kwargs.get("text") or kwargs.get("universal_newlines"):
            out_val: Any = stdout
            err_val: Any = stderr
        else:
            out_val = stdout.encode("utf-8")
            err_val = stderr.encode("utf-8")
        if check:
            raise subprocess.CalledProcessError(
                TIMEOUT_EXIT_CODE, list(cmd), output=out_val, stderr=err_val
            ) from exc
        return subprocess.CompletedProcess(list(cmd), TIMEOUT_EXIT_CODE, out_val, err_val)


def ai_recovery_timeout() -> Optional[float]:
    """Timeout for one AI patch recovery session (``SENTINEL_TIMEOUT_AI_RECOVERY``, default 1800s)."""
    raw = (os.environ.get("SENTINEL_TIMEOUT_AI_RECOVERY") or "").strip()
    if not raw:
        return 1800.0
    try:
        value = float(raw)
    except ValueError:
        return 1800.0
    return value if value > 0 else None
