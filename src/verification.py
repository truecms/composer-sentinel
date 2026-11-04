"""Durable record of the latest Sentinel audit verification on the durable PR.

The Sentinel run and the automerge run are separate workflow runs, so the
verification result is stored in the durable PR body as a hidden marker bound
to the head commit SHA that was audited::

    <!-- composer-sentinel-verification: {"head": "<sha>", "run_id": "...", "status": "passed"} -->

Automerge only merges when exactly one marker is present, its status is
``passed`` and its head SHA equals the PR head it is about to merge. A failed
verification, a missing marker, several markers or a head pushed after the
last verification all keep the PR out of automerge until a later Sentinel run
verifies the current head.

Each Sentinel run that finds an open durable PR first replaces the marker with
a ``pending`` one and reads it back before auditing anything. The final
``passed`` or ``failed`` record replaces that pending marker, so if the final
write fails the PR stays blocked rather than keeping an earlier ``passed``.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional

MARKER_PREFIX = "<!-- composer-sentinel-verification: "
MARKER_SUFFIX = " -->"
STATUS_PASSED = "passed"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"
STATUS_PENDING = "pending"

_MARKER_RE = re.compile(re.escape(MARKER_PREFIX) + r"(\{[^\n]*?\})" + re.escape(MARKER_SUFFIX))
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def render_marker(status: str, head_sha: str, run_id: str) -> str:
    data = {"head": head_sha, "run_id": str(run_id), "status": status}
    return MARKER_PREFIX + json.dumps(data, sort_keys=True) + MARKER_SUFFIX


def upsert_marker(body: Optional[str], marker: str) -> str:
    """Replace every existing marker in ``body`` with ``marker``."""
    text = _MARKER_RE.sub("", body or "").rstrip()
    return f"{text}\n\n{marker}\n" if text else f"{marker}\n"


def has_marker(body: Optional[str], marker: str) -> bool:
    """True when ``body`` carries exactly one marker and it is ``marker``."""
    matches = _MARKER_RE.findall(body or "")
    return len(matches) == 1 and MARKER_PREFIX + matches[0] + MARKER_SUFFIX == marker


def parse_marker(body: Optional[str]) -> Optional[Dict[str, Any]]:
    """Return the single marker in ``body``; None when absent, invalid or repeated."""
    matches = _MARKER_RE.findall(body or "")
    if len(matches) != 1:
        return None
    try:
        data = json.loads(matches[0])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def merge_refusal(body: Optional[str], head_sha: Optional[str]) -> Optional[str]:
    """Return why automerge must not merge ``head_sha``, or None when verified."""
    markers = _MARKER_RE.findall(body or "")
    if not markers:
        return "Composer Sentinel has not recorded an audit verification for this pull request"
    if len(markers) > 1:
        return "Pull request body contains more than one Composer Sentinel verification record"
    data = parse_marker(body)
    if data is None:
        return "Composer Sentinel verification record is malformed"
    status = data.get("status")
    if status != STATUS_PASSED:
        return f"Latest Composer Sentinel audit verification did not pass (status '{status}')"
    recorded = str(data.get("head") or "").lower()
    if not _SHA_RE.match(recorded) or not isinstance(head_sha, str) or recorded != head_sha.lower():
        return (
            f"Head {str(head_sha or 'unknown')[:12]} has not been verified by Composer Sentinel "
            f"(last verified {recorded[:12] or 'unknown'})"
        )
    return None


__all__ = [
    "STATUS_FAILED",
    "STATUS_PASSED",
    "STATUS_PENDING",
    "STATUS_SKIPPED",
    "has_marker",
    "merge_refusal",
    "parse_marker",
    "render_marker",
    "upsert_marker",
]
