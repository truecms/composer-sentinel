"""Investigation log helpers (placeholder implementation)."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from jsonschema import Draft7Validator, ValidationError, FormatChecker
from urllib.parse import urlparse


PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent.parent
SPEC_ROOT = REPO_ROOT / "specs" / "003-i-need-to"

LOG_FILENAME = "sentinel-ai-log.jsonl"
LOG_SCHEMA_PATH = SPEC_ROOT / "contracts" / "ai-investigation-log.schema.json"

_SCHEMA_VALIDATOR: Draft7Validator | None = None


def _get_log_validator() -> Draft7Validator:
    global _SCHEMA_VALIDATOR
    if _SCHEMA_VALIDATOR is None:
        with LOG_SCHEMA_PATH.open(encoding="utf-8") as handle:
            schema = json.load(handle)
        # Enforce JSON Schema "format" checks (e.g. URI validation for sources).
        _SCHEMA_VALIDATOR = Draft7Validator(schema, format_checker=FormatChecker())
    return _SCHEMA_VALIDATOR


def resolve_log_path() -> Path:
    """Compute the JSONL log location in the runner temp directory."""

    base_dir = os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()
    base_path = Path(base_dir)
    base_path.mkdir(parents=True, exist_ok=True)
    return base_path / LOG_FILENAME


def append_log_entry(entry: Dict[str, Any]) -> None:
    """Append a single JSON entry to the investigation log."""

    validate_log_entry(entry)
    log_path = resolve_log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        json.dump(entry, handle, ensure_ascii=False)
        handle.write("\n")


def load_log_entries() -> List[Dict[str, Any]]:
    """Load all entries from the investigation log."""

    log_path = resolve_log_path()
    if not log_path.exists():
        return []

    entries: List[Dict[str, Any]] = []
    with log_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            entries.append(json.loads(line))
    return entries


def record_rate_limit_event(
    session_id: str,
    retry_after_seconds: int,
    details: str,
) -> None:
    """Convenience helper to log OpenAI rate limit events."""

    entry = {
        "session_id": session_id,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "action": "rate-limit",
        "outcome": "warning",
        "details": f"{details} (retry in {retry_after_seconds}s)",
        "sources": [],
        "file_changes": [],
        "error_code": "OPENAI_RATE_LIMIT",
    }
    append_log_entry(entry)


def validate_log_entry(entry: Dict[str, Any]) -> None:
    """Validate a log entry against the JSON schema contract."""

    validator = _get_log_validator()
    validator.validate(entry)

    # Defensive enforcement for URI format on sources, even when the
    # underlying jsonschema library is configured without strict format
    # checking or optional URI dependencies. This keeps behaviour aligned
    # with the contract test suite.
    sources = entry.get("sources")
    if isinstance(sources, list):
        for value in sources:
            if not isinstance(value, str):
                raise ValidationError("sources items must be strings")
            parsed = urlparse(value)
            if not parsed.scheme or not parsed.netloc:
                raise ValidationError(f"Invalid URI in sources: {value!r}")
