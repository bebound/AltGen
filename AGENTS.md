# AGENTS.md

Guidance for AI coding agents working in this repository. User-facing
documentation lives in README.md.

## What this is

altgen is a Python CLI that generates
[AltStore](https://faq.altstore.io/developers/make-a-source) `apps.json`
source documents from GitHub Releases IPA assets, and can merge several
existing `apps.json` files into one source (`altgen merge`).

## Commands

```sh
uv run pytest      # run the test suite (fully offline)
uv build           # build sdist + wheel
```

Requires Python >= 3.11. The virtualenv is `.venv/`.

- Use `jq` to read/parse JSON files (fixtures, example outputs, etc.).

## Layout

- `src/altgen/__init__.py` — `__version__` is the single source of truth.
  `pyproject.toml` reads it via `[tool.setuptools.dynamic] version =
  {attr = "altgen.__version__"}`. Bump versions only here.
- `src/altgen/config.py` — TOML config dataclasses and validation:
  `load_config` (build mode), `load_merge_config` (merge mode, only
  `[source]` + `[output]` tables), `apply_cli_overrides` (CLI flag > TOML).
- `src/altgen/source.py` — pure functions building the source document
  from a config + release dicts. No network, no IO.
- `src/altgen/github.py` — GitHub Releases API client (`fetch_releases`)
  and IPA asset downloader (`fetch_ipa_version`); the only network
  caller, patched in tests.
- `src/altgen/ipa.py` — reads `CFBundleShortVersionString` /
  `CFBundleVersion` from an IPA's main app `Info.plist` in memory (no
  extraction); used by `version_source = "ipa"`.
- `src/altgen/merge.py` — merges parsed apps.json documents
  (`merge_sources`); rejects duplicate bundle identifiers and news
  identifiers.
- `src/altgen/cli.py` — argparse entry point. Default mode builds from
  GitHub; the `merge` subcommand combines apps.json files. Exit codes:
  `0` success, `1` runtime (GitHub API / IO / write / no matching IPA
  releases / unavailable version after IPA fallback), `2` usage/config.
- `tests/` — pytest, fully offline. `tests/fixtures/` holds captured
  GitHub API responses.
- `examples/piliplus.toml` — reference config. `tests/test_equivalence.py`
  asserts its output byte-for-byte against
  `tests/fixtures/piliplus_expected.json`.

## Design rules — do not break

1. **Deterministic, spec-ordered JSON.** Key order follows the AltStore
   spec and is stable, so output is byte-for-byte reproducible. Add keys
   in spec order:
   - source root: `name, subtitle, description, iconURL, website,
     tintColor, apps, news`
   - app: `name, bundleIdentifier, developerName, subtitle,
     localizedDescription, iconURL, screenshots, tintColor, category,
     versions`
   - version entry: `version, buildVersion, date, localizedDescription,
     downloadURL, size, minOSVersion`
   - news entry: `appID, title, identifier, caption, date, tintColor,
     imageURL, notify, url`
2. **snake_case TOML → camelCase JSON.** TOML keys are snake_case
   (`bundle_identifier`, `min_os_version`); JSON keys are camelCase
   (`bundleIdentifier`, `minOSVersion`). Unknown config keys and tables
   are rejected with errors, never silently ignored.
3. **Optional values are omitted.** A `None` config field produces no
   JSON key (e.g. `iconURL`, `tintColor`, `category`, `imageURL` are absent when
   unset).
4. **Pure pipeline.** `build_source(config, releases)` and
   `merge_sources(inputs, source)` are pure functions; tests exercise
   them directly with fixture data.
