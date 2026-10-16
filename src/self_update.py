#!/usr/bin/env python3
"""Plan Composer Sentinel self-update workflow revisions while respecting major pins."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional


@dataclass
class UpdatePlan:
    branch: str
    target_version: str
    workflow_files: List[str]
    needs_commit: bool
    notes: List[str]


def _parse_version(value: str) -> List[int]:
    stripped = value.strip()
    if stripped.startswith("v"):
        stripped = stripped[1:]
    parts = stripped.split(".")
    try:
        return [int(part) for part in parts if part]
    except ValueError as exc:  # pragma: no cover - defensive
        raise ValueError(f"Invalid semantic version: {value}") from exc


def _build_branch(prefix: str, version: str) -> str:
    major = _parse_version(version)[0]
    prefix = prefix.rstrip("/")
    return f"{prefix}/{major}.x"


def _discover_workflows(patterns: Iterable[str]) -> List[str]:
    files: List[str] = []
    for pattern in patterns:
        if not pattern:
            continue
        matched = sorted(str(path) for path in Path(".").glob(pattern))
        files.extend(matched)
    return sorted(dict.fromkeys(files))


def _validate_versions(current: str, target: str) -> None:
    current_parts = _parse_version(current)
    target_parts = _parse_version(target)
    if not current_parts or not target_parts:
        raise ValueError("Versions must include at least a major component.")
    if current_parts[0] != target_parts[0]:
        raise ValueError(
            "Self-update cannot change major version. "
            f"Current={current_parts[0]} Target={target_parts[0]}"
        )


def build_plan(
    *,
    current_version: str,
    target_version: str,
    branch_prefix: str,
    workflow_patterns: Iterable[str],
    dry_run: bool,
) -> UpdatePlan:
    _validate_versions(current_version, target_version)
    branch = _build_branch(branch_prefix, target_version)
    workflows = _discover_workflows(workflow_patterns)

    notes: List[str] = []
    if not workflows:
        notes.append(
            "No workflow files matched the provided patterns; review configuration before proceeding."
        )

    needs_commit = bool(workflows)
    if dry_run:
        notes.append("Dry-run mode: no files modified.")

    return UpdatePlan(
        branch=branch,
        target_version=target_version,
        workflow_files=workflows,
        needs_commit=needs_commit,
        notes=notes,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--current-version", required=True)
    parser.add_argument("--target-version", required=True)
    parser.add_argument("--branch-prefix", required=True)
    parser.add_argument(
        "--workflow", dest="workflow", action="append", required=True,
        help="Glob pattern for workflow files to update (repeatable).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Do not modify files; output plan only.")
    return parser


def main(argv: Optional[List[str]] = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        plan = build_plan(
            current_version=args.current_version,
            target_version=args.target_version,
            branch_prefix=args.branch_prefix,
            workflow_patterns=args.workflow,
            dry_run=args.dry_run,
        )
    except ValueError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        raise SystemExit(65) from exc

    payload = {
        "branch": plan.branch,
        "target_version": plan.target_version,
        "workflow_files": plan.workflow_files,
        "needs_commit": plan.needs_commit,
        "notes": plan.notes,
    }
    print(json.dumps(payload))


if __name__ == "__main__":  # pragma: no cover
    main()
