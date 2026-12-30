"""Tests for altgen.source."""

import re

import pytest

from altgen.config import AppConfig, NewsConfig, SourceConfig, VersionsConfig
from altgen.source import (
    IPA_VERSION_KEY,
    VersionPatternError,
    build_news_entry,
    build_source,
    build_version_entry,
    effective_release_date,
    extract_match,
    resolve_version,
    serialize,
    short_date,
    version_from_tag,
    version_sort_key,
)

from conftest import make_asset, make_config, make_ipa_asset, make_release


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def test_version_from_tag():
    assert version_from_tag("v1.2.3", True) == "1.2.3"
    assert version_from_tag("v1.2.3", False) == "v1.2.3"
    assert version_from_tag("1.2.3", True) == "1.2.3"
    assert version_from_tag("v", True) == ""
    assert version_from_tag("", True) == ""


def test_short_date():
    assert short_date("2024-01-02T03:04:05Z") == "2024-01-02"
    assert short_date("2024-01-02T03:04:05.000Z") == "2024-01-02"
    assert re.match(r"^\d{4}-\d{2}-\d{2}$", short_date(""))  # now() fallback


def test_effective_release_date():
    normal = make_release(
        published="2024-01-01T00:00:00Z",
        created_at="2024-01-02T00:00:00Z",
        updated_at="2024-01-03T00:00:00Z",
    )
    assert effective_release_date(normal) == "2024-01-01T00:00:00Z"
    prerelease = make_release(
        prerelease=True,
        published="2024-01-01T00:00:00Z",
        created_at="2024-01-02T00:00:00Z",
        updated_at="2024-01-03T00:00:00Z",
    )
    assert effective_release_date(prerelease) == "2024-01-03T00:00:00Z"
    assert effective_release_date({"prerelease": True, "published_at": "2024-01-01T00:00:00Z"}) == "2024-01-01T00:00:00Z"


def test_extract_match_group_and_whole_match():
    pattern = re.compile(r"\+(\d+)\.ipa$", re.IGNORECASE)
    assert extract_match("App_ios_2.0.6+4915.ipa", pattern) == "4915"
    assert extract_match("App_ios_2.0.6.ipa", pattern) == ""
    assert extract_match("", pattern) == ""
    whole = re.compile(r"\d+")
    assert extract_match("abc123", whole) == "123"


# ---------------------------------------------------------------------------
# Version resolution
# ---------------------------------------------------------------------------

def test_resolve_version_defaults_to_tag():
    cfg = make_config()  # no version_pattern
    assert resolve_version(cfg, "1.2.3", "Release 1.2.3") == "1.2.3"
    assert resolve_version(cfg, "1.2.3", "") == "1.2.3"


def test_resolve_version_extracts_group_or_whole_match():
    cfg = make_config(
        versions=VersionsConfig(version_pattern=r"_(\d+\.\d+\.\d+)(?:_|\.ipa$)")
    )
    assert (
        resolve_version(cfg, "ipa2", "YouProExtra_21.24.3_1.3.1")
        == "21.24.3"
    )
    whole = make_config(versions=VersionsConfig(version_pattern=r"\d+\.\d+\.\d+"))
    assert resolve_version(whole, "ipa2", "App 1.3.1") == "1.3.1"


def test_resolve_version_errors_on_pattern_no_match():
    cfg = make_config(versions=VersionsConfig(version_pattern=r"v(\d+)"))
    with pytest.raises(VersionPatternError, match="version_source='tag'"):
        resolve_version(cfg, "1.2.3", "YouProExtra_21.24.3_1.3.1")
    with pytest.raises(VersionPatternError):
        resolve_version(cfg, "1.2.3", "")


def test_resolve_version_uses_ipa_version():
    cfg = make_config(versions=VersionsConfig(version_source="ipa"))
    assert resolve_version(cfg, "nightly", "3.8.11") == "3.8.11"
    with pytest.raises(VersionPatternError, match="no version could be read"):
        resolve_version(cfg, "nightly", "")


