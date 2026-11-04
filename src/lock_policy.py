"""Policy checks applied to composer.lock changes made by a Composer command.

``composer update --with-all-dependencies`` (and ``composer require``) can move
any package in the lockfile, not just the remediation targets. These helpers
compare the lockfile before and after a command so the caller can reject a
result that changes packages matched by ``filters.exclude_packages`` or exceeds
``mode.max_bump``.

Version changes are classified by the first changed component:

- ``major``: the major version differs (1.x -> 2.x);
- ``minor``: the minor version differs (1.1.x -> 1.2.x);
- ``patch``: any other change within the same major.minor line.

Downgrades are classified the same way as upgrades. Changes that cannot be
classified - branch versions such as ``dev-main``, a version whose source
reference moved, or a package added to or removed from the lockfile - are only
accepted when ``max_bump`` is ``major``, except that ``minor`` also accepts
added and removed packages (a new minor release may legitimately add or drop a
dependency).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import policy as sentinel_policy
from remediation import parse_version

BUMP_RANK = {"patch": 0, "minor": 1, "major": 2}


@dataclass(frozen=True)
class LockedPackage:
    version: str
    reference: str
    dev: bool


def _entry_problem(entry: object) -> Optional[str]:
    if not isinstance(entry, dict):
        return "an entry is not an object"
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        return "an entry has a missing or empty 'name'"
    version = entry.get("version")
    if not isinstance(version, str) or not version.strip():
        return f"'{name.strip()}' has a missing or non-string 'version'"
    for key in ("source", "dist"):
        origin = entry.get(key)
        if origin is None:
            continue
        if not isinstance(origin, dict) or not isinstance(origin.get("reference"), (str, type(None))):
            return f"'{name.strip()}' has an invalid '{key}'"
    return None


def read_locked_packages(lock_path: Path) -> Tuple[Optional[Dict[str, LockedPackage]], str]:
    """Return ``({name: LockedPackage}, "")`` for composer.lock, or ``(None, problem)``.

    A missing lockfile is an empty mapping. The lock must be a JSON object
    whose ``packages`` section is a list (``packages-dev`` may be absent, but
    when present it must be a list too); every entry must be an object with a
    non-empty ``name``, a non-empty string ``version`` and, when present,
    ``source``/``dist`` objects. Anything else - including a package listed
    twice - is reported instead of being skipped, so callers never mistake a
    lockfile they cannot inspect for an empty one.
    """
    if not lock_path.exists():
        return {}, ""
    try:
        data = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"cannot be read as JSON ({exc})"
    if not isinstance(data, dict):
        return None, "is not a JSON object"
    packages: Dict[str, LockedPackage] = {}
    for section in ("packages", "packages-dev"):
        if section == "packages-dev" and section not in data:
            continue
        entries = data.get(section)
        if not isinstance(entries, list):
            return None, f"'{section}' is missing or not a list"
        for entry in entries:
            problem = _entry_problem(entry)
            if problem:
                return None, f"'{section}': {problem}"
            name = entry["name"].strip().lower()
            if name in packages:
                return None, f"'{name}' is listed more than once"
            reference = ""
            for origin in (entry.get("source"), entry.get("dist")):
                if isinstance(origin, dict) and origin.get("reference"):
                    reference = origin["reference"]
                    break
            packages[name] = LockedPackage(
                version=entry["version"].strip(),
                reference=reference,
                dev=section == "packages-dev",
            )
    return packages, ""


def load_locked_packages(lock_path: Path) -> Optional[Dict[str, LockedPackage]]:
    """Return ``{name: LockedPackage}`` for composer.lock, or None if it is malformed.

    See ``read_locked_packages`` for what counts as malformed; callers refuse
    to accept a change they cannot inspect.
    """
    return read_locked_packages(lock_path)[0]


def dev_only_packages(lock_path: Path) -> List[str]:
    """Names listed only in ``packages-dev`` (required solely through require-dev)."""
    packages = load_locked_packages(lock_path) or {}
    return sorted(name for name, entry in packages.items() if entry.dev)


def classify_change(before: Optional[LockedPackage], after: Optional[LockedPackage]) -> Optional[str]:
    """Return the bump class of a package change, or None when unchanged.

    The result is ``patch``, ``minor``, ``major``, ``added``, ``removed`` or
    ``unclassified``.
    """
    if before is None and after is None:
        return None
    if before is None:
        return "added"
    if after is None:
        return "removed"
    if before.version == after.version:
        if before.reference and after.reference and before.reference != after.reference:
            return "unclassified"
        return None
    old = parse_version(before.version)
    new = parse_version(after.version)
    if old is None or new is None:
        return "unclassified"
    if old[0] != new[0]:
        return "major"
    if old[1] != new[1]:
        return "minor"
    return "patch"


def change_allowed(change: str, max_bump: str) -> bool:
    limit = BUMP_RANK.get(max_bump, BUMP_RANK["patch"])
    if change in BUMP_RANK:
        return BUMP_RANK[change] <= limit
    if change in {"added", "removed"}:
        return limit >= BUMP_RANK["minor"]
    return limit >= BUMP_RANK["major"]


def _describe(name: str, before: Optional[LockedPackage], after: Optional[LockedPackage]) -> str:
    old = before.version if before else "(absent)"
    new = after.version if after else "(removed)"
    if before and after and old == new:
        new = f"{new} at a different source reference"
    return f"{name} {old} -> {new}"


def lock_violations(
    before: Optional[Dict[str, LockedPackage]],
    after: Optional[Dict[str, LockedPackage]],
    *,
    max_bump: str,
    exclude_patterns: Iterable[str] = (),
) -> Tuple[List[str], List[str]]:
    """Return ``(excluded_changes, bump_violations)`` between two lock snapshots.

    Each entry is a human-readable ``"<package> <old> -> <new>"`` string. An
    unreadable snapshot is reported as a bump violation so the change is
    rejected.
    """
    if before is None or after is None:
        return [], ["composer.lock could not be parsed to verify mode.max_bump"]
    patterns = list(exclude_patterns)
    excluded: List[str] = []
    violations: List[str] = []
    for name in sorted(set(before) | set(after)):
        old, new = before.get(name), after.get(name)
        change = classify_change(old, new)
        if change is None:
            continue
        if patterns and sentinel_policy.matches_any(name, patterns):
            excluded.append(_describe(name, old, new))
        elif not change_allowed(change, max_bump):
            violations.append(f"{_describe(name, old, new)} ({change})")
    return excluded, violations


__all__ = [
    "BUMP_RANK",
    "LockedPackage",
    "change_allowed",
    "classify_change",
    "dev_only_packages",
    "load_locked_packages",
    "lock_violations",
    "read_locked_packages",
]
