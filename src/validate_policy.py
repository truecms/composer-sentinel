#!/usr/bin/env python3
"""Validate `.github/composer-sentinel-settings.yml` (legacy `.github/composer-sentinel.yml`) against the shipped JSON schema.

Two modes:

- ``error``: every problem is emitted as ``::error::`` and the process exits 1.
- ``warn``: every problem is emitted as ``::warning::`` and the process exits 0
  so the run continues with the runtime's defaults for invalid values.

``--policy`` defaults to ``error``. ``--from-env`` (used by the entrypoint)
reads the mode from the ``policy-validation`` action input
(``INPUT_POLICY_VALIDATION``) or ``SENTINEL_POLICY_VALIDATION``, defaulting
to ``warn``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_POLICY_PATH = ".github/composer-sentinel-settings.yml"
LEGACY_POLICY_PATH = ".github/composer-sentinel.yml"
VALIDATION_MODES = {"warn", "error"}
DEFAULT_ENV_MODE = "warn"
WARN_MODE_DEPRECATION = (
    "Invalid Composer Sentinel policies currently only produce warnings; they will fail the run "
    "starting in the next minor/major release. Fix the problems above or set "
    "SENTINEL_POLICY_VALIDATION=error to adopt strict validation now."
)


class PolicyFileError(Exception):
    """The policy cannot be loaded at all (bad YAML, not a mapping, missing tooling)."""


def _load_yaml(path: Path) -> Dict[str, Any]:
    try:
        import yaml  # type: ignore
    except ModuleNotFoundError as exc:  # pragma: no cover - defensive
        raise PolicyFileError(
            "PyYAML is required to validate policy files. Install with `pip install pyyaml`"
        ) from exc

    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise PolicyFileError(
            f"Policy file {path} is not valid YAML: {str(exc).splitlines()[0]}"
        ) from exc

    if not isinstance(data, dict):
        raise PolicyFileError("Policy file must define a YAML mapping at the top level.")
    return data


def _load_schema(schema_path: Path) -> Dict[str, Any]:
    with schema_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _schema_errors(schema: Dict[str, Any], payload: Dict[str, Any]) -> List[str]:
    try:
        import jsonschema  # type: ignore
    except ModuleNotFoundError as exc:  # pragma: no cover - defensive
        raise PolicyFileError(
            "jsonschema is required to validate policy files. Install with `pip install jsonschema`"
        ) from exc

    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(
        validator.iter_errors(payload),
        key=lambda e: [str(part) for part in e.absolute_path],
    )
    messages: List[str] = []
    for error in errors:
        location = "/".join(str(part) for part in error.absolute_path) or "<root>"
        messages.append(f"Policy validation error at {location}: {error.message}")
    return messages


def collect_policy_errors(policy_path: Path, schema_path: Path) -> List[str]:
    """Return every validation problem as a message (empty list when valid)."""
    try:
        policy = _load_yaml(policy_path)
    except PolicyFileError as exc:
        return [str(exc)]

    messages: List[str] = []
    runtime_block = policy.get("runtime")
    php_block = runtime_block.get("php") if isinstance(runtime_block, dict) else None
    version_value = php_block.get("version") if isinstance(php_block, dict) else None
    if not isinstance(version_value, (str, int, float)) or not str(version_value).strip():
        messages.append(
            "Policy validation error at runtime/php/version: runtime.php.version is required"
        )

    production_block = policy.get("production")
    branch_value = production_block.get("branch") if isinstance(production_block, dict) else None
    if not isinstance(branch_value, str) or not branch_value.strip():
        messages.append(
            "Policy validation error at production/branch: production.branch is required"
        )

    try:
        schema_messages = _schema_errors(_load_schema(schema_path), policy)
    except PolicyFileError as exc:
        return messages + [str(exc)]
    # The required-key checks above already cover these two schema errors.
    duplicates = ("'runtime' is a required property", "'production' is a required property")
    messages.extend(
        message
        for message in schema_messages
        if not (message.startswith("Policy validation error at <root>:") and message.endswith(duplicates))
    )
    return messages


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


def resolve_mode_from_env(env: Optional[Dict[str, str]] = None) -> str:
    """Action input `policy-validation` wins, then SENTINEL_POLICY_VALIDATION, then warn."""
    env = dict(os.environ if env is None else env)
    for key in ("INPUT_POLICY_VALIDATION", "INPUT_POLICY-VALIDATION", "SENTINEL_POLICY_VALIDATION"):
        value = (env.get(key) or "").strip().lower()
        if not value:
            continue
        if value in VALIDATION_MODES:
            return value
        print(
            f"::warning::Ignoring invalid {key} value '{value}'; expected warn or error",
            file=sys.stderr,
        )
    return DEFAULT_ENV_MODE


def report(messages: List[str], mode: str) -> int:
    """Emit annotations for ``messages`` and return the process exit code."""
    if not messages:
        return 0
    level = "error" if mode == "error" else "warning"
    for message in messages:
        print(f"::{level}::{message}", file=sys.stderr)
    if mode == "error":
        return 1
    print(f"::warning::{WARN_MODE_DEPRECATION}", file=sys.stderr)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
        "--mode",
        choices=sorted(VALIDATION_MODES),
        help="warn or error (default: error with --policy, environment-driven with --from-env)",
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
        mode = args.mode or resolve_mode_from_env()
        policy_path = resolve_policy_from_env()
        if not policy_path.exists():
            # No policy file: the run proceeds with defaults, nothing to validate.
            return
    elif args.policy is not None:
        mode = args.mode or "error"
        policy_path = args.policy
    else:
        parser.error("--policy is required unless --from-env is given")

    if not policy_path.exists():
        raise SystemExit(f"Policy file not found: {policy_path}")

    if not schema_path.exists():
        raise SystemExit(f"Schema file not found: {schema_path}")

    messages = collect_policy_errors(policy_path, schema_path)
    exit_code = report(messages, mode)
    if exit_code:
        raise SystemExit(exit_code)
    if not messages and not args.from_env:
        print("Policy validation passed.")


if __name__ == "__main__":  # pragma: no cover
    main()
