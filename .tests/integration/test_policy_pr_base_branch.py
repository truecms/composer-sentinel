import json
import os
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "entrypoint.sh"


def _symlink_tool(target: str, destination: Path) -> None:
    link_target = Path(target)
    if destination.exists() or destination.is_symlink():
        destination.unlink()
    destination.symlink_to(link_target)


def test_sentinel_respects_policy_pr_base(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    git_path = shutil.which("git")
    python_path = shutil.which("python3")
    bash_path = shutil.which("bash")

    assert git_path, "git executable not found"
    assert python_path, "python3 executable not found"
    assert bash_path, "bash executable not found"

    _symlink_tool(git_path, bin_dir / "git")
    _symlink_tool(python_path, bin_dir / "python3")
    _symlink_tool(bash_path, bin_dir / "bash")

    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}"}
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    env["HOME"] = str(home_dir)

    remote_repo = tmp_path / "remote.git"
    subprocess.run(
        ["git", "init", "--bare", str(remote_repo)],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()

    subprocess.run(["git", "init"], check=True, cwd=workspace, env=env)
    subprocess.run(
        ["git", "config", "user.name", "Composer Sentinel"],
        check=True,
        cwd=workspace,
        env=env,
    )
    subprocess.run(
        ["git", "config", "user.email", "sentinel@example.com"],
        check=True,
        cwd=workspace,
        env=env,
    )

    (workspace / "README.md").write_text("production\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], check=True, cwd=workspace, env=env)
    subprocess.run(
        ["git", "commit", "-m", "Initial production commit"],
        check=True,
        cwd=workspace,
        env=env,
    )
    subprocess.run(["git", "branch", "-M", "production"], check=True, cwd=workspace, env=env)
    subprocess.run(
        ["git", "remote", "add", "origin", str(remote_repo)],
        check=True,
        cwd=workspace,
        env=env,
    )
    subprocess.run(["git", "push", "origin", "production"], check=True, cwd=workspace, env=env)

    subprocess.run(["git", "checkout", "-b", "renovate"], check=True, cwd=workspace, env=env)
    (workspace / "STAGING.txt").write_text("renovate\n", encoding="utf-8")
    subprocess.run(["git", "add", "STAGING.txt"], check=True, cwd=workspace, env=env)
    subprocess.run(
        ["git", "commit", "-m", "Renovate staging commit"],
        check=True,
        cwd=workspace,
        env=env,
    )
    subprocess.run(["git", "push", "origin", "renovate"], check=True, cwd=workspace, env=env)
    subprocess.run(["git", "checkout", "production"], check=True, cwd=workspace, env=env)

    policy = workspace / ".github" / "composer-sentinel-settings.yml"
    policy.parent.mkdir(parents=True)
    policy.write_text(
        "\n".join(
            [
                "mode:",
                "  strategy: require",
                "pr:",
                "  branch_prefix: \"deps/\"",
                "  base: renovate",
                "production:",
                "  branch: production",
                "runtime:",
                "  php:",
                "    version: '8.3'",
            ]
        ),
        encoding="utf-8",
    )

    (workspace / "composer.json").write_text(
        json.dumps({"require": {"php": "^8.2"}}, indent=2),
        encoding="utf-8",
    )
    (workspace / "composer.lock").write_text(
        json.dumps({"packages": [], "packages-dev": []}, indent=2),
        encoding="utf-8",
    )

    output_path = tmp_path / "github-output"

    run_env = {
        **env,
        "GITHUB_WORKSPACE": str(workspace),
        "GITHUB_REPOSITORY": "test/example",
        "GITHUB_RUN_ID": "123456",
        "INPUT_POLICY_PATH": ".github/composer-sentinel-settings.yml",
        "GITHUB_OUTPUT": str(output_path),
        "SENTINEL_SKIP_RUNTIME_INSTALL": "true",
    }

    result = subprocess.run(
        [str(ENTRYPOINT), "sentinel", "--output", "json"],
        cwd=ROOT,
        env=run_env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert "Using base branch 'renovate' for durable PR operations" in result.stderr

    stdout_lines = [line for line in result.stdout.splitlines() if line.strip()]
    json_start_index = None
    for idx, line in enumerate(stdout_lines):
        if line.lstrip().startswith("{"):
            json_start_index = idx
            break
    assert json_start_index is not None, result.stdout
    payload = json.loads("\n".join(stdout_lines[json_start_index:]))
    assert payload["pr"]["status"] in {"unchanged", "updated"}

    head_commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        check=True,
        cwd=workspace,
        env=env,
        capture_output=True,
        text=True,
    ).stdout.strip()

    base_commit = subprocess.run(
        ["git", "rev-parse", "origin/renovate"],
        check=True,
        cwd=workspace,
        env=env,
        capture_output=True,
        text=True,
    ).stdout.strip()

    current_branch = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        check=True,
        cwd=workspace,
        env=env,
        capture_output=True,
        text=True,
    ).stdout.strip()

    assert head_commit == base_commit
    assert current_branch.startswith("deps/")
