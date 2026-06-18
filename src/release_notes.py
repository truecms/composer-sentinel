"""Derive release notes links and highlights for Composer Sentinel updates."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional
import urllib.parse


@dataclass
class ReleaseNotes:
    """Resolved release notes metadata for a dependency update."""

    url: str
    highlight: str
    source: str = "packagist"


def _github_release_url(repo_url: str, to_version: str) -> Optional[str]:
    if not repo_url:
        return None

    repo_path: Optional[str]
    if repo_url.startswith("git@github.com:"):
        repo_path = repo_url.removeprefix("git@github.com:")
    else:
        parsed = urllib.parse.urlparse(repo_url)
        if parsed.scheme != "https" or parsed.hostname != "github.com":
            return None
        repo_path = parsed.path.lstrip("/")

    repo_path = repo_path.rstrip("/")
    if repo_path.endswith(".git"):
        repo_path = repo_path[:-4]
    if not repo_path:
        return None

    tag = to_version
    if not tag.startswith("v"):
        tag = f"v{tag}"
    encoded_tag = urllib.parse.quote(tag, safe="")
    return f"https://github.com/{repo_path}/releases/tag/{encoded_tag}"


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
