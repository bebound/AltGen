"""Build AltStore apps.json source documents — pure functions, no network.

JSON key order follows the AltStore source spec and is stable, so output
is byte-for-byte reproducible for a given config + release list.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime, timezone

from altgen.config import AltgenConfig

# Asset key where the CLI preloads the version read from the IPA's
# Info.plist (version_source = "ipa"). Kept out of the output document.
IPA_VERSION_KEY = "_altgen_ipa_version"
IPA_VERSION_ERROR_KEY = "_altgen_ipa_version_error"
IPA_VERSION_SKIPPED_KEY = "_altgen_ipa_version_skipped"


class VersionPatternError(ValueError):
    """Version extraction failed and no usable IPA fallback was available."""


def iso_datetime(value: str) -> str:
    """Return an ISO-8601 datetime string; fall back to *now* if empty."""
    if not value:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return value.replace(".000", "")


def effective_release_date(release: dict) -> str:
    """Date used for version/news entries and sorting.

    Prereleases use the release ``updated_at`` because rolling tags keep a
    stale ``published_at`` while the release is refreshed. Normal releases
    use ``published_at``. Falls back to the other timestamps when the
    preferred field is missing.
    """
    if release.get("prerelease"):
        for key in ("updated_at", "published_at", "created_at"):
            value = release.get(key)
            if isinstance(value, str) and value.strip():
                return value
    for key in ("published_at", "created_at", "updated_at"):
        value = release.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def short_date(value: str) -> str:
    """Return only the date portion (YYYY-MM-DD) of an ISO datetime."""
    return iso_datetime(value).split("T", 1)[0]


def human_date(value: str) -> str:
    """Format the date portion of an ISO datetime as '07 Aug 2026' (for
    news title templates)."""
    return datetime.strptime(short_date(value), "%Y-%m-%d").strftime(
        "%d %b %Y"
    )


def version_from_tag(tag: str, strip_v_prefix: bool) -> str:
    """Release tag minus a leading ``v`` (when configured); ``""`` for
    an empty tag."""
    if strip_v_prefix and tag.startswith("v"):
        return tag[1:]
    return tag


def extract_match(value: str, pattern: re.Pattern) -> str:
    """Extract a substring via ``pattern``.

    Uses capture group 1 when the pattern has groups, otherwise the whole
    match. Returns ``""`` when ``value`` is empty or nothing matches.
    """
    if not value:
        return ""
    match = pattern.search(value)
    if not match:
        return ""
    if match.groups():
        return match.group(1)
    return match.group(0)


def resolve_version(
    cfg: AltgenConfig,
    tag_version: str,
    source_value: str,
    *,
    context: str | None = None,
) -> str:
    """App version for one release asset.

    With ``version_pattern`` configured, extract from the selected
    source (the release tag by default, the release ``name`` for
    ``version_source = "release"``, the release description/body for
    ``version_source = "release_body"``, or the asset filename for
    ``version_source = "filename"``). When a pattern is configured, a
    non-match raises :class:`VersionPatternError`; without a pattern, the
    tag-derived version is used. With
    ``version_source = "ipa"``, ``source_value`` is the version preloaded
    from the IPA's Info.plist; a missing IPA version raises
    :class:`VersionPatternError`.
    """
    where = f" for {context}" if context else ""
    if cfg.versions.version_source == "ipa":
        if source_value:
            return source_value
        raise VersionPatternError(
            f"[versions] no version could be read from the IPA{where}"
        )
    if cfg.versions.version_pattern is None:
        return tag_version
    extracted = extract_match(source_value or "", cfg.version_re)
    if extracted:
        return extracted
    raise VersionPatternError(
        f"[versions] version_pattern {cfg.versions.version_pattern!r} did not "
        f"match version_source={cfg.versions.version_source!r}{where}"
    )


def _version_part(part: str) -> tuple[int, int | str]:
    """One dot-separated segment of a version as a sortable component.

    Numeric segments become ``(0, int)``, everything else ``(1, str)``; the
    type tag keeps every component comparable with its peers (a numeric and
    a textual segment at the same position never reach a mixed int/str
    comparison).
    """
    return (0, int(part)) if part.isdigit() else (1, part)


def version_sort_key(version: str) -> tuple[tuple[int, int | str], ...]:
    """Numeric-aware sort key for a version string.

    Each dot-separated segment is compared as an integer when numeric, so
    ``"0.3.12"`` sorts after ``"0.3.9"`` — unlike plain string comparison,
    where ``"0.3.9" > "0.3.12"``. Non-numeric segments (e.g. ``"fix"``)
    fall back to string ordering.
    """
    return tuple(_version_part(p) for p in version.split("."))


def build_version_entry(
    cfg: AltgenConfig, release: dict, asset: dict, version: str
) -> dict:
    """One AltStore version entry for one release asset."""
    download_url = asset.get("browser_download_url", "")
    release_body = (release.get("body") or "").strip() or cfg.app.description or ""
    build_version = ""
    if cfg.build_re is not None:
        if cfg.versions.build_version_source == "tag":
            build_value = release.get("tag_name") or ""
        elif cfg.versions.build_version_source == "release":
            build_value = release.get("name") or ""
        else:
            build_value = asset.get("name") or ""
        build_version = extract_match(build_value, cfg.build_re)

    entry: dict = {"version": version}
    if build_version:
        entry["buildVersion"] = build_version
    entry["date"] = iso_datetime(effective_release_date(release))
    entry["localizedDescription"] = release_body
    entry["downloadURL"] = download_url
    entry["size"] = asset.get("size", 0)
    if cfg.app.min_os_version is not None:
        entry["minOSVersion"] = cfg.app.min_os_version
    return entry


def build_news_entry(
    cfg: AltgenConfig, release: dict, version: str, tag: str
) -> dict:
    """One AltStore news entry for one release.

    Key order follows the AltStore news spec. ``appID`` is the app's
    ``bundle_identifier``. The date is the full release timestamp
    (``YYYY-MM-DDTHH:MM:SSZ``, like version entries), and the identifier is
    derived from the app name and release tag
    (``<app-name>-release-<tag>``). Title and caption templates may use
    ``{name}``, ``{version}``, ``{tag}``, and ``{date}`` (humanized, e.g.
    07 Aug 2026) placeholders.
    """
    published = effective_release_date(release)
    fmt = {
        "name": cfg.app.name,
        "version": version,
        "tag": tag,
        "date": human_date(published),
    }
    title = cfg.news.title_template.format(**fmt)
    caption = cfg.news.caption_template.format(**fmt)
    entry: dict = {
        "appID": cfg.app.bundle_identifier,
        "title": title,
        "identifier": f"{cfg.app.name}-release-{tag}",
        "caption": caption,
        "date": iso_datetime(published),
    }
    if cfg.app.tint_color is not None:
        entry["tintColor"] = cfg.app.tint_color
    if cfg.news.image_url is not None:
        entry["imageURL"] = cfg.news.image_url
    entry["notify"] = True
    entry["url"] = f"https://github.com/{cfg.github.repo}/releases/tag/{tag}"
    return entry


def build_source(
    cfg: AltgenConfig,
    releases: list[dict],
    log: Callable[[str], None] | None = None,
    warn: Callable[[str], None] | None = None,
) -> dict:
    """Build a complete AltStore source document from config + releases.

    ``log``, when given, receives a human-readable reason for each release
    that is skipped (used by ``--verbose``). ``warn`` receives warnings
    when a mismatched version pattern successfully falls back to an IPA
    version.
    """
    data: dict = {
        "name": cfg.source.name,
        "subtitle": cfg.source.subtitle,
        "description": cfg.source.description,
    }
    if cfg.source.icon_url is not None:
        data["iconURL"] = cfg.source.icon_url
    if cfg.source.website is not None:
        data["website"] = cfg.source.website
    if cfg.source.tint_color is not None:
        data["tintColor"] = cfg.source.tint_color
    data["apps"] = []

    app_entry: dict = {
        "name": cfg.app.name,
        "bundleIdentifier": cfg.app.bundle_identifier,
        "developerName": cfg.app.developer_name,
        "subtitle": cfg.app.subtitle,
        "localizedDescription": cfg.app.description,
    }
    if cfg.app.icon_url is not None:
        app_entry["iconURL"] = cfg.app.icon_url
    if cfg.app.screenshots:
        app_entry["screenshots"] = list(cfg.app.screenshots)
    if cfg.app.tint_color is not None:
        app_entry["tintColor"] = cfg.app.tint_color
    if cfg.app.category is not None:
        app_entry["category"] = cfg.app.category
    app_entry["versions"] = []
    data["apps"].append(app_entry)

    def log_skip(reason: str) -> None:
        if log is not None:
            log(reason)

    news: list[dict] = []
    news_release_idx: list[int] = []  # parallel to news: the source release
    versions: list[dict] = []
    version_release_idx: list[int] = []  # parallel to versions: the source release
    version_warnings: list[str | None] = []
    for rel_idx, release in enumerate(releases):
        tag = release.get("tag_name") or ""
        if release.get("draft"):
            log_skip(f"skip {tag or '<no tag>'}: draft")
            continue
        if release.get("prerelease") and not cfg.versions.include_prereleases:
            log_skip(f"skip {tag}: prerelease")
            continue

        tag_version = version_from_tag(tag, cfg.versions.strip_v_prefix)
        if not tag_version:
            log_skip(f"skip {tag or '<no tag>'}: empty version")
            continue

        assets = release.get("assets") or []
        ipa_assets = [
            a
            for a in assets
            if cfg.asset_re.search((a.get("name") or "").lower())
        ]
        if not ipa_assets:
            log_skip(f"skip {tag}: no matching assets")
            continue

        # version_pattern is applied to the tag by default. The release
        # name, description/body, and asset filename are explicit alternatives;
        # IPA mode uses the version preloaded by the CLI from Info.plist.
        release_versions: list[str] = []
        for asset in ipa_assets:
            if cfg.versions.version_source == "ipa":
                source_value = asset.get(IPA_VERSION_KEY) or ""
            elif cfg.versions.version_source == "filename":
                source_value = asset.get("name") or ""
            elif cfg.versions.version_source == "release":
                source_value = release.get("name") or ""
            elif cfg.versions.version_source == "release_body":
                source_value = release.get("body") or ""
            else:
                source_value = tag
            context = f"release tag {tag!r}"
            if cfg.versions.version_source == "filename":
                context += f", asset {(asset.get('name') or '')!r}"
            version_warning = None
            try:
                version = resolve_version(
                    cfg, tag_version, source_value, context=context
                )
            except VersionPatternError as exc:
                ipa_version = asset.get(IPA_VERSION_KEY) or ""
                if asset.get(IPA_VERSION_SKIPPED_KEY):
                    # Releases below the date cutoff cannot survive the
                    # max_versions cap, so the CLI intentionally skips their
                    # IPA downloads and their unresolved version is discarded.
                    version = tag_version
                elif ipa_version:
                    version = ipa_version
                    version_warning = (
                        f"{exc}; using IPA version {ipa_version!r} instead"
                    )
                else:
                    ipa_error = asset.get(IPA_VERSION_ERROR_KEY)
                    message = str(exc)
                    if ipa_error:
                        message += f"; IPA fallback failed: {ipa_error}"
                    raise VersionPatternError(message) from exc
            release_versions.append(version)
            versions.append(build_version_entry(cfg, release, asset, version))
            version_release_idx.append(rel_idx)
            version_warnings.append(version_warning)

        if cfg.news.enabled:
            news.append(
                build_news_entry(cfg, release, release_versions[0], tag)
            )
            news_release_idx.append(rel_idx)

    # Sort versions by (date, version) desc, keeping their source release
    # aligned. Release dates come from effective_release_date():
    # prereleases use updated_at, normal releases use published_at.
    # Versions compare numerically (0.3.12 > 0.3.9), so releases published
    # the same day still rank in the right order.
    pairs = sorted(
        zip(versions, version_release_idx, version_warnings),
        key=lambda p: (
            p[0].get("date", ""),
            version_sort_key(p[0].get("version", "")),
        ),
        reverse=True,
    )
    versions = [p[0] for p in pairs]
    version_release_idx = [p[1] for p in pairs]
    version_warnings = [p[2] for p in pairs]

    if cfg.versions.max_versions is not None:
        versions = versions[: cfg.versions.max_versions]
        version_release_idx = version_release_idx[: cfg.versions.max_versions]
        version_warnings = version_warnings[: cfg.versions.max_versions]
        # News follows the same convention as versions: one entry per
        # release, so drop news for releases whose version entries were
        # all capped away. Matching is by release, not by version string,
        # so when several releases resolve to the same version (e.g. the
        # tag date differs but the version doesn't), only the releases
        # that actually kept a version entry keep their news — news count
        # then tracks the kept releases.
        kept_releases = set(version_release_idx)
        news = [
            n
            for n, rel_idx in zip(news, news_release_idx)
            if rel_idx in kept_releases
        ]
    for message in version_warnings:
        if message is not None and warn is not None:
            warn(message)
    app_entry["versions"] = versions

    news.sort(key=lambda n: n.get("date", ""), reverse=True)
    if cfg.news.max_entries is not None:
        news = news[: cfg.news.max_entries]
    data["news"] = news

    return data


def serialize(data: dict) -> str:
    """Render the source document as the final apps.json text."""
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
