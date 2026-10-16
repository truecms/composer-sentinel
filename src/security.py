"""Shared security helpers for Composer Sentinel.

Centralised validation routines used by entrypoint, sentinel, automerge, and
sync scripts to avoid duplicating allowlist patterns and credential helpers.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
from typing import Dict, Iterable, List, Mapping, Optional, TextIO

from sentinel_proc import run_command  # type: ignore

# ---------------------------------------------------------------------------
# Token environment variable allowlist
# ---------------------------------------------------------------------------

ALLOWED_TOKEN_ENV_PATTERN = re.compile(
    r"^(GITHUB_TOKEN|COMPOSER_SENTINEL_TOKEN|SENTINEL_[A-Z_]+_TOKEN)$"
)


def is_allowed_token_env(name: str) -> bool:
    """Return True when *name* matches the token env-var allowlist."""
    return bool(ALLOWED_TOKEN_ENV_PATTERN.match(name))


# ---------------------------------------------------------------------------
# Repository name validation
# ---------------------------------------------------------------------------

REPO_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")


def validate_repo(repo: str) -> None:
    """Exit with an error if *repo* is not a valid ``owner/name`` string."""
    if not REPO_NAME_RE.match(repo):
        raise SystemExit(f"Invalid GITHUB_REPOSITORY format: {repo!r}")


def is_valid_repo(repo: str) -> bool:
    """Return True when *repo* matches the ``owner/name`` pattern."""
    return bool(REPO_NAME_RE.match(repo))


# ---------------------------------------------------------------------------
# Git credential helper
# ---------------------------------------------------------------------------


GITHUB_EXTRAHEADER_KEY = "http.https://github.com/.extraheader"


def basic_auth_value(token: str) -> str:
    """Return the base64 ``x-access-token:<token>`` value used for HTTP basic auth."""
    return base64.b64encode(f"x-access-token:{token}".encode()).decode()


def build_auth_header(token: str) -> str:
    """Build an ``AUTHORIZATION`` header value for git's ``http.extraheader``.

    Never pass the result on a command line; use :func:`git_auth_env` instead.
    """
    return f"AUTHORIZATION: basic {basic_auth_value(token)}"


def git_auth_env(token: str, base_env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """Return an environment that authenticates git to github.com via *token*.

    The credential is supplied through ``GIT_CONFIG_COUNT`` /
    ``GIT_CONFIG_KEY_<n>`` / ``GIT_CONFIG_VALUE_<n>`` so it never appears in
    the process argument list (and therefore never in ``CalledProcessError``
    messages or tracebacks). Existing ``GIT_CONFIG_*`` entries are preserved.
    """
    env = dict(os.environ if base_env is None else base_env)
    try:
        index = int(env.get("GIT_CONFIG_COUNT", "0") or "0")
    except ValueError:
        index = 0
    env[f"GIT_CONFIG_KEY_{index}"] = GITHUB_EXTRAHEADER_KEY
    env[f"GIT_CONFIG_VALUE_{index}"] = build_auth_header(token)
    env["GIT_CONFIG_COUNT"] = str(index + 1)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _secret_variants(token: str) -> List[str]:
    variants = [
        token,
        basic_auth_value(token),
        base64.b64encode(token.encode()).decode(),
    ]
    return [v for v in variants if v]


def mask_secret(token: Optional[str], stream: Optional[TextIO] = None) -> None:
    """Register *token* and its derived base64 forms with ``::add-mask::``.

    GitHub masks the raw secret automatically but not the base64 encoding
    used in the basic auth header, so register both as defence in depth.
    """
    # Outside GitHub Actions nothing consumes ::add-mask::, so printing it
    # would write the raw secret to the console instead of hiding it.
    if not token or os.environ.get("GITHUB_ACTIONS") != "true":
        return
    out = stream or sys.stderr
    for value in _secret_variants(token):
        print(f"::add-mask::{value}", file=out, flush=True)


def git_push(
    args: List[str],
    token: str,
    *,
    cwd: str,
    check: bool = False,
) -> subprocess.CompletedProcess:
    """Run ``git push <args>`` authenticated via environment, never argv.

    Output is captured and redacted. On failure with ``check=True`` a
    ``CalledProcessError`` is raised whose command line and stderr contain
    no credentials.
    """
    cmd = ["git", "push", *args]
    proc = run_command(
        cmd,
        cwd=cwd,
        env=git_auth_env(token),
        capture_output=True,
        text=True,
        check=False,
    )
    stdout = redact(proc.stdout, [token])
    stderr = redact(proc.stderr, [token])
    result = subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
    if check and proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, cmd, output=stdout, stderr=stderr)
    return result


# ---------------------------------------------------------------------------
# Log redaction
# ---------------------------------------------------------------------------

_REDACTED = "***"
_GENERIC_SECRET_PATTERNS = [
    re.compile(r"(?i)(authorization:\s*(?:basic|bearer|token)\s+)\S+"),
    re.compile(r"(?i)(x-access-token:)[^@\s]+"),
    re.compile(r"(https?://)[^/@\s:]+:[^/@\s]+@"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
]


def redact(text: Optional[str], secrets: Iterable[Optional[str]] = ()) -> str:
    """Remove *secrets* (and their base64 forms) plus known token shapes from *text*."""
    if not text:
        return ""
    result = str(text)
    for secret in secrets:
        if not secret:
            continue
        for value in sorted(_secret_variants(secret), key=len, reverse=True):
            result = result.replace(value, _REDACTED)
    for pattern in _GENERIC_SECRET_PATTERNS:
        if pattern.groups:
            result = pattern.sub(lambda m: m.group(1) + _REDACTED, result)
        else:
            result = pattern.sub(_REDACTED, result)
    return result


def describe_process_failure(
    returncode: Optional[int],
    stderr: Optional[str],
    secrets: Iterable[Optional[str]] = (),
    *,
    limit: int = 500,
) -> str:
    """Return a log-safe ``exit <n>: <stderr>`` summary for a failed command.

    Use this instead of interpolating ``CalledProcessError`` (whose string
    form embeds the full command line) into log output.
    """
    detail = redact((stderr or "").strip(), secrets)
    if len(detail) > limit:
        detail = detail[:limit] + "..."
    summary = f"exit {returncode}"
    return f"{summary}: {detail}" if detail else summary


def describe_exception(exc: BaseException, secrets: Iterable[Optional[str]] = ()) -> str:
    """Log-safe description of *exc*; never includes a subprocess command line."""
    if isinstance(exc, subprocess.CalledProcessError):
        stderr = exc.stderr if isinstance(exc.stderr, str) else None
        return describe_process_failure(exc.returncode, stderr, secrets)
    return redact(str(exc), secrets)


# ---------------------------------------------------------------------------
# Composer environment
# ---------------------------------------------------------------------------

_SENSITIVE_ENV_RE = re.compile(
    r"(?i)(^|_)(TOKEN|PASSWORD|SECRET|PAT|API_KEY)$|^GIT_CONFIG_|^GIT_ASKPASS$"
)
# Composer reads registry credentials from COMPOSER_AUTH; keep it.
_COMPOSER_ENV_KEEP = {"COMPOSER_AUTH"}


def composer_env(base_env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """Return a copy of the environment with push/API tokens removed.

    Composer may execute third-party plugin code, so it must not inherit
    ``GITHUB_TOKEN``, ``COMPOSER_SENTINEL_TOKEN`` or any other ``*_TOKEN`` /
    ``*_PASSWORD`` / ``*_SECRET`` / ``*_API_KEY`` variables.
    """
    env = dict(os.environ if base_env is None else base_env)
    return {
        key: value
        for key, value in env.items()
        if key in _COMPOSER_ENV_KEEP or not _SENSITIVE_ENV_RE.search(key)
    }


# ---------------------------------------------------------------------------
# GITHUB_OUTPUT sanitisation
# ---------------------------------------------------------------------------


def sanitize_output_value(value: str) -> str:
    """Strip characters that could break ``GITHUB_OUTPUT`` delimiters."""
    return value.replace("\n", "").replace("\r", "")
