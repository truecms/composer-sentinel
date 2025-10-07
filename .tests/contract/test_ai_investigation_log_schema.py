import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from jsonschema import ValidationError


REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_PATH = REPO_ROOT / "src"
if str(SRC_PATH) not in sys.path:
    sys.path.insert(0, str(SRC_PATH))

from ai_patch_recovery.logging import LOG_SCHEMA_PATH, validate_log_entry  # noqa: E402


CONTRACT_SCHEMA_PATH = REPO_ROOT / "specs" / "003-i-need-to" / "contracts" / "ai-investigation-log.schema.json"


def build_valid_entry(**overrides):
    entry = {
        "session_id": str(uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "action": "search",
        "outcome": "success",
        "details": "Located upstream patch with same major version.",
        "sources": ["https://example.com/patch/123"],
        "file_changes": [
            {
                "path": "composer.json",
                "change_type": "modify",
                "description": "Swapped Drupal patch URL with updated release.",
            }
        ],
        "error_code": None,
    }
    entry.update(overrides)
    return entry


def test_schema_path_matches_contract_definition():
    assert Path(LOG_SCHEMA_PATH).resolve() == CONTRACT_SCHEMA_PATH.resolve()


def test_validate_log_entry_accepts_valid_payload():
    entry = build_valid_entry()
    validate_log_entry(entry)


def test_validate_log_entry_rejects_missing_required_fields():
    entry = build_valid_entry()
    entry.pop("details")

    with pytest.raises(ValidationError):
        validate_log_entry(entry)


def test_validate_log_entry_rejects_invalid_sources():
    entry = build_valid_entry(sources=["not-a-url"])

    with pytest.raises(ValidationError):
        validate_log_entry(entry)