def test_build_source_uses_preloaded_ipa_version():
    """version_source = \"ipa\": the version preloaded from Info.plist wins;
    the news identifier still uses the raw tag."""
    cfg = make_config(versions=VersionsConfig(version_source="ipa"))
    asset = make_asset("LiveContainer+SideStore.ipa")
    asset[IPA_VERSION_KEY] = "3.8.11"
    release = make_release(tag="nightly", assets=[asset])
    data = build_source(cfg, [release])
    entry = data["apps"][0]["versions"][0]
    assert entry["version"] == "3.8.11"
    assert data["news"][0]["identifier"] == "App-release-nightly"
    assert data["news"][0]["title"] == "App 3.8.11 - 01 Jan 2024"


def test_build_source_errors_without_ipa_version():
    cfg = make_config(versions=VersionsConfig(version_source="ipa"))
    release = make_release(
        tag="nightly",
        assets=[make_asset("LiveContainer+SideStore.ipa")],
    )
    with pytest.raises(VersionPatternError, match="no version could be read"):
        build_source(cfg, [release])


# ---------------------------------------------------------------------------
# Version entries
# ---------------------------------------------------------------------------

def test_version_entry_key_order_with_build_version():
    cfg = make_config(
        app=AppConfig(name="A", bundle_identifier="b", min_os_version="14.0"),
        versions=VersionsConfig(build_version_pattern=r"\+(\d+)\.ipa$"),
    )
    entry = build_version_entry(
        cfg,
        make_release(tag="v1.0.0"),
        make_ipa_asset(),
        "1.0.0",
    )
    assert list(entry.keys()) == [
        "version",
        "buildVersion",
        "date",
        "localizedDescription",
        "downloadURL",
        "size",
        "minOSVersion",
    ]
    assert entry["buildVersion"] == "45"
    assert entry["size"] == 12345


def test_version_entry_omits_build_version_and_min_os():
    cfg = make_config(app=AppConfig(name="A", bundle_identifier="b"))
    entry = build_version_entry(
        cfg,
        make_release(tag="v1.0.0"),
        make_ipa_asset(),
        "1.0.0",
    )
    assert list(entry.keys()) == [
        "version",
        "date",
        "localizedDescription",
        "downloadURL",
        "size",
    ]


def test_version_entry_description_fallback_chain():
    app = AppConfig(name="A", bundle_identifier="b", description="Fallback text")
    cfg = make_config(app=app)
    release = make_release(body="  Actual body  ")
    entry = build_version_entry(cfg, release, make_ipa_asset(), "1.0.0")
    assert entry["localizedDescription"] == "Actual body"

    release = make_release(body="   ")
    entry = build_version_entry(cfg, release, make_ipa_asset(), "1.0.0")
    assert entry["localizedDescription"] == "Fallback text"

    cfg = make_config(app=AppConfig(name="A", bundle_identifier="b"))
    entry = build_version_entry(cfg, release, make_ipa_asset(), "1.0.0")
    assert entry["localizedDescription"] == ""


# ---------------------------------------------------------------------------
# Source building
# ---------------------------------------------------------------------------

def test_source_skeleton_key_order_and_optionals():
    cfg = make_config(
        source=SourceConfig(
            name="Src",
            subtitle="Sub",
            description="Desc",
            icon_url="https://e.com/icon.png",
            website="https://e.com",
            tint_color="#ABCDEF",
        ),
        app=AppConfig(
            name="App",
            bundle_identifier="com.x.y",
            icon_url="https://e.com/icon.png",
            screenshots=("https://e.com/s1.png",),
            tint_color="#ABCDEF",
            category="utilities",
        ),
    )
    data = build_source(cfg, [])
    assert list(data.keys()) == [
        "name",
        "subtitle",
        "description",
        "iconURL",
        "website",
        "tintColor",
        "apps",
        "news",
    ]
    app = data["apps"][0]
    assert list(app.keys()) == [
        "name",
        "bundleIdentifier",
        "developerName",
        "subtitle",
        "localizedDescription",
        "iconURL",
        "screenshots",
        "tintColor",
        "category",
        "versions",
    ]
    assert app["category"] == "utilities"