5. **Version semantics.**
   - The app `version` defaults to the release tag (minus an optional `v`
     via `strip_v_prefix`). When `version_pattern` is set, `version_source`
     selects the release tag (default), release name (`"release"`), release
     description/body (`"release_body"`), or asset filename (`"filename"`).
     A pattern mismatch falls back to the IPA's Info.plist version with a
     warning; if the IPA version is unavailable, a runtime error names the
     source and release. A release with several IPAs yields one version each
     under `version_source = "filename"`.
   - `version_source = "ipa"` handles rolling tags (`nightly`, …): the
     CLI downloads each candidate matching asset, reads
     `CFBundleShortVersionString` (then `CFBundleVersion`) from the main
     app's `Info.plist`, and stores it on the asset under
     `IPA_VERSION_KEY`; `build_source` stays pure and uses that value.
     `version_pattern` is ignored in this mode. Downloads are limited to
     releases that can survive `max_versions` (including same-effective-date
     releases, whose order depends on the version); a missing IPA version for
     an emitted release is a runtime error.
   - `max_versions` defaults to `1` (newest version only); `0` means all
     versions; the internal "unlimited" sentinel is `None` (see
     `_get_cap`).
   - Versions sort by effective release date first, then **numerically** by
     version (dot-separated segments compared as integers, so `0.3.12`
     ranks above `0.3.9`); non-numeric segments fall back to string
     ordering. Effective release date is `updated_at` for prereleases and
     `published_at` for normal releases (falling back to the other
     timestamps when the preferred field is missing). This keeps rolling
     prereleases (e.g. `nightly`) ordered by when they were refreshed,
     and same-day release bumps ordered correctly.
   - News follows `max_versions`: one news entry per release, kept only
     when that release still has a version entry after the cap (a multi-IPA
     release's news survives if any of its asset versions is kept). Matching
     is by release, not by version string, so when several releases resolve
     to the same version (e.g. tag dates differ but the version doesn't),
     the capped-away releases lose their news too and news count tracks the
     kept releases. `news.max_entries` caps further.
   - News `identifier` = `<app-name>-release-<tag>` (the app `name` plus
     the raw release tag, not the v-stripped version); news `date` is the
     full effective release timestamp (`YYYY-MM-DDTHH:MM:SSZ`), as are
     version-entry dates, so sorting newest-first by `date` orders
     same-day releases correctly.
   - News `appID` always comes from `[app] bundle_identifier`; it is not
     separately configurable.
   - `title_template` / `caption_template` support `{name}`, `{version}`,
     `{tag}`, `{date}` (humanized, e.g. `07 Aug 2026`); templates are
     validated at config load, so bad placeholders are config errors.
6. **CLI flag > TOML.** `apply_cli_overrides` replaces only fields whose
   flag was explicitly provided (flags default to `None`). `-o` resolves
   against the cwd; `[output] path` resolves against the config file's
   directory. The build and merge modes share flag dests via
   `_add_common_flags` in `cli.py`.
7. **Merge input validation.** Every input app must have a non-empty
   `bundleIdentifier`, every news entry a non-empty `identifier`. Inputs
   are merged verbatim — duplicate bundle identifiers and duplicate news
   identifiers are allowed, and both entries are kept (no config option,
   no error).

## When changing behavior

- If a change affects the example output (key order, news format, caps,
  config semantics), regenerate the equivalence fixture by running the
  real pipeline over `tests/fixtures/piliplus_releases.json` with
  `examples/piliplus.toml`, and update the `test_equivalence.py`
  docstring if the expected semantics changed.
- After any code change, keep the examples in sync: update the example
  configs (`examples/piliplus.toml`, `examples/merge.toml`) when config
  surface or defaults change, and regenerate their JSON outputs:
  - `examples/apps.json` — regenerate offline with the fixture-based
    pipeline (same approach as the equivalence fixture), or live with
    `uv run altgen -c examples/piliplus.toml`.
  - `examples/all-apps.json` — regenerate with
    `uv run altgen merge -c examples/merge.toml examples/apps.json`.
- Update README.md and example config comments when config surface or
  defaults change.
- Keep tests offline — never call the GitHub API in tests.
- Match existing style: module docstrings, typed signatures,
  `from __future__ import annotations`.
