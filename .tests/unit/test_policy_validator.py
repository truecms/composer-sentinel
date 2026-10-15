import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = ROOT / "src" / "validate_policy.py"
SCHEMA = ROOT / "schemas" / "policy.schema.json"


def run_validator(policy_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(VALIDATOR), "--policy", str(policy_path), "--schema", str(SCHEMA)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_policy_validator_rejects_additional_properties(tmp_path: Path) -> None:
    policy_content = """
mode:
  strategy: require
  max_bump: patch
  include_dev: false
  min_severity: low
  abandoned: report
production:
  branch: main
runtime:
  php:
    version: '8.3'
extra_field: true
""".strip()

    policy_path = tmp_path / "policy.yml"
    policy_path.write_text(policy_content, encoding="utf-8")

    result = run_validator(policy_path)

    assert result.returncode == 1
    assert "extra_field" in result.stderr
    assert "::error::" in result.stderr


def test_policy_validator_requires_mapping(tmp_path: Path) -> None:
    policy_path = tmp_path / "policy.yml"
    policy_path.write_text("- invalid\n- list", encoding="utf-8")

    result = run_validator(policy_path)

    assert result.returncode != 0
    assert "Policy file must define a YAML mapping" in result.stderr


def test_policy_validator_requires_actor_username(tmp_path: Path) -> None:
    policy_content = """
mode:
  strategy: require
  max_bump: patch
git:
  actor:
    email: bot@example.com
    token_secret: COMPOSER_SENTINEL_TOKEN
production:
  branch: main
runtime:
  php:
    version: '8.3'
""".strip()

    policy_path = tmp_path / "policy.yml"
    policy_path.write_text(policy_content, encoding="utf-8")

    result = run_validator(policy_path)

    assert result.returncode == 1
    assert "git/actor" in result.stderr
    assert "username" in result.stderr


def test_policy_validator_allows_default_actor_token_secret(tmp_path: Path) -> None:
    policy_content = """
mode:
  strategy: require
  max_bump: patch
git:
  actor:
    username: service-bot
    email: bot@example.com
production:
  branch: main
runtime:
  php:
    version: '8.3'
""".strip()

    policy_path = tmp_path / "policy.yml"
    policy_path.write_text(policy_content, encoding="utf-8")

    result = run_validator(policy_path)

    assert result.returncode == 0
    assert "Policy validation passed." in result.stdout


def test_policy_validator_requires_runtime_php_version(tmp_path: Path) -> None:
    policy_content = """
mode:
  strategy: require
  max_bump: patch
production:
  branch: main
""".strip()

    policy_path = tmp_path / "policy.yml"
    policy_path.write_text(policy_content, encoding="utf-8")

    result = run_validator(policy_path)

    assert result.returncode == 1
    assert "runtime" in result.stderr.lower()
    assert "php" in result.stderr.lower()


def test_policy_validator_rejects_force_non_boolean(tmp_path: Path) -> None:
    policy_content = """
mode:
  strategy: require
  max_bump: patch
merge_policy:
  allow_auto_merge: true
  force: maybe
production:
  branch: main
runtime:
  php:
    version: '8.3'
""".strip()

    policy_path = tmp_path / "policy.yml"
    policy_path.write_text(policy_content, encoding="utf-8")

    result = run_validator(policy_path)

    assert result.returncode == 1
    assert "merge_policy/force" in result.stderr


def test_example_settings_file_is_valid() -> None:
    result = run_validator(ROOT / "examples" / "composer-sentinel-settings.yml")

    assert result.returncode == 0, result.stderr


BASE_POLICY = "production:\n  branch: main\nruntime:\n  php:\n    version: '8.3'\n"


def test_policy_validator_rejects_removed_keys(tmp_path: Path) -> None:
    removed = {
        "self_update": "self_update:\n  enabled: true\n",
        "sync": "sync:\n  enable: true\n",
        "lock-only": "mode:\n  strategy: lock-only\n",
        "extensions": "runtime:\n  php:\n    version: '8.3'\n    extensions: [gd]\nproduction:\n  branch: main\n",
    }
    for name, snippet in removed.items():
        content = snippet if name == "extensions" else BASE_POLICY + snippet
        policy_path = tmp_path / f"{name}.yml"
        policy_path.write_text(content, encoding="utf-8")

        result = run_validator(policy_path)

        assert result.returncode == 1, (name, result.stdout)
        assert "::error::Policy validation error" in result.stderr, name


def test_policy_validator_from_env_skips_missing_policy(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(VALIDATOR), "--from-env", "--schema", str(SCHEMA)],
        capture_output=True,
        text=True,
        check=False,
        env={"GITHUB_WORKSPACE": str(tmp_path), "PATH": "/usr/bin:/bin"},
    )

    assert result.returncode == 0
    assert result.stdout == ""


def _run_from_env(tmp_path: Path, policy: str, **env: str) -> subprocess.CompletedProcess[str]:
    policy_path = tmp_path / ".github" / "composer-sentinel-settings.yml"
    policy_path.parent.mkdir(exist_ok=True)
    policy_path.write_text(policy, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(VALIDATOR), "--from-env", "--schema", str(SCHEMA)],
        capture_output=True,
        text=True,
        check=False,
        env={"GITHUB_WORKSPACE": str(tmp_path), "PATH": "/usr/bin:/bin", **env},
    )


def test_policy_validator_from_env_defaults_to_warn(tmp_path: Path) -> None:
    result = _run_from_env(tmp_path, BASE_POLICY + "pr:\n  draft: maybe\n")

    assert result.returncode == 0
    assert "::warning::Policy validation error at pr/draft" in result.stderr
    assert "::error::" not in result.stderr
    assert result.stderr.count("next minor/major release") == 1


def test_policy_validator_warn_mode_reports_missing_required_keys(tmp_path: Path) -> None:
    result = _run_from_env(tmp_path, "mode:\n  strategy: lock-only\n")

    assert result.returncode == 0
    assert "::warning::Policy validation error at runtime/php/version" in result.stderr
    assert "::warning::Policy validation error at production/branch" in result.stderr
    assert "::warning::Policy validation error at mode/strategy" in result.stderr


def test_policy_validator_warn_mode_survives_invalid_yaml(tmp_path: Path) -> None:
    result = _run_from_env(tmp_path, "mode: [unclosed\n")

    assert result.returncode == 0
    assert "::warning::Policy file" in result.stderr


def test_policy_validator_error_mode_via_env_or_input(tmp_path: Path) -> None:
    for env in ({"SENTINEL_POLICY_VALIDATION": "error"}, {"INPUT_POLICY_VALIDATION": "error"}):
        result = _run_from_env(tmp_path, BASE_POLICY + "pr:\n  draft: maybe\n", **env)

        assert result.returncode == 1, env
        assert "::error::Policy validation error at pr/draft" in result.stderr


def test_policy_validator_input_overrides_env(tmp_path: Path) -> None:
    result = _run_from_env(
        tmp_path,
        BASE_POLICY + "pr:\n  draft: maybe\n",
        SENTINEL_POLICY_VALIDATION="error",
        INPUT_POLICY_VALIDATION="warn",
    )

    assert result.returncode == 0
    assert "::warning::Policy validation error at pr/draft" in result.stderr
