"""Guard the lockfile-only Composer invocations in entrypoint.sh (#40)."""

import re
from pathlib import Path

ENTRYPOINT = (Path(__file__).resolve().parents[2] / "entrypoint.sh").read_text(encoding="utf-8")


def _command_block(verb: str) -> str:
    match = re.search(r'\[\s*"composer",\s*"' + verb + r'",(.*?)\]', ENTRYPOINT, re.S)
    assert match, f"composer {verb} command not found"
    return match.group(1)


def test_update_and_require_skip_vendor_install():
    assert '"--no-install"' in _command_block("update")
    assert '"--no-install"' in _command_block("require")


def test_audit_runs_once_against_lockfile():
    calls = [m.start() for m in re.finditer(r'"composer",\s*"audit",', ENTRYPOINT)]
    assert len(calls) == 1
    # The single audit invocation reads composer.lock, never vendor/.
    assert '"--locked",' in ENTRYPOINT[calls[0]:calls[0] + 800]
    assert "installed.json" not in ENTRYPOINT
