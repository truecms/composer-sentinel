import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "entrypoint.sh"
AUTOMERGE = ROOT / "src" / "automerge.sh"
SENTINEL_FIXTURE = Path(__file__).parent / "fixtures" / "vulnerable-run.json"

sys.path.insert(0, str(ROOT / "src"))
import render_pr  # noqa: E402


def test_full_dry_run_path_updates_pr_and_automerge(tmp_path: Path) -> None:
    sentinel_proc = subprocess.run(
        [str(ENTRYPOINT), "sentinel", "--request", str(SENTINEL_FIXTURE), "--output", "json"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert sentinel_proc.returncode == 0, sentinel_proc.stderr
    sentinel_payload = json.loads(sentinel_proc.stdout)

    assert sentinel_payload["pr"]["status"] == "updated"
    assert "pr_body_section" in sentinel_payload

    automerge_request = tmp_path / "automerge-request.json"
    automerge_request.write_text(
        json.dumps(
            {
                "repo": "truecms/example",
                "run_id": sentinel_payload["unknown_severity"]["run_id"],
                "pr_number": sentinel_payload["pr"]["number"],
                "merge_method": "squash",
                "required_checks": ["tests"],
                "checks_ok": True,
                "allow_merge": True,
            }
        ),
        encoding="utf-8",
    )

    automerge_proc = subprocess.run(
        [str(AUTOMERGE), "--request", str(automerge_request), "--output", "json"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert automerge_proc.returncode == 0, automerge_proc.stderr
    automerge_payload = json.loads(automerge_proc.stdout)
    assert automerge_payload["result"] == "merged"
    assert automerge_payload["merge_sha"]

    existing_body = "# Composer Sentinel History\n\nExisting summary"
    updated_body = render_pr.append_run_section(
        existing_body,
        sentinel_payload["pr_body_section"],
    )

    for annotation in sentinel_payload["summary"].get("annotations", []):
        assert annotation in updated_body

    assert updated_body.startswith(existing_body.splitlines()[0])
