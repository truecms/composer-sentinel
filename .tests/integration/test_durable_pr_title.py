import json
import subprocess
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "vulnerable-run.json"
ENTRYPOINT = Path(__file__).resolve().parents[2] / "entrypoint.sh"


def test_durable_pr_title_uses_sec_prefix(tmp_path):
    env = {
        "GITHUB_OUTPUT": str(tmp_path / "output"),
    }

    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel", "--request", str(FIXTURE), "--output", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout)

    title = payload.get("pr", {}).get("title")
    assert title, payload.get("pr")
    assert title.startswith("sec:"), title
    assert "symfony/http-foundation -> 6.3.4" in title
