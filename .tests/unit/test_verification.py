import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from verification import has_marker, merge_refusal, parse_marker, render_marker, upsert_marker  # noqa: E402

SHA = "a" * 40


def test_upsert_replaces_every_existing_marker():
    body = "Intro\n\n" + render_marker("passed", "b" * 40, "1") + "\n\nRun section " + render_marker("failed", SHA, "2")
    updated = upsert_marker(body, render_marker("passed", SHA, "3"))
    assert updated.count("composer-sentinel-verification") == 1
    assert updated.startswith("Intro")
    assert parse_marker(updated) == {"head": SHA, "run_id": "3", "status": "passed"}
    assert upsert_marker(None, render_marker("failed", SHA, "4")).startswith("<!-- composer-sentinel")


def test_merge_refusal():
    assert merge_refusal(render_marker("passed", SHA, "1"), SHA) is None
    assert merge_refusal(render_marker("passed", SHA.upper(), "1"), SHA) is None
    assert "has not recorded" in merge_refusal("", SHA)
    assert "did not pass" in merge_refusal(render_marker("failed", SHA, "1"), SHA)
    assert "did not pass" in merge_refusal(render_marker("skipped", SHA, "1"), SHA)
    assert "has not been verified" in merge_refusal(render_marker("passed", "b" * 40, "1"), SHA)
    assert "has not been verified" in merge_refusal(render_marker("passed", "short", "1"), "short")
    assert "has not been verified" in merge_refusal(render_marker("passed", SHA, "1"), None)
    doubled = render_marker("passed", SHA, "1") * 2
    assert "more than one" in merge_refusal(doubled, SHA)
    broken = "<!-- composer-sentinel-verification: {nope} -->"
    assert "malformed" in merge_refusal(broken, SHA)


def test_has_marker_requires_exactly_this_single_marker():
    marker = render_marker("pending", SHA, "5")
    assert has_marker(upsert_marker("Body", marker), marker)
    assert not has_marker("Body", marker)
    assert not has_marker(render_marker("passed", SHA, "5"), marker)
    assert not has_marker(marker + "\n" + marker, marker)
