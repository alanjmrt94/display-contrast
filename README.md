# display-contrast

<small>by [alanjmrt94](https://github.com/alanjmrt94) · Launchpad: [~alanjmrt94](https://launchpad.net/~alanjmrt94) · PPA: [ubuntu-tools](https://launchpad.net/~alanjmrt94/+archive/ubuntu/ubuntu-tools) · <a href="README-es.md"><img src="https://flagcdn.com/w20/ar.png" width="20" alt="Read in Spanish" /> Leer en Español</a></small>

Native **contrast / gamma / vivacity / tint** adjustment for **GNOME on Wayland**, using Mutter’s `org.gnome.Mutter.DisplayConfig` (CRTC gamma LUTs and optional CTM). Includes a GTK dialog with live preview, CLI presets, backlight control, and session restore.

Public source for the Ubuntu PPA package `display-contrast`.

**Version:** 0.7.10 — Reapply the gamma LUT after night light changes so a preset no longer falls back to the factory curve.

## Features

- Live preview UI (presets + sliders)
- Built-in and custom presets (saved under XDG config). On reinstall or version change, built-in presets are refreshed from the package
- Autostart: restore LUT on login and/or open the app (optionally minimized to tray). Defaults enable session options and Gammastep `together`
- Backlight on the GNOME scale: `+`/`−` snap to tens (floor 1%), slider moves by 1%, and the value is saved immediately
- Save shows a confirmation; Cancel restores the last saved color state and closes the window
- Optional night light, per-channel RGB gain, and CTM force (experimental)
- External tools launcher (GNOME Color Manager, gammastep, nvidia-settings)
- `doctor` / `status` for Mutter, autostart hooks, and conflicting color apps
- UI language: Spanish and English; default `auto` (system locale). Override with `--lang auto|es|en` or `UI_LANG`

## Requirements

- Ubuntu / GNOME with **Wayland** (Mutter)
- `python3`, `python3-dbus`, `python3-gi`, `gir1.2-gtk-3.0`
- Tray on GNOME: **`gir1.2-ayatanaappindicator3-0.1`** (recommended). `gir1.2-ayatanaappindicatorglib-2.0` is fallback only.

See [`docs/ubuntu.md`](docs/ubuntu.md).

## Install

### From the PPA (recommended)

```bash
sudo add-apt-repository ppa:alanjmrt94/ubuntu-tools
sudo apt update
sudo apt install display-contrast
```

### From source (user install)

```bash
make install
# or run from the tree:
./display-contrast          # GTK UI
./display-contrast status
./display-contrast doctor
./display-contrast list
./display-contrast preset extreme
./display-contrast bright 45%
./display-contrast restore
./display-contrast gammastep status
./display-contrast --version
```

## Configuration

| Path | Purpose |
|------|---------|
| `~/.config/display-contrast.json` | Last applied values + session options |
| `~/.config/display-contrast-presets.json` | Custom presets |
| `~/.config/autostart/display-contrast-restore.desktop` | Re-apply on login |
| `~/.config/autostart/display-contrast.desktop` | Start UI on login |
| `~/.local/state/display-contrast/restore.log` | Recent restores (doctor / UI) |

## Limitations

- Targets **GNOME Mutter** (not KDE / wlroots gamma protocols).
- Internal panels often lack CTM; vivacity is mainly LUT-based.
- NVIDIA “Digital Vibrance” does not apply to an Intel-driven internal eDP on hybrid setups.
- Gammastep also writes the LUT. In Settings choose **together**, **override**, or **disable**.

More detail: [`docs/mutter-displayconfig.md`](docs/mutter-displayconfig.md).

## Development & CI

```bash
make check
make help
```

GitHub Actions runs syntax check, unit tests, CLI smoke (`--help` / `--version` / `list`), and a docs sanitizer for local path leaks in tracked files.

Code identifiers are in English; UI strings and product docs are in Spanish (this README is English; see `README-es.md`).

Commits: [Conventional Commits](https://www.conventionalcommits.org/).

## Packaging

| Channel | Notes |
|---------|--------|
| User install (`make install`) | Ready |
| Debian binary / source (`make deb`, `make deb-src`) | Ready |
| Multi-series (`make ppa-series`) | Maintainer helper (local, not in the public tree). Signs source packages per Ubuntu series |
| Launchpad upload | Maintainer only (`make upload` / `ppa-series-upload`) |

Public signing key: [`keys/alanjmrt94-signing-key.asc`](keys/alanjmrt94-signing-key.asc). See [`packaging/README.md`](packaging/README.md).

## Donations

If this tool helps you, you can support the work here:

[https://cafecito.app/alanjmrt94](https://cafecito.app/alanjmrt94)

## Changelog

All versions, changes and fixes: **[CHANGELOG.md](CHANGELOG.md)**. Spanish notes: [CHANGELOG-es.md](CHANGELOG-es.md).

## License

[LicenseRef-alanjmrt94-NDNS](LICENSE) — Copyright (c) 2025-2026 alanjmrt94.

- **Allowed:** use and redistribute **unmodified** copies (including install from this PPA); keep copyright and license notice.
- **Not allowed:** modify the software, create derivatives, or **sell** / charge for copies.

Full terms: [`LICENSE`](LICENSE).
