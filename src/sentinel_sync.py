#!/usr/bin/env python3
"""Determine production and durable base branches for Sentinel sync workflows."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, Tuple

from security import sanitize_output_value as _sanitize_output_value  # type: ignore

DEFAULT_POLICY_PATH = ".github/composer-sentinel-settings.yml"
LEGACY_POLICY_PATH = ".github/composer-sentinel.yml"


def minimal_yaml_load(text: str) -> Dict[str, Any]:
    root: Dict[str, Any] = {}
    stack: list[Tuple[int, Dict[str, Any]]] = [(0, root)]
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        key, sep, value = stripped.partition(":")
        if not sep:
            continue
        value = value.lstrip()
        while stack and indent < stack[-1][0]:
            stack.pop()
        current = stack[-1][1]
        if not value:
            nested: Dict[str, Any] = {}
            current[key] = nested
            stack.append((indent + 2, nested))
            continue
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            parsed: Any = value[1:-1]
        else:
            lowered = value.lower()
            if lowered in {"true", "false"}:
                parsed = lowered == "true"
            else:
                parsed = value
        current[key] = parsed
    return root


def load_policy(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Policy file {path} not found")
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return loaded
        return {}
    except ModuleNotFoundError:
        return minimal_yaml_load(path.read_text(encoding="utf-8"))


def resolve_branches(policy: Dict[str, Any]) -> Tuple[str, str]:
    production_section = policy.get("production") if isinstance(policy, dict) else None
    production_branch = "main"
    if isinstance(production_section, dict):
        candidate = production_section.get("branch")
        if isinstance(candidate, str) and candidate.strip():
            production_branch = candidate.strip()

    pr_section = policy.get("pr") if isinstance(policy, dict) else None
    base_branch = production_branch
    if isinstance(pr_section, dict):
        candidate = pr_section.get("base")
        if isinstance(candidate, str) and candidate.strip():
            base_branch = candidate.strip()

    return production_branch, base_branch


def write_github_output(production: str, base: str) -> None:
    def write_output_block(handle, key: str, value: str) -> None:
        delimiter = "__SENTINEL_OUTPUT__"
        while delimiter in value:
            delimiter += "_X"
        handle.write(f"{key}<<{delimiter}\n{value}\n{delimiter}\n")

    output_path = os.environ.get("GITHUB_OUTPUT")
    production = _sanitize_output_value(production)
    base = _sanitize_output_value(base)
    if not output_path:
        print(f"production={production}")
        print(f"base={base}")
        return

    with open(output_path, "a", encoding="utf-8") as handle:
        write_output_block(handle, "production", production)
        write_output_block(handle, "base", base)


def main(argv: list[str]) -> int:
    if len(argv) > 1:
        policy_arg = argv[1]
    else:
        env_policy = os.environ.get("SENTINEL_POLICY_PATH", "")
        if env_policy:
            policy_arg = env_policy
        else:
            default_candidate = Path(DEFAULT_POLICY_PATH)
            legacy_candidate = Path(LEGACY_POLICY_PATH)
            if default_candidate.exists():
                policy_arg = DEFAULT_POLICY_PATH
            elif legacy_candidate.exists():
                policy_arg = LEGACY_POLICY_PATH
            else:
                policy_arg = DEFAULT_POLICY_PATH
    policy_path = Path(policy_arg)
    try:
        policy = load_policy(policy_path)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    production_branch, base_branch = resolve_branches(policy)
    write_github_output(production_branch, base_branch)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
