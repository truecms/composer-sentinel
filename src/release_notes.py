"""Derive release notes links and highlights for Composer Sentinel updates."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass
class ReleaseNotes:
    """Resolved release notes metadata for a dependency update."""

    url: str
    highlight: str
    source: str = "packagist"


def _github_release_url(repo_url: str, to_version: str) -> Optional[str]:
    if not repo_url:
        return None
    if repo_url.endswith(".git"):
        repo_url = repo_url[:-4]
    if repo_url.startswith("git@github.com:"):
        repo_url = repo_url.replace("git@github.com:", "https://github.com/")
    if not repo_url.startswith("https://github.com/"):
        return None
    tag = to_version
    if not tag.startswith("v"):
        tag = f"v{tag}"
    return f"{repo_url}/releases/tag/{tag}"


def resolve_release_notes(
    *,
    package: str,
    from_version: str,
    to_version: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> ReleaseNotes:
    """Return release notes information for a dependency update."""

    metadata = metadata or {}
    changelog = metadata.get("changelog")
    if isinstance(changelog, str) and changelog.strip():
        url = changelog.strip()
        highlight = metadata.get("summary") or f"{package} {from_version} → {to_version}"
        return ReleaseNotes(url=url, highlight=str(highlight))

    source_block = metadata.get("source")
    if isinstance(source_block, dict):
        repo_url = source_block.get("url", "")
        github_url = _github_release_url(repo_url, to_version)
        if github_url:
            highlight = metadata.get("summary") or f"{package} updated to {to_version}"
            return ReleaseNotes(url=github_url, highlight=str(highlight), source="github")

    default_highlight = metadata.get("summary") or f"{package} {from_version} → {to_version}"
    return ReleaseNotes(url="", highlight=str(default_highlight))


__all__ = ["ReleaseNotes", "resolve_release_notes"]
