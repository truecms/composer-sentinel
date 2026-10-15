import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from yaml_util import minimal_yaml_load  # noqa: E402


def test_parses_nested_policy_mapping():
    text = """
runtime:
  php:
    version: "8.2"
merge_policy:
  allow_auto_merge: false
pr:
  labels: [security, deps]
"""
    data = minimal_yaml_load(text)
    assert data["runtime"]["php"]["version"] == "8.2"
    assert data["merge_policy"]["allow_auto_merge"] is False
    assert data["pr"]["labels"] == ["security", "deps"]


@pytest.mark.parametrize("text", ["", "# only a comment\n", "- a\n- b\n", "just a string"])
def test_non_mapping_documents_return_empty_dict(text):
    assert minimal_yaml_load(text) == {}


def test_malformed_yaml_raises():
    with pytest.raises(yaml.YAMLError):
        minimal_yaml_load("key: [unclosed\n")
