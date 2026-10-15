#!/usr/bin/env python3
"""Validate `.github/composer-sentinel-settings.yml` (legacy `.github/composer-sentinel.yml`) against the shipped JSON schema."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_POLICY_PATH = ".github/composer-sentinel-settings.yml"
LEGACY_POLICY_PATH = ".github/composer-sentinel.yml"


def _error(message: str) -> None:
    print(f"::error::{message}", file=sys.stderr)


def _load_yaml(path: Path) -> Dict[str, Any]:
    try:
        import yaml  # type: ignore
    except ModuleNotFoundError as exc:  # pragma: no cover - defensive
        raise SystemExit(
            "PyYAML is required to validate policy files. Install with `pip install pyyaml`"
        ) from exc

    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        _error(f"Policy file {path} is not valid YAML: {str(exc).splitlines()[0]}")
        raise SystemExit(1)

    if not isinstance(data, dict):
        _error("Policy file must define a YAML mapping at the top level.")
        raise SystemExit(1)
    return data


def _load_schema(schema_path: Path) -> Dict[str, Any]:
    with schema_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _validate(schema: Dict[str, Any], payload: Dict[str, Any]) -> None:
    try:
        import jsonschema  # type: ignore
    except ModuleNotFoundError as exc:  # pragma: no cover - defensive
        raise SystemExit(
            "jsonschema is required to validate policy files. Install with `pip install jsonschema`"
        ) from exc

    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(
        validator.iter_errors(payload),
        key=lambda e: [str(part) for part in e.absolute_path],
    )
    if errors:
        for error in errors:
            location = "/".join(str(part) for part in error.absolute_path)
            if not location:
                location = "<root>"
            _error(f"Policy validation error at {location}: {error.message}")
        raise SystemExit(1)


def resolve_policy_from_env(env: Optional[Dict[str, str]] = None) -> Path:
    """Resolve the policy path the same way the entrypoint request builders do."""
    env = dict(os.environ if env is None else env)
    workspace = Path(env.get("GITHUB_WORKSPACE") or "/github/workspace")
    explicit = (env.get("INPUT_POLICY_PATH") or env.get("INPUT_POLICY-PATH") or "").strip()
    if explicit:
        return (workspace / explicit).resolve()
    default_candidate = (workspace / DEFAULT_POLICY_PATH).resolve()
    if default_candidate.exists():
        return default_candidate
    legacy_candidate = (workspace / LEGACY_POLICY_PATH).resolve()
    if legacy_candidate.exists():
        return legacy_candidate
    return default_candidate


def validate_policy_file(policy_path: Path, schema_path: Path) -> None:
    policy = _load_yaml(policy_path)

    runtime_block = policy.get("runtime") if isinstance(policy, dict) else None
    php_block = runtime_block.get("php") if isinstance(runtime_block, dict) else None
    version_value = php_block.get("version") if isinstance(php_block, dict) else None
    if not isinstance(version_value, (str, int, float)) or not str(version_value).strip():
        _error("Policy validation error at runtime/php/version: runtime.php.version is required")
        raise SystemExit(1)

    production_block = policy.get("production") if isinstance(policy, dict) else None
    branch_value = production_block.get("branch") if isinstance(production_block, dict) else None
    if not isinstance(branch_value, str) or not branch_value.strip():
        _error("Policy validation error at production/branch: production.branch is required")
        raise SystemExit(1)

    schema = _load_schema(schema_path)
    _validate(schema, policy)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--policy",
        type=Path,
        help="Path to the Composer Sentinel policy file (defaults to .github/composer-sentinel-settings.yml)",
    )
    parser.add_argument(
        "--from-env",
        action="store_true",
        help=(
            "Resolve the policy from GITHUB_WORKSPACE and INPUT_POLICY_PATH like the action does; "
            "a missing policy file is skipped and success is silent."
        ),
    )
    parser.add_argument(
        "--schema",
        required=True,
        type=Path,
        help="Path to policy.schema.json",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)

    schema_path: Path = args.schema
    if args.from_env:
        policy_path = resolve_policy_from_env()
        if not policy_path.exists():
            # No policy file: the run proceeds with defaults, nothing to validate.
            return
    elif args.policy is not None:
        policy_path = args.policy
    else:
        parser.error("--policy is required unless --from-env is given")

    if not policy_path.exists():
        raise SystemExit(f"Policy file not found: {policy_path}")

    if not schema_path.exists():
        raise SystemExit(f"Schema file not found: {schema_path}")

    validate_policy_file(policy_path, schema_path)
    if not args.from_env:
        print("Policy validation passed.")


if __name__ == "__main__":  # pragma: no cover
    main()