def test_source_omits_unset_optionals():
    cfg = make_config(
        app=AppConfig(
            name="A",
            bundle_identifier="b",
            icon_url="https://e.com/i.png",
            screenshots=(),
            tint_color=None,
            category=None,
        ),
    )
    data = build_source(cfg, [])
    assert "iconURL" not in data
    assert "website" not in data
    assert "tintColor" not in data
    app = data["apps"][0]
    assert "screenshots" not in app
    assert "tintColor" not in app
    assert "category" not in app


def test_drafts_and_prereleases_skipped():
    cfg = make_config()
    releases = [
        make_release(tag="v3.0.0", draft=True),
        make_release(tag="v2.0.0", prerelease=True),
        make_release(tag="v1.0.0"),
    ]
    data = build_source(cfg, releases)
    assert [v["version"] for v in data["apps"][0]["versions"]] == ["1.0.0"]
    assert [n["identifier"] for n in data["news"]] == ["App-release-v1.0.0"]


def test_prereleases_included_when_configured():
    cfg = make_config(
        versions=VersionsConfig(include_prereleases=True, max_versions=None)
    )
    releases = [
        make_release(tag="v2.0.0", prerelease=True),
        make_release(tag="v1.0.0"),
    ]
    data = build_source(cfg, releases)
    assert [v["version"] for v in data["apps"][0]["versions"]] == [
        "2.0.0",
        "1.0.0",
    ]


def test_build_version_pattern_uses_selected_source():
    release = make_release(
        tag="v1.2.3+11",
        name="Release build-22",
        assets=[make_asset("App build-33.ipa")],
    )
    for source, expected in (
        ("tag", "11"),
        ("release", "22"),
        ("filename", "33"),
    ):
        cfg = make_config(
            versions=VersionsConfig(
                build_version_pattern=r"(\d+)(?:\.ipa)?$",
                build_version_source=source,
            )
        )
        data = build_source(cfg, [release])
        assert data["apps"][0]["versions"][0]["buildVersion"] == expected


def test_release_without_ipa_is_skipped_including_news():
    cfg = make_config()
    releases = [
        make_release(tag="v1.0.0", assets=[make_asset("App.apk")]),
        make_release(tag="v0.9.0", assets=[]),
    ]
    data = build_source(cfg, releases)
    assert data["apps"][0]["versions"] == []
    assert data["news"] == []


def test_empty_tag_skipped():
    cfg = make_config()
    data = build_source(cfg, [make_release(tag="v")])
    assert data["apps"][0]["versions"] == []


def test_multiple_ipas_yield_multiple_versions_single_news():
    cfg = make_config(
        versions=VersionsConfig(
            max_versions=None,
            build_version_pattern=r"\+(\d+)\.ipa$",
        )
    )
    release = make_release(
        tag="v1.0.0",
        assets=[make_ipa_asset(build="1"), make_ipa_asset(build="2")],
    )
    data = build_source(cfg, [release])
    versions = data["apps"][0]["versions"]
    assert [v["buildVersion"] for v in versions] == ["1", "2"]
    assert len(data["news"]) == 1


def test_versions_sorted_by_date_then_version_desc():
    cfg = make_config(versions=VersionsConfig(max_versions=None))
    releases = [
        make_release(tag="v2.9.0", published="2024-01-02T00:00:00Z"),
        make_release(tag="v2.10.0", published="2024-01-01T00:00:00Z"),
    ]
    data = build_source(cfg, releases)
    assert [v["version"] for v in data["apps"][0]["versions"]] == [
        "2.9.0",
        "2.10.0",
    ]


