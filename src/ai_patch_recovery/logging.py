"""Investigation log helpers (placeholder implementation)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List


PACKAGE_ROOT = Path(__file__).resolve().parent
SPEC_ROOT = PACKAGE_ROOT.parent / "specs" / "003-i-need-to"

LOG_FILENAME = "sentinel-ai-log.jsonl"
LOG_SCHEMA_PATH = SPEC_ROOT / "contracts" / "ai-investigation-log.schema.json"


def resolve_log_path() -> Path:
    """Compute the JSONL log location in the runner temp directory."""

    raise NotImplementedError("Log path resolution will be implemented in T017")


def append_log_entry(entry: Dict[str, Any]) -> None:
    """Append a single JSON entry to the investigation log."""

    raise NotImplementedError("Log append will be implemented in T017")


def load_log_entries() -> List[Dict[str, Any]]:
    """Load all entries from the investigation log."""

    raise NotImplementedError("Reading log entries will be implemented in T017")


def record_rate_limit_event(
    session_id: str,
    retry_after_seconds: int,
    details: str,
) -> None:
    """Convenience helper to log OpenAI rate limit events."""

    raise NotImplementedError("Rate limit logging will be implemented in T017")


def validate_log_entry(entry: Dict[str, Any]) -> None:
    """Validate a log entry against the JSON schema contract."""

    raise NotImplementedError("Log schema validation will be implemented in T017")
