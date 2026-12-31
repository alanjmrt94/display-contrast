# Changelog

Spanish notes: [CHANGELOG-es.md](CHANGELOG-es.md).

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.7.10] - 2026-12-30

### Fixed

- When changing preset, GNOME no longer leaves the screen on the factory LUT: night light is touched only if it changes, before the LUT, and is reapplied when gsd-color finishes animating gamma.

### Packaging

- Next local packaging: `debhelper-compat` 13 by default and 12 only on the Focal source (`0.7.10-2`). Not uploaded yet.
- Desktop catalog text defaults to English, with `Name[es]` / `Comment[es]`.
- Release notes: English in `CHANGELOG.md`, Spanish in `CHANGELOG-es.md`.

## [0.7.9] - 2026-12-30

### Changed

- The doctor explains if Mutter is missing: GNOME with Wayland is required.
- Documented mode/refresh-rate risks and experimental CTM.
- After an upgrade, the relaunched UI does not leave a root `runuser` as parent.

### Fixed

- Package tests run again on Python 3.8, so Focal can build on the PPA.

## [0.7.8] - 2026-12-29

### Changed

- The engine now lives in the `display_contrast/` package (`cli`, `ui`, `mutter`, `state`, `tone`, `session`, `tray`). `display-contrast.py` remains the entry point.
- Man pages in English and Spanish (`display-contrast.1`).

### Added

- Tests for `tone_map` / `clamp_gamma` (gamma 0 and negative) and `apply` with mocked Mutter.

## [0.7.7] - 2026-12-29

### Changed

- When updating or reinstalling the `.deb`, if the system UI was already open it is closed and relaunched as the session user (also if `apt` ran with `sudo`).
- Uninstalling the package closes that system UI.

## [0.7.6] - 2026-12-28

### Changed

- The PyPI classifier documents `LicenseRef-alanjmrt94-NDNS` (source-available).

## [0.7.5] - 2026-12-28

### Changed

- CI: `permissions: contents: read`, pinned checkout, `persist-credentials: false`.
- CI compiles `i18n.py`, tests help in ES/EN, rejects invalid `--night-light` and pins `ruff==0.6.9`.

## [0.7.4] - 2026-12-28

### Changed

- PPA upload series: add `stonking`.

## [0.7.3] - 2026-12-28

### Fixed

- Non-numeric `--night-light` exits with code 2 and a clear message, without a traceback.

## [0.7.2] - 2026-12-28

### Fixed

- Turning Gammastep off uses `pkill -x`; there is no longer a broad `pkill -f`.

## [0.7.1] - 2026-12-28

### Fixed

- Autostart uses this install’s binary, not the first `display-contrast` on `PATH`.
- `Exec=` is quoted if the path has spaces or other reserved characters.

## [0.7.0] - 2026-12-28

### Added

- UI and CLI in Spanish and English. Default `auto` (locale). Force with `--lang auto|es|en` or `UI_LANG`.
- `i18n.py` catalog installed next to the engine.

## [0.6.4] - 2026-12-28

### Fixed

- PPA packaging: `debhelper-compat` 12 so Focal can install the Build-Depends.
- The Launchpad build declares `python3` and `python3-dbus`, needed for `dh_auto_test`.

### Changed

- The multi-series helper `scripts/ppa-release-series.sh` stays local; it is not versioned in the public tree.

## [0.6.3] - 2026-12-28

### Added

- Factory preset `lift`: more brightness and lifted shadows.
- Backlight slider in 1% steps next to `+`/`−`.
- On Save, `changes saved` is shown on the left.

### Fixed

- Factory preset list and texts; values for More contrast, Vivid colors, Daylight, Extreme and Cinema.
- Tint is applied as color gain, so cool day and warm night are not inverted on a dark theme.
- Backlight on the GNOME scale (`SetBacklight`), synced with the keys. `+`/`−` round to tens, except 1%.
- Brightness autosaves. Cancel restores the last saved color and closes the window.
- First open honors start minimized; a second start reopens the window.
- Reinstalling or changing version reinstalls factory presets.

### Changed

- Config defaults: session options checked and Gammastep in `together`.

## [0.6.2] - 2026-12-28

### Fixed

- Gammastep `together` mode: Save no longer recomposes the LUT on top of the previous output. If Gammastep is not running, the own curve is applied without stacking tint.

## [0.6.1] - 2026-12-28

### Added

- Gammastep mode: `together` (compose contrast over its temperature), `override` (display-contrast wins) and `disable` (turn off autostart and process).
- CLI `display-contrast gammastep together|override|disable|status` and a combo in Settings.

### Fixed

- Tray: the AppIndicator backend is chosen by desktop, Ubuntu series and installed packages.
- On GNOME, AyatanaAppIndicator3 (dbusmenu) is preferred. The Glib backend is no longer loaded first: it does not export `com.canonical.dbusmenu` and the icon does not open a menu.
- `doctor` ignores disabled autostart (`Hidden` / `X-GNOME-Autostart-enabled=false`) and no longer marks EasyEffects as a LUT competitor.

### Changed

- On GNOME the tray recommends `gir1.2-ayatanaappindicator3-0.1`. The Glib package remains a fallback.

## [0.5.1] - 2026-11-24

### Fixed

- Restore at login: no longer reports success if no CRTC received the LUT.
- Wait for Mutter until gamma is readable; retries and delayed reapply (8 s / 20 s).
- Autostart `Exec=` uses `resolve_wrapper()` (compatible with FHS `/usr` install).

### Added

- `display-contrast doctor` and autostart / last restore status on the Settings tab.
- `scripts/ppa-release-series.sh` and `ppa-series` / `ppa-series-upload` targets (no automatic dput).

### Changed

- License: from MIT to **LicenseRef-alanjmrt94-NDNS** (use and redistribution without modification; no sale or derivatives).
- Public repo: `.cursor/` out of git; CI with sanitized-docs check.

## [0.5.0] - 2026-10-11

### Added

- Local packaging: `Makefile`, `packaging/ubuntu/install.sh`, `.desktop`.
- Debian scaffold for PPA `ppa:alanjmrt94/ubuntu-tools` (`debian/`, `make deb-src` / `sign`).
- Bilingual documentation (`README.md`, `README-es.md`), `docs/`, `.cursor/` (rules, docs, plans).
- `VERSION` / `--version`, license (later changed in 0.5.1), public GPG key in `keys/`.
- CI scaffold (GitHub Actions) with no active remote.

### Notes

- Working engine (GTK UI, presets, autostart, backlight, experimentals) already present before this packaging version.