def test_prerelease_uses_updated_at_for_sort_and_output_date():
    cfg = make_config(
        versions=VersionsConfig(include_prereleases=True, max_versions=None)
    )
    releases = [
        make_release(
            tag="v1.0.0",
            published="2024-03-01T00:00:00Z",
            created_at="2024-03-01T00:00:00Z",
        ),
        make_release(
            tag="nightly",
            prerelease=True,
            published="2023-01-04T14:07:28Z",
            created_at="2023-01-04T14:07:28Z",
            updated_at="2024-04-01T00:00:00Z",
        ),
    ]
    data = build_source(cfg, releases)
    assert [v["version"] for v in data["apps"][0]["versions"]] == [
        "nightly",
        "1.0.0",
    ]
    assert data["apps"][0]["versions"][0]["date"] == "2024-04-01T00:00:00Z"
    assert data["news"][0]["identifier"] == "App-release-nightly"
    assert data["news"][0]["date"] == "2024-04-01T00:00:00Z"


def test_version_sort_key_compares_segments_numerically():
    assert version_sort_key("0.3.12") > version_sort_key("0.3.9")
    assert version_sort_key("2.10.0") > version_sort_key("2.9.0")
    assert version_sort_key("2.0.9.1") > version_sort_key("2.0.9")
    # Non-numeric segments order after numeric ones, deterministically and
    # without a mixed int/str comparison crash.
    assert version_sort_key("1.0.0-beta") > version_sort_key("1.0.0")


def test_same_day_releases_rank_newest_by_version():
    """Releases published the same day (kumone-style multi-release day) must
    pick the numerically newest version, not a lexicographically larger
    string like ``0.3.9`` over ``0.3.12``."""
    cfg = make_config(versions=VersionsConfig(max_versions=None))
    releases = [
        make_release(tag="v0.3.9", published="2026-08-27T08:32:20Z"),
        make_release(tag="v0.3.10", published="2026-08-27T08:58:40Z"),
        make_release(tag="v0.3.11", published="2026-08-27T09:38:19Z"),
        make_release(tag="v0.3.12", published="2026-08-27T10:28:37Z"),
    ]
    data = build_source(cfg, releases)
    assert [v["version"] for v in data["apps"][0]["versions"]] == [
        "0.3.12",
        "0.3.11",
        "0.3.10",
        "0.3.9",
    ]


def test_same_day_versions_default_keeps_numerically_newest():
    cfg = make_config()  # max_versions defaults to 1
    releases = [
        make_release(tag="v0.3.9", published="2026-08-27T08:32:20Z"),
        make_release(tag="v0.3.12", published="2026-08-27T10:28:37Z"),
    ]
    data = build_source(cfg, releases)
    assert [v["version"] for v in data["apps"][0]["versions"]] == ["0.3.12"]
    assert [n["identifier"] for n in data["news"]] == ["App-release-v0.3.12"]


def test_news_sorted_by_date_desc():
    cfg = make_config(versions=VersionsConfig(max_versions=None))
    releases = [
        make_release(tag="v1.0.0", published="2024-01-01T00:00:00Z"),
        make_release(tag="v2.0.0", published="2024-02-01T00:00:00Z"),
    ]
    data = build_source(cfg, releases)
    assert [n["identifier"] for n in data["news"]] == [
        "App-release-v2.0.0",
        "App-release-v1.0.0",
    ]
    # News dates carry the full release timestamp, like version-entry
    # dates.
    assert [n["date"] for n in data["news"]] == [
        "2024-02-01T00:00:00Z",
        "2024-01-01T00:00:00Z",
    ]


