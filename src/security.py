"""Shared security helpers for Composer Sentinel.

Centralised validation routines used by entrypoint, sentinel, automerge, and
sync scripts to avoid duplicating allowlist patterns and credential helpers.
"""

from __future__ import annotations

import base64
import re
import sys
from typing import Optional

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


def build_auth_header(token: str) -> str:
    """Build an ``http.extraheader`` value for git CLI credential passing.

    Returns a string suitable for ``git -c http.https://github.com/.extraheader=<value>``.
    """
    auth_value = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return f"AUTHORIZATION: basic {auth_value}"


def git_push_with_token(
    cmd_prefix: list[str],
    token: str,
    extra_args: Optional[list[str]] = None,
) -> list[str]:
    """Return a ``git push`` command list with credential extraheader injected.

    *cmd_prefix* is typically ``["git"]``.  *extra_args* are appended after
    ``push`` (e.g. ``["--force-with-lease", "origin", branch]``).
    """
    header = build_auth_header(token)
    parts = list(cmd_prefix) + [
        "-c",
        f"http.https://github.com/.extraheader={header}",
        "push",
    ]
    if extra_args:
        parts.extend(extra_args)
    return parts


# ---------------------------------------------------------------------------
# GITHUB_OUTPUT sanitisation
# ---------------------------------------------------------------------------


def sanitize_output_value(value: str) -> str:
    """Strip characters that could break ``GITHUB_OUTPUT`` delimiters."""
    return value.replace("\n", "").replace("\r", "")
