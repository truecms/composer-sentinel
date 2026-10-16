from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import release_notes


def test_resolve_release_notes_prefers_changelog_url():
    metadata = {
        "changelog": "https://example.org/project/changelog",
        "summary": "Security fixes for HTTP handling",
    }

    result = release_notes.resolve_release_notes(
        package="symfony/http-foundation",
        from_version="6.3.0",
        to_version="6.3.4",
        metadata=metadata,
    )

    assert result.url == "https://example.org/project/changelog"
    assert "Security" in result.highlight


def test_resolve_release_notes_builds_github_release_url():
    metadata = {
        "source": {"url": "https://github.com/symfony/http-foundation"},
    }

    result = release_notes.resolve_release_notes(
        package="symfony/http-foundation",
        from_version="6.3.0",
        to_version="6.3.4",
        metadata=metadata,
    )

    assert result.url == "https://github.com/symfony/http-foundation/releases/tag/v6.3.4"
    assert "symfony/http-foundation" in result.highlight


def test_resolve_release_notes_allows_github_ssh_source_url():
    metadata = {
        "source": {"url": "git@github.com:symfony/http-foundation.git"},
    }

    result = release_notes.resolve_release_notes(
        package="symfony/http-foundation",
        from_version="6.3.0",
        to_version="6.3.4",
        metadata=metadata,
    )

    assert result.url == "https://github.com/symfony/http-foundation/releases/tag/v6.3.4"
    assert result.source == "github"


def test_resolve_release_notes_rejects_github_impostor_hostname():
    metadata = {
        "source": {"url": "https://github.com.evil.example/symfony/http-foundation"},
    }

    result = release_notes.resolve_release_notes(
        package="symfony/http-foundation",
        from_version="6.3.0",
        to_version="6.3.4",
        metadata=metadata,
    )

    assert result.url == ""
    assert result.source == "packagist"


def test_resolve_release_notes_rejects_malformed_github_source_url():
    metadata = {
        "source": {"url": "https://github.com[.]evil/symfony/http-foundation"},
    }

    result = release_notes.resolve_release_notes(
        package="symfony/http-foundation",
        from_version="6.3.0",
        to_version="6.3.4",
        metadata=metadata,
    )

    assert result.url == ""
    assert result.source == "packagist"


def test_resolve_release_notes_rejects_malformed_github_repo_paths():
    malformed_urls = [
        "https://github.com/symfony/../http-foundation",
        "https://github.com/symfony/http-foundation/security",
        "https://github.com/symfony//http-foundation",
        "https://github.com/symfony/http\\foundation",
        "git@github.com:symfony/../http-foundation.git",
    ]

    for url in malformed_urls:
        result = release_notes.resolve_release_notes(
            package="symfony/http-foundation",
            from_version="6.3.0",
            to_version="6.3.4",
            metadata={"source": {"url": url}},
        )

        assert result.url == ""
        assert result.source == "packagist"