def test_same_day_news_sorted_by_full_timestamp():
    """Same-day releases all share a short date, so news must order by the
    full published timestamp, not by the emitted date string."""
    cfg = make_config(versions=VersionsConfig(max_versions=None))
    releases = [
        make_release(tag="v0.3.9", published="2026-08-27T08:32:20Z"),
        make_release(tag="v0.3.12", published="2026-08-27T10:28:37Z"),
        make_release(tag="v0.3.10", published="2026-08-27T08:58:40Z"),
    ]
    data = build_source(cfg, releases)
    assert [n["identifier"] for n in data["news"]] == [
        "App-release-v0.3.12",
        "App-release-v0.3.10",
        "App-release-v0.3.9",
    ]
    assert [n["date"] for n in data["news"]] == [
        "2026-08-27T10:28:37Z",
        "2026-08-27T08:58:40Z",
        "2026-08-27T08:32:20Z",
    ]


def test_default_keeps_only_latest_version():
    """max_versions defaults to 1: the newest release wins, older versions
    are dropped — and their news entries with them (one news per version)."""
    cfg = make_config()
    releases = [
        make_release(tag="v1.0.0", published="2024-01-01T00:00:00Z"),
        make_release(tag="v2.0.0", published="2024-02-01T00:00:00Z"),
    ]
    data = build_source(cfg, releases)
    assert [v["version"] for v in data["apps"][0]["versions"]] == ["2.0.0"]
    assert [n["identifier"] for n in data["news"]] == ["App-release-v2.0.0"]


def test_max_versions_caps_after_sort():
    cfg = make_config(versions=VersionsConfig(max_versions=1))
    releases = [
        make_release(tag="v1.0.0", published="2024-01-01T00:00:00Z"),
        make_release(tag="v2.0.0", published="2024-02-01T00:00:00Z"),
    ]
    data = build_source(cfg, releases)
    assert [v["version"] for v in data["apps"][0]["versions"]] == ["2.0.0"]


def test_news_max_entries_caps_after_sort():
    cfg = make_config(
        versions=VersionsConfig(max_versions=None),
        news=NewsConfig(max_entries=1),
    )
    releases = [
        make_release(tag="v1.0.0", published="2024-01-01T00:00:00Z"),
        make_release(tag="v2.0.0", published="2024-02-01T00:00:00Z"),
    ]
    data = build_source(cfg, releases)
    assert [n["identifier"] for n in data["news"]] == ["App-release-v2.0.0"]


def test_news_disabled():
    cfg = make_config(news=NewsConfig(enabled=False))
    data = build_source(cfg, [make_release(tag="v1.0.0")])
    assert data["news"] == []


def test_news_entry_fields_and_template():
    cfg = make_config(
        app=AppConfig(
            name="MyApp",
            bundle_identifier="com.x.y",
            tint_color="#123456",
        ),
        news=NewsConfig(
            title_template="{name} — {version}!",
            caption_template="New {name} update available!",
            image_url="https://e.com/news.png",
        ),
    )
    release = make_release(tag="v1.0.0", name="Big release")
    entry = build_news_entry(cfg, release, "1.0.0", "v1.0.0")
    # AltStore news spec key order: appID first (when configured)
    assert list(entry.keys()) == [
        "appID",
        "title",
        "identifier",
        "caption",
        "date",
        "tintColor",
        "imageURL",
        "notify",
        "url",
    ]
    assert entry["appID"] == "com.x.y"
    assert entry["title"] == "MyApp — 1.0.0!"
    # identifier prefixes the raw tag with the app name; the date is the
    # full release timestamp
    assert entry["identifier"] == "MyApp-release-v1.0.0"
    assert entry["date"] == "2024-01-01T00:00:00Z"
    assert entry["caption"] == "New MyApp update available!"
    assert entry["imageURL"] == "https://e.com/news.png"
    assert entry["url"] == "https://github.com/owner/App/releases/tag/v1.0.0"


