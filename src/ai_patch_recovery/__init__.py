"""Sentinel AI patch recovery helper package (placeholder).

This module tree is populated incrementally across tasks.  The initial
implementation only establishes importable modules so the new unit and contract
tests execute in a controlled red state until their concrete behaviour lands.
"""

from .orchestrator import main, parse_args

__all__ = [
    "models",
    "logging",
    "prompt",
    "composer",
    "summary",
    "client",
    "main",
    "parse_args",
]
