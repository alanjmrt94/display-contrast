# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.6.2] - 2026-12-28

### Fixed

- Modo Gammastep `together`: Guardar ya no recompone la LUT sobre la salida anterior. Si Gammastep no está corriendo, se aplica la curva propia sin acumular tinte.

## [0.6.1] - 2026-12-28

### Added

- Modo Gammastep: `together` (componer contraste sobre su temperatura), `override` (display-contrast manda) y `disable` (apagar autostart y proceso).
- CLI `display-contrast gammastep together|override|disable|status` y combo en Configuración.

### Fixed

- Bandeja: se elige el backend AppIndicator según escritorio, serie Ubuntu y paquetes instalados.
- En GNOME se prioriza AyatanaAppIndicator3 (dbusmenu). El backend Glib ya no se carga primero: no exporta `com.canonical.dbusmenu` y el icono no abre menú.
- `doctor` ignora autostart deshabilitado (`Hidden` / `X-GNOME-Autostart-enabled=false`) y ya no marca EasyEffects como competidor de LUT.

### Changed

- En GNOME la bandeja recomienda `gir1.2-ayatanaappindicator3-0.1`. El paquete Glib queda de respaldo.

## [0.5.1] - 2026-11-24

### Fixed

- Restore al login: ya no reporta éxito si ningún CRTC recibió la LUT.
- Espera Mutter hasta que haya gamma legible; reintentos y reapply diferido (8 s / 20 s).
- `Exec=` de autostart usa `resolve_wrapper()` (compatible con instalación FHS `/usr`).

### Added

- `display-contrast doctor` y estado de autostart / último restore en la pestaña Configuración.
- `scripts/ppa-release-series.sh` y targets `ppa-series` / `ppa-series-upload` (sin dput automático).

### Changed

- Licencia: de MIT a **LicenseRef-alanjmrt94-NDNS** (uso y redistribución sin modificar; sin venta ni derivados).
- Repo público: `.cursor/` fuera de git; CI con check de docs sanitizadas.

## [0.5.0] - 2026-10-11

### Added

- Empaquetado local: `Makefile`, `packaging/ubuntu/install.sh`, `.desktop`.
- Scaffold Debian para PPA `ppa:alanjmrt94/ubuntu-tools` (`debian/`, `make deb-src` / `sign`).
- Documentación bilingüe (`README.md`, `README-es.md`), `docs/`, `.cursor/` (reglas, docs, planes).
- `VERSION` / `--version`, licencia (luego cambiada en 0.5.1), clave pública GPG en `keys/`.
- CI scaffold (GitHub Actions) sin remoto activo.

### Notes

- Motor funcional (UI GTK, presets, autostart, backlight, experimentales) ya presente antes de esta versión de empaquetado.