def test_news_defaults_use_bundle_identifier_as_app_id():
    """appID is the app's bundle_identifier; tintColor and imageURL are
    omitted when unconfigured."""
    cfg = make_config()
    entry = build_news_entry(cfg, make_release(tag="v1.0.0"), "1.0.0", "v1.0.0")
    assert list(entry.keys()) == [
        "appID",
        "title",
        "identifier",
        "caption",
        "date",
        "notify",
        "url",
    ]
    assert entry["appID"] == "com.owner.app"
    assert entry["title"] == "App 1.0.0 - 01 Jan 2024"
    assert entry["caption"] == "App 1.0.0 is available."


def test_news_default_title_has_humanized_date():
    """The default title template is "{name} {version} - {date}"."""
    cfg = make_config()
    release = make_release(tag="v1.0.0", published="2026-08-07T22:33:10Z")
    entry = build_news_entry(cfg, release, "1.0.0", "v1.0.0")
    assert entry["title"] == "App 1.0.0 - 07 Aug 2026"


def test_custom_asset_pattern():
    cfg = make_config(versions=VersionsConfig(asset_pattern=r"ios.*\.ipa$"))
    release = make_release(
        tag="v1.0.0",
        assets=[make_asset("MyApp_ios_1.0.0.ipa"), make_asset("MyApp_android.apk")],
    )
    data = build_source(cfg, [release])
    assert len(data["apps"][0]["versions"]) == 1


# ---------------------------------------------------------------------------
# Version extraction from tag / release name / asset filename
# ---------------------------------------------------------------------------

def test_version_pattern_uses_tag_by_default():
    cfg = make_config(versions=VersionsConfig(version_pattern=r"(\d+\.\d+\.\d+)$"))
    release = make_release(
        tag="v2.3.4",
        name="App release 9.9.9",
        assets=[make_asset("App.ipa")],
    )
    data = build_source(cfg, [release])
    assert data["apps"][0]["versions"][0]["version"] == "2.3.4"


def test_version_extracted_from_release_name():
    """A tag without a version (e.g. youproextra-ipa2) is replaced by the
    version in the release name; news identifier uses the raw tag (with the
    app name as a prefix)."""
    cfg = make_config(
        versions=VersionsConfig(
            version_pattern=r"_(\d+\.\d+\.\d+)$",
            version_source="release",
        )
    )
    release = make_release(
        tag="youproextra-ipa2",
        name="YouProExtra_21.24.3_1.3.1",
        assets=[make_asset("YouProExtra_21.24.3_1.3.1.ipa")],
    )
    data = build_source(cfg, [release])
    entry = data["apps"][0]["versions"][0]
    assert entry["version"] == "1.3.1"
    news = data["news"][0]
    assert news["identifier"] == "App-release-youproextra-ipa2"
    assert news["title"] == "App 1.3.1 - 01 Jan 2024"


def test_version_extracted_from_release_body():
    """release_body searches GitHub's release description/body with the regex."""
    cfg = make_config(
        versions=VersionsConfig(
            version_pattern=r"(?im)^Version:\s*v?(\d+\.\d+\.\d+)$",
            version_source="release_body",
        )
    )
    release = make_release(
        tag="nightly",
        name="Nightly build",
        body="## Release notes\n\nVersion: v4.5.6\n",
        assets=[make_asset("App.ipa")],
    )
    data = build_source(cfg, [release])
    entry = data["apps"][0]["versions"][0]
    assert entry["version"] == "4.5.6"
    assert data["news"][0]["title"] == "App 4.5.6 - 01 Jan 2024"

    # A missing match is an explicit error rather than a misleading tag value.
    release["body"] = "No version listed"
    with pytest.raises(
        VersionPatternError,
        match="version_source='release_body'.*release tag 'nightly'",
    ):
        build_source(cfg, [release])

    asset = release["assets"][0]
    asset[IPA_VERSION_KEY] = "4.5.7"
    warnings = []
    fallback = build_source(cfg, [release], warn=warnings.append)
    assert fallback["apps"][0]["versions"][0]["version"] == "4.5.7"
    assert len(warnings) == 1
    assert "using IPA version '4.5.7' instead" in warnings[0]


