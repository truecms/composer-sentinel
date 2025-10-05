#!/usr/bin/env python3
"""Validate `.github/composer-sentinel-settings.yml` (legacy `.github/composer-sentinel.yml`) against the shipped JSON schema."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict


def _load_yaml(path: Path) -> Dict[str, Any]:
    try:
        import yaml  # type: ignore
    except ModuleNotFoundError as exc:  # pragma: no cover - defensive
        raise SystemExit(
            "PyYAML is required to validate policy files. Install with `pip install pyyaml`"
        ) from exc

    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)

    if not isinstance(data, dict):
        raise SystemExit("Policy file must define a YAML mapping at the top level.")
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
    errors = sorted(validator.iter_errors(payload), key=lambda e: e.path)
    if errors:
        for error in errors:
            location = "/".join(str(part) for part in error.absolute_path)
            if not location:
                location = "<root>"
            print(f"::error::Policy validation error at {location}: {error.message}", file=sys.stderr)
        raise SystemExit(1)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--policy",
        required=True,
        type=Path,
        help="Path to the Composer Sentinel policy file (defaults to .github/composer-sentinel-settings.yml)",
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

    policy_path: Path = args.policy
    schema_path: Path = args.schema

    if not policy_path.exists():
        raise SystemExit(f"Policy file not found: {policy_path}")

    if not schema_path.exists():
        raise SystemExit(f"Schema file not found: {schema_path}")

    policy = _load_yaml(policy_path)

    runtime_block = policy.get("runtime") if isinstance(policy, dict) else None
    php_block = runtime_block.get("php") if isinstance(runtime_block, dict) else None
    version_value = php_block.get("version") if isinstance(php_block, dict) else None
    if not isinstance(version_value, (str, int, float)) or not str(version_value).strip():
        print(
            "::error::Policy validation error at runtime/php/version: runtime.php.version is required",
            file=sys.stderr,
        )
        raise SystemExit(1)

    production_block = policy.get("production") if isinstance(policy, dict) else None
    branch_value = production_block.get("branch") if isinstance(production_block, dict) else None
    if not isinstance(branch_value, str) or not branch_value.strip():
        print(
            "::error::Policy validation error at production/branch: production.branch is required",
            file=sys.stderr,
        )
        raise SystemExit(1)

    schema = _load_schema(schema_path)
    _validate(schema, policy)

    print("Policy validation passed.")


if __name__ == "__main__":  # pragma: no cover
    main()
