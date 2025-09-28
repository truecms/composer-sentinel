import json
import subprocess
from pathlib import Path


FIXTURE = Path(__file__).parent / "fixtures" / "renovate-signals-run.json"
ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"


def test_renovate_guard_warns_or_blocks_based_on_policy():
    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel", "--request", str(FIXTURE), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)

    warnings = payload["warnings"]
    assert any("renovate" in message.lower() for message in warnings)
    annotations = payload.get("summary", {}).get("annotations", [])
    assert any("blocked" in item.lower() for item in annotations)
