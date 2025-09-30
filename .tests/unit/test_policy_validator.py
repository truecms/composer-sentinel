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
