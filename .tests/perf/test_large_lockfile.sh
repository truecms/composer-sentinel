#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}" )/../.." && pwd)"
REQUEST_JSON="$(mktemp)"
trap 'rm -f "$REQUEST_JSON"' EXIT

COUNT=2000

python3 - "$REQUEST_JSON" "$COUNT" <<'PY'
import json
import sys
from pathlib import Path

output_path = Path(sys.argv[1])
count = int(sys.argv[2])

advisories = [
    {
        "package": f"vendor/package{idx}",
        "advisory_id": f"GHSA-{idx:04d}-{idx:04d}",
        "current_version": "1.0.0",
        "target_version": "1.0.1",
        "severity": "high",
    }
    for idx in range(count)
]

payload = {
    "repo": "acme/example",
    "run_id": "performance-check",
    "production_branch": "main",
    "composer_audit": {
        "advisories": advisories,
        "skipped": [],
        "unknown": [],
    },
    "sync": {"status": "fast-forward"},
}

output_path.write_text(json.dumps(payload), encoding="utf-8")
PY

START_TIME=$(date +%s)
if ! OUTPUT=$("${ROOT_DIR}/src/sentinel.sh" --request "$REQUEST_JSON" --output json); then
  echo "::error::Sentinel performance run failed" >&2
  exit 1
fi
END_TIME=$(date +%s)
DURATION=$((END_TIME - START_TIME))

if [[ $DURATION -gt 600 ]]; then
  echo "::error::Sentinel performance run exceeded 10 minute budget (took ${DURATION}s)" >&2
  exit 1
fi

echo "$OUTPUT" >/dev/null

echo "::notice::Sentinel processed ${COUNT} advisories in ${DURATION}s"
