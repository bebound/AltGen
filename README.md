<p align="center">
  <img src="https://raw.githubusercontent.com/bebound/AltGen/refs/heads/master/assets/icon.png" alt="AltGen icon" width="128">
</p>

# AltGen

<p align="center">
  <a href="https://pypi.org/project/altgen/"><img alt="Python versions" src="https://img.shields.io/pypi/pyversions/altgen.svg?color=00AEEF"></a>
  <a href="https://pypi.org/project/altgen/"><img alt="PyPI version" src="https://img.shields.io/pypi/v/altgen.svg?color=00AEEF"></a>
  <a href="https://github.com/bebound/altgen/blob/master/LICENSE"><img alt="MIT license" src="https://img.shields.io/pypi/l/altgen.svg?color=00AEEF"></a>
</p>

Generate [AltStore](https://faq.altstore.io/developers/make-a-source)
`apps.json` source files from GitHub Releases IPA assets.

Static app metadata (name, bundle identifier, icon and screenshot URLs,
descriptions…) comes from a TOML config; everything dynamic (version,
build version, release date, download URL, file size, release notes) is
read live from the GitHub Releases API.

```
GitHub Releases API ──┐
                      ├──► altgen ──► apps.json
app config TOML ──────┘
```

## Install

```sh
pip install altgen
altgen --version
```

Requires Python ≥ 3.11.

## Usage

One TOML config = one app = one `apps.json`:

```sh
altgen -c piliplus.toml          # writes apps.json next to the config
altgen -c piliplus.toml -o out/piliplus.json   # override output path
```

Or skip the config file entirely for a quick single-app source
(any CLI flag overrides its TOML counterpart):

```sh
altgen --repo owner/App --app-name App --bundle-id com.owner.app -o apps.json
```

Hosting many sources is just many configs — loop over them or use a CI
matrix, one `altgen -c <config>` per app.

### Merge sources

Combine several apps.json files into one source (e.g. host many apps
under a single source while keeping one config per app):

```sh
altgen merge a.json b.json -o merged.json
altgen merge -c merge.toml a.json b.json    # root values + output from TOML
altgen merge --name MySource --tint-color "#00AEEF" a.json b.json
```

- `apps` are taken from the inputs and sorted by name (case-insensitive);
  `news` entries
  from all inputs (root `news` plus each app's `news`) are combined and
  sorted newest-first.
- Root values (`name`, `subtitle`, `description`, `icon_url`, `website`,
  `tint_color`) come from the CLI flags or the config's `[source]` table
  — same rules as build mode, and `--name` (or `[source] name`) is
  required.
- Merge configs only support `[source]` and `[output]` tables; build-mode
  tables (`[github]`, `[app]`, …) are rejected.
- Inputs are merged verbatim: duplicate `bundleIdentifier` values and
  duplicate news `identifier` values across inputs are allowed, and both
  entries are kept.

See [examples/merge.toml](examples/merge.toml) for a full merge config.

### GitHub token

Unauthenticated requests are limited to 60/hour; a token raises that to
5,000/hour. Precedence: `--token` > `GITHUB_TOKEN` env var > `[github] token`.

## TOML schema

Only `[github] repo`, `[app] name`, and `[app] bundle_identifier` are
required. Keys are snake_case in TOML and become the AltStore camelCase
JSON keys (`bundle_identifier` → `bundleIdentifier`, `icon_url` →
`iconURL`, `min_os_version` → `minOSVersion`, …). Unknown keys are
rejected with an error.

See [examples/piliplus.toml](examples/piliplus.toml) for a full example.

```toml
[github]
repo = "owner/App"               # REQUIRED: GitHub repo with releases
token = ""                       # optional (see above)

[source]                         # the source this apps.json describes
name = "App"                     # defaults to the repo name
subtitle = ""
description = ""
icon_url = ""                    # omitted from JSON when unset
website = ""
tint_color = "#00AEEF"           # must be #RRGGBB

[app]                            # the app inside the source
name = "App"                     # REQUIRED
bundle_identifier = "com.x.y"    # REQUIRED
developer_name = ""              # defaults to the repo owner (CLI mode)
subtitle = ""
description = ""                 # fallback when a release body is empty
icon_url = ""                    # falls back to [source].icon_url
screenshots = ["https://…"]
tint_color = ""                  # falls back to [source].tint_color
category = ""                    # optional; one of developer, entertainment, games, lifestyle, other, photo-video, social, utilities
min_os_version = "14.0"          # omitted from versions when unset

[versions]
strip_v_prefix = true            # remove one leading "v" from tag-derived versions
include_prereleases = false      # drafts are always skipped
asset_pattern = "\\.ipa$"        # regex, case-insensitive search on asset name
# build_version_pattern = "\\+(\\d+)\\.ipa$"  # optional; group 1 or full match becomes buildVersion
                                 # unset or no match → buildVersion omitted
# build_version_source = "filename"  # pattern input: filename (default), tag, or release
# version_pattern = "…"         # regex for the version: group 1 if present, else full match
                                 # searched against version_source (default: raw tag);
                                 # no match → use IPA version; if unavailable → error
# version_source = "tag"         # pattern input: "tag" (default),
                                 # "release" (release name), "release_body" (description),
                                 # "filename" (IPA asset name), or "ipa" (Info.plist;
                                 # ignores version_pattern)
# Example: release description contains "Version: v1.2.3":
# version_pattern = '(?im)^Version:\s*v?(\d+\.\d+\.\d+)'
# version_source = "release_body"
# strip_v_prefix affects only tag-derived versions/fallbacks. It does not
# change the text searched by version_pattern or a version extracted by it.
max_versions = 1                 # default: newest version only; 0 = all versions

[news]
enabled = true
title_template = "{name} {version} - {date}"  # default; placeholders: {name} {version} {tag} {date} (e.g. 07 Aug 2026)
caption_template = ""                     # optional; default: "{name} {version} is available."
image_url = ""                            # optional; omitted from JSON when unset
                                          # news appID = [app] bundle_identifier
max_entries = 0                           # 0 = unlimited; caps after sorting; news already limited to releases kept by max_versions

[output]
path = "apps.json"               # resolved against THIS file's directory
```

### Behavior notes

- Versions are sorted newest-first by `(effective date, version)`; one
  version entry per matching release asset. A release with several IPAs
  produces several entries — sharing one version by default, or one
  version each when `version_source = "filename"`.
- Effective release date is `updated_at` for prereleases and `published_at`
  for normal releases (falling back to the other timestamps when the
  preferred field is missing). This keeps rolling prereleases such as
  `nightly` ordered by when they were refreshed.
- `buildVersion` is omitted unless `build_version_pattern` is configured and
  matches. `build_version_source` selects the text searched by that regex:
  `filename` (the default), `tag`, or `release` (the release name).
- Version selection uses three related settings:
  - Without `version_pattern`, the app version comes from the release tag;
    `strip_v_prefix = true` removes one leading `v` (for example,
    `v1.2.3` becomes `1.2.3`).
  - With `version_pattern`, `version_source` chooses the text searched by the
    regex: the raw tag by default, the GitHub Release name for `"release"`,
    the release description/body for `"release_body"`, or the IPA filename
    for `"filename"`. Use `"release_body"` when the version is written in the
    release notes. The regex searches the raw description text (including
    Markdown); a match uses capture group 1 when present, otherwise the full
    match. If the regex does not match, altgen tries the IPA's `Info.plist`
    version and emits a warning when that fallback is used. If the IPA version
    is also unavailable, altgen reports an error naming the source and release.
  - `version_source = "ipa"` is a separate mode: altgen reads the IPA's
    `Info.plist` and ignores `version_pattern`; if it cannot read a version,
    altgen reports an error instead of using the tag.
- For rolling tags such as `nightly`, set `version_source = "ipa"`: altgen
  downloads each candidate IPA and reads `CFBundleShortVersionString`
  (falling back to `CFBundleVersion`) from the main app's `Info.plist`,
  so the emitted version matches the build inside the IPA. The tag is
  still used for news identifiers. Downloads are limited to releases that
  can survive the `max_versions` cap; if a download or parse fails for a
  version that would be emitted, altgen reports an error. `version_pattern`
  is ignored in this mode.
- By default only the newest version is emitted (`max_versions = 1`); set
  `max_versions = 0` (or `--max-versions 0`) to include all versions.
- News follows the same convention: one news entry per release, kept only
  when that release still has a version entry after the `max_versions` cap.
  Matching is by release, not by version string, so several releases that
  resolve to the same version (e.g. a date-bearing tag like
  `release-v1.2.3-2026-08-21` vs `...-2026-08-14`) each get their own news
  entry only while their version entry survives the cap. `[news]
  max_entries` can further cap the list.
- News entries follow the AltStore spec: `appID` first (the app's
  `bundle_identifier`), a full ISO `date` timestamp
  (`YYYY-MM-DDTHH:MM:SSZ`, like version entries, using the effective
  release date), `identifier` derived from the app name and release tag
  (`<app-name>-release-<tag>`), and an optional `imageURL`;
  `title_template` / `caption_template` support `{name}`, `{version}`,
  `{tag}`, `{date}` placeholders.
- A release with no matching asset contributes nothing — not even a news
  entry. One news entry is emitted per release that has assets.
- No output (no releases, only drafts/pre-releases, or no asset matching
  `asset_pattern`) is an error: altgen reports it on stderr, writes no
  `apps.json`, and exits 1 (`-v` shows why each release was skipped).

## CLI

```
altgen [-c PATH] [--repo OWNER/REPO] [--token TOKEN]
       [--name] [--subtitle] [--description] [--icon-url] [--website] [--tint-color]
       [--app-name] [--bundle-id] [--developer-name] [--app-subtitle]
       [--app-description] [--app-icon-url] [--app-tint-color] [--app-category CATEGORY]
       [--min-os-version]
       [--screenshots URL …] [--include-prereleases] [--max-versions N]
       [-o PATH] [-q] [-v] [--version]

altgen merge APPS_JSON… [-c PATH] [--name] [--subtitle] [--description]
       [--icon-url] [--website] [--tint-color] [-o PATH] [-q]
```

- Without `-c`, `--repo`, `--app-name`, and `--bundle-id` are required
  (build mode).
- `--max-versions N` caps the output after sorting (newest first); it
  defaults to `1` (latest version only) and `0` means all versions.
- CLI flags override TOML values; `-o` resolves against the current
  directory while `[output] path` resolves against the config file's
  directory (so a config next to its sources works from any CWD).
- `altgen merge` combines apps.json files; see [Merge sources](#merge-sources).
- `-v` logs skipped releases (draft / prerelease / no matching assets) to
  stderr; `-q` silences the success message.
- Exit codes: `0` success, `1` GitHub/IO/write error, no matching IPA
  releases, or no usable version after IPA fallback; `2` usage or configuration error.

## Development

```sh
pip install -e ".[dev]"
pytest            # fully offline — fixtures captured from the GitHub API
```