def test_version_extracted_from_filename_per_asset():
    """version_source = \"filename\": each asset carries its own version."""
    cfg = make_config(
        versions=VersionsConfig(
            max_versions=None,
            version_pattern=r"_(\d+\.\d+\.\d+)\+",
            version_source="filename",
        )
    )
    release = make_release(
        tag="v1.0.0",
        assets=[
            make_ipa_asset(version="2.5.0", build="1"),
            make_ipa_asset(version="2.4.0", build="2"),
        ],
    )
    data = build_source(cfg, [release])
    versions = data["apps"][0]["versions"]
    assert [v["version"] for v in versions] == ["2.5.0", "2.4.0"]


def test_filename_versions_news_follows_max_versions():
    """News is kept when any of a release's per-asset versions survives the
    max_versions cap; a release whose versions are all capped is dropped."""
    cfg = make_config(
        versions=VersionsConfig(
            max_versions=2,
            version_pattern=r"_(\d+\.\d+\.\d+)\+",
            version_source="filename",
        )
    )
    releases = [
        make_release(
            tag="v1.0.0",
            published="2024-01-01T00:00:00Z",
            assets=[make_ipa_asset(version="1.0.0", build="1")],
        ),
        make_release(
            tag="v2.0.0",
            published="2024-02-01T00:00:00Z",
            assets=[
                make_ipa_asset(version="2.5.0", build="1"),
                make_ipa_asset(version="2.4.0", build="2"),
            ],
        ),
    ]
    data = build_source(cfg, releases)
    assert [v["version"] for v in data["apps"][0]["versions"]] == [
        "2.5.0",
        "2.4.0",
    ]
    # News title uses the extracted version, and only the kept release's
    # news survives.
    assert [n["identifier"] for n in data["news"]] == ["App-release-v2.0.0"]
    assert data["news"][0]["title"] == "App 2.5.0 - 01 Feb 2024"


def test_duplicate_versions_news_follows_max_versions():
    """Releases resolving to the same version string are matched by
    release, not by version string: with max_versions=1 only the newest
    release keeps its news, so news count matches versions count."""
    releases = [
        make_release(
            tag="release-v1.2.3-2026-08-07",
            published="2026-08-07T03:44:22Z",
        ),
        make_release(
            tag="release-v1.2.3-2026-08-14",
            published="2026-08-14T01:56:21Z",
        ),
        make_release(
            tag="release-v1.2.3-2026-08-21",
            published="2026-08-21T01:18:29Z",
        ),
    ]
    # Default max_versions=1: only the newest release keeps both version
    # and news.
    capped = build_source(
        make_config(versions=VersionsConfig(version_pattern=r"(\d+\.\d+\.\d+)")),
        releases,
    )
    assert [v["version"] for v in capped["apps"][0]["versions"]] == ["1.2.3"]
    assert [n["identifier"] for n in capped["news"]] == [
        "App-release-release-v1.2.3-2026-08-21",
    ]
    # No cap: one version + one news per release, counts stay equal.
    uncapped = build_source(
        make_config(
            versions=VersionsConfig(
                version_pattern=r"(\d+\.\d+\.\d+)", max_versions=None
            )
        ),
        releases,
    )
    assert len(uncapped["apps"][0]["versions"]) == 3
    assert [n["identifier"] for n in uncapped["news"]] == [
        "App-release-release-v1.2.3-2026-08-21",
        "App-release-release-v1.2.3-2026-08-14",
        "App-release-release-v1.2.3-2026-08-07",
    ]


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def test_serialize_indent_unicode_and_trailing_newline():
    text = serialize({"name": "テスト", "apps": []})
    assert text.endswith("\n")
    assert "テスト" in text  # ensure_ascii=False
    assert "\n  " in text  # indent=2
