"""Regression tests for #35: the push token must never reach job logs."""

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

from test_section_aware_remediation import (  # type: ignore
    ENTRYPOINT,
    ROOT,
    _write_fake_composer,
    _write_fake_runtime,
    _write_workspace,
)

sys.path.insert(0, str(ROOT / "src"))
import security  # type: ignore  # noqa: E402

FAKE_TOKEN = "ghs_FakeSentinelPushToken0123456789abcdef"
FORMS = [
    FAKE_TOKEN,
    base64.b64encode(f"x-access-token:{FAKE_TOKEN}".encode()).decode(),
    base64.b64encode(FAKE_TOKEN.encode()).decode(),
]


# Loaded via PYTHONPATH by the entrypoint's embedded Python: answers every
# GitHub API call with an empty list so no network access is needed.
_FAKE_GITHUB_SITECUSTOMIZE = """
import io
import urllib.request


class _Resp(io.BytesIO):
    def getheaders(self):
        return [("Content-Type", "application/json")]

    def getcode(self):
        return 200


def _fake_urlopen(request, *args, **kwargs):
    return _Resp(b"[]")


urllib.request.urlopen = _fake_urlopen
"""


def _install_rejecting_hook(remote: Path) -> None:
    # Reject every push and echo the credential env back, simulating a server
    # (or verbose transport) that reflects the auth header into stderr.
    hook = remote / "hooks" / "pre-receive"
    hook.write_text(
        "#!/usr/bin/env bash\n"
        'echo "rejected; header=${GIT_CONFIG_VALUE_0:-none}" >&2\n'
        "exit 1\n",
        encoding="utf-8",
    )
    hook.chmod(0o755)


def _visible_lines(text: str) -> str:
    # ::add-mask:: lines are consumed by the runner and never displayed.
    return "\n".join(line for line in text.splitlines() if not line.startswith("::add-mask::"))


def _assert_no_token(text: str) -> None:
    for form in FORMS:
        assert form not in text, f"token form leaked: {form[:6]}..."


def test_forced_push_failure_does_not_leak_token(tmp_path):
    workspace = _write_workspace(tmp_path, include_dev=False)
    _install_rejecting_hook(tmp_path / "origin.git")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_runtime(bin_dir)
    _write_fake_composer(bin_dir)
    log_path = tmp_path / "composer-log.json"
    state_path = tmp_path / "composer-state.json"
    log_path.write_text("[]", encoding="utf-8")
    state_path.write_text(json.dumps({"require_calls": 0}), encoding="utf-8")

    env_probe = tmp_path / "composer-env.json"
    probe = bin_dir / "composer-env-probe"
    composer = bin_dir / "composer"
    composer.rename(probe)
    composer.write_text(
        "#!/usr/bin/env bash\n"
        f'python3 -c "import json,os; json.dump(dict(os.environ), open(\'{env_probe}\', \'w\'))"\n'
        f'exec "{probe}" "$@"\n',
        encoding="utf-8",
    )
    composer.chmod(0o755)

    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "sitecustomize.py").write_text(_FAKE_GITHUB_SITECUSTOMIZE, encoding="utf-8")

    env = {
        **os.environ,
        "GITHUB_WORKSPACE": str(workspace),
        "GITHUB_REPOSITORY": "truecms/example",
        "GITHUB_RUN_ID": "3501",
        "GITHUB_TOKEN": FAKE_TOKEN,
        "GITHUB_ACTIONS": "true",
        "GITHUB_API_URL": "https://api.github.com",
        "PYTHONPATH": str(site_dir),
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "FAKE_COMPOSER_LOG": str(log_path),
        "FAKE_COMPOSER_STATE": str(state_path),
        "SENTINEL_SKIP_RUNTIME_INSTALL": "1",
    }
    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    combined = result.stdout + "\n" + result.stderr
    _assert_no_token(_visible_lines(combined))
    # The push really was attempted and failed.
    assert "git push of" in combined and "failed" in combined, combined
    assert "rejected; header=" in combined, combined
    # Defence in depth: the base64 form is registered as a mask.
    assert f"::add-mask::{FORMS[1]}" in result.stderr

    # Composer never sees the token and always runs without plugins.
    composer_env = json.loads(env_probe.read_text(encoding="utf-8"))
    assert "GITHUB_TOKEN" not in composer_env
    _assert_no_token(json.dumps(composer_env))
    for entry in json.loads(log_path.read_text(encoding="utf-8")):
        assert "--no-plugins" in entry, entry


def test_git_push_helper_keeps_token_out_of_argv_and_errors(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    _install_rejecting_hook(remote)
    work = tmp_path / "work"
    work.mkdir()
    for cmd in (
        ["git", "init", "-b", "main"],
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "--allow-empty", "-m", "x"],
        ["git", "remote", "add", "origin", str(remote)],
    ):
        subprocess.run(cmd, cwd=work, check=True, capture_output=True)

    proc = security.git_push(["origin", "main"], FAKE_TOKEN, cwd=str(work))
    assert proc.returncode != 0
    assert FAKE_TOKEN not in " ".join(proc.args)
    _assert_no_token(proc.stdout + proc.stderr)
    assert "rejected; header=" in proc.stderr

    try:
        security.git_push(["origin", "main"], FAKE_TOKEN, cwd=str(work), check=True)
    except subprocess.CalledProcessError as exc:
        _assert_no_token(str(exc) + repr(exc.cmd) + (exc.stderr or ""))
        _assert_no_token(security.describe_exception(exc, [FAKE_TOKEN]))
    else:  # pragma: no cover
        raise AssertionError("expected CalledProcessError")


def test_mask_secret_only_emits_under_github_actions(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    security.mask_secret(FAKE_TOKEN)
    monkeypatch.setenv("GITHUB_ACTIONS", "false")
    security.mask_secret(FAKE_TOKEN)
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    security.mask_secret(FAKE_TOKEN)
    err = capsys.readouterr().err
    for form in FORMS:
        assert f"::add-mask::{form}" in err


def test_redaction_and_composer_env_helpers():
    header = security.build_auth_header(FAKE_TOKEN)
    text = f"fatal: {header} https://x-access-token:{FAKE_TOKEN}@github.com/o/r"
    _assert_no_token(security.redact(text, [FAKE_TOKEN]))
    _assert_no_token(security.redact(text))  # generic patterns alone

    env = security.git_auth_env(FAKE_TOKEN, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "a.b", "GIT_CONFIG_VALUE_0": "c"})
    assert env["GIT_CONFIG_COUNT"] == "2"
    assert env["GIT_CONFIG_KEY_1"] == security.GITHUB_EXTRAHEADER_KEY
    assert env["GIT_CONFIG_KEY_0"] == "a.b"

    scrubbed = security.composer_env(
        {
            "PATH": "/bin",
            "GITHUB_TOKEN": "x",
            "COMPOSER_SENTINEL_TOKEN": "x",
            "ACTIONS_RUNTIME_TOKEN": "x",
            "SENTINEL_DOCKER_PASSWORD": "x",
            "GIT_CONFIG_VALUE_0": "x",
            "COMPOSER_AUTH": "{}",
        }
    )
    assert scrubbed == {"PATH": "/bin", "COMPOSER_AUTH": "{}"}
