"""Shared YAML helpers for Sentinel policy files.

PyYAML is always installed in the action image, so this replaces the
hand-rolled ``minimal_yaml_load`` fallback parsers that used to be copied
into several scripts. The name is kept so existing call sites only need an
import change.
"""

from __future__ import annotations

from typing import Any


def minimal_yaml_load(text: str) -> dict[str, Any]:
    """Parse YAML text and return it as a mapping.

    Returns an empty dict when the document is empty or not a mapping.
    Raises ``yaml.YAMLError`` on malformed input so callers can decide how to
    report it. PyYAML is imported lazily so scripts that never read a policy
    file do not require it.
    """
    import yaml

    loaded = yaml.safe_load(text)
    if isinstance(loaded, dict):
        return loaded
    return {}
