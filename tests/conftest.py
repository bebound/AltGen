"""Shared factories and helpers for altgen tests."""

import io
import json
import plistlib
import zipfile
from pathlib import Path

import pytest

from altgen.config import (
    AltgenConfig,
    AppConfig,
    GitHubConfig,
    NewsConfig,
    OutputConfig,
    SourceConfig,
    VersionsConfig,
)

FIXTURES = Path(__file__).parent / "fixtures"


def make_release(
    tag="v1.2.3",
    name="Release 1.2.3",
    body="Some changes",
    published="2024-01-01T00:00:00Z",
    created_at=None,
    updated_at=None,
    draft=False,
    prerelease=False,
    assets=None,
):
    # Defaults to one matching IPA asset; pass assets=[...] to override.
    if assets is None:
        assets = [make_ipa_asset()]
    return {
        "tag_name": tag,
        "name": name,
        "body": body,
        "published_at": published,
        "created_at": created_at if created_at is not None else published,
        "updated_at": updated_at if updated_at is not None else published,
        "draft": draft,
        "prerelease": prerelease,
        "assets": assets,
    }


def make_asset(name="App_ios_1.2.3+45.ipa", size=12345, url=None):
    return {
        "name": name,
        "size": size,
        "browser_download_url": url or f"https://example.com/dl/{name}",
    }


def make_ipa_asset(version="1.2.3", build="45", size=12345):
    return make_asset(f"App_ios_{version}+{build}.ipa", size=size)


def make_ipa_bytes(info=None, extra=None) -> bytes:
    """A minimal IPA (zip) with ``Payload/App.app/Info.plist``.

    ``info`` is a dict written to that plist; pass ``None`` to omit it.
    ``extra`` maps additional archive members to their contents.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        if info is not None:
            archive.writestr(
                "Payload/App.app/Info.plist", plistlib.dumps(info)
            )
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return buffer.getvalue()


def make_config(**overrides) -> AltgenConfig:
    """AltgenConfig with sensible defaults for unit tests."""
    kwargs = dict(
        github=GitHubConfig(repo="owner/App"),
        source=SourceConfig(name="App"),
        app=AppConfig(name="App", bundle_identifier="com.owner.app"),
        versions=VersionsConfig(),
        news=NewsConfig(),
        output=OutputConfig(),
        config_dir=Path("."),
    )
    kwargs.update(overrides)
    return AltgenConfig(**kwargs)


def write_config(tmp_path, text, name="app.toml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def piliplus_releases():
    return json.loads((FIXTURES / "piliplus_releases.json").read_text())


@pytest.fixture
def piliplus_expected():
    return (FIXTURES / "piliplus_expected.json").read_text(encoding="utf-8")
