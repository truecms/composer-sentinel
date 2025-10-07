"""Shim package that proxies to the src/ai_patch_recovery implementation."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


_THIS_DIR = Path(__file__).resolve().parent
_SRC_PACKAGE = _THIS_DIR.parent / "src" / "ai_patch_recovery"

if not _SRC_PACKAGE.exists():  # pragma: no cover - defensive guard
    raise ImportError("Expected src/ai_patch_recovery package is missing")

_SPEC = importlib.util.spec_from_file_location(
    "ai_patch_recovery",
    _SRC_PACKAGE / "__init__.py",
    submodule_search_locations=[str(_SRC_PACKAGE)],
)
if _SPEC is None or _SPEC.loader is None:  # pragma: no cover - defensive guard
    raise ImportError("Unable to load ai_patch_recovery implementation")

_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules[__name__] = _MODULE
_SPEC.loader.exec_module(_MODULE)

_MODULE.__package__ = "ai_patch_recovery"
_MODULE.__name__ = "ai_patch_recovery"
_MODULE.__file__ = str(_SRC_PACKAGE / "__init__.py")
_MODULE.__path__ = [str(_SRC_PACKAGE)]
_MODULE.__spec__ = _SPEC

globals().update(_MODULE.__dict__)
