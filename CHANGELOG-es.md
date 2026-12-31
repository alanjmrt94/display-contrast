# Changelog

Notas en inglés: [CHANGELOG.md](CHANGELOG.md).

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.7.10] - 2026-12-30

### Fixed

- Al cambiar de preset, GNOME ya no deja la pantalla en el LUT de fábrica: la luz nocturna se toca solo si cambia, antes de la LUT, y se reaplica cuando gsd-color termina de animar gamma.

### Packaging

- Empaquetado local siguiente: `debhelper-compat` 13 por defecto y 12 solo en el source de Focal (`0.7.10-2`). Todavía no subido.
- El texto de catálogo del `.desktop` queda en inglés por defecto, con `Name[es]` / `Comment[es]`.
- Notas de versión: inglés en `CHANGELOG.md`, español en `CHANGELOG-es.md`.

## [0.7.9] - 2026-12-30

### Changed

- El doctor explica si Mutter no está: hace falta GNOME con Wayland.
- Documentados los riesgos de modo/frecuencia y CTM experimental.
- Tras un upgrade, la UI relanzada no deja un `runuser` de root como padre.

### Fixed

- Los tests del paquete vuelven a correr en Python 3.8, así Focal puede construir en el PPA.

## [0.7.8] - 2026-12-29

### Changed

- El motor pasa a vivir en el paquete `display_contrast/` (`cli`, `ui`, `mutter`, `state`, `tone`, `session`, `tray`). `display-contrast.py` queda como entrada.
- Man pages en inglés y español (`display-contrast.1`).

### Added

- Tests de `tone_map` / `clamp_gamma` (gamma 0 y negativo) y `apply` con Mutter mockeado.

## [0.7.7] - 2026-12-29

### Changed

- Al actualizar o reinstalar el `.deb`, si la UI de sistema ya estaba abierta se cierra y se relanza como el usuario de la sesión (también si `apt` corrió con `sudo`).
- Al desinstalar el paquete se cierra esa UI de sistema.

## [0.7.6] - 2026-12-28

### Changed

- El classifier de PyPI documenta `LicenseRef-alanjmrt94-NDNS` (source-available).

## [0.7.5] - 2026-12-28

### Changed

- CI: `permissions: contents: read`, checkout pineado, `persist-credentials: false`.
- CI compila `i18n.py`, prueba el help en ES/EN, rechaza `--night-light` inválido y pinea `ruff==0.6.9`.

## [0.7.4] - 2026-12-28

### Changed

- Series de upload PPA: se suma `stonking`.

## [0.7.3] - 2026-12-28

### Fixed

- `--night-light` no numérico termina con código 2 y un mensaje claro, sin traceback.

## [0.7.2] - 2026-12-28

### Fixed

- Al apagar Gammastep se usa `pkill -x`; ya no hay un `pkill -f` amplio.

## [0.7.1] - 2026-12-28

### Fixed

- El autostart usa el binario de esta instalación, no el primer `display-contrast` del `PATH`.
- `Exec=` queda citado si la ruta tiene espacios u otros caracteres reservados.

## [0.7.0] - 2026-12-28

### Added

- UI y CLI en español e inglés. Default `auto` (locale). Forzar con `--lang auto|es|en` o `UI_LANG`.
- Catálogo `i18n.py` instalado junto al motor.

## [0.6.4] - 2026-12-28

### Fixed

- Empaquetado PPA: `debhelper-compat` 12 para que Focal pueda instalar las Build-Depends.
- El build en Launchpad declara `python3` y `python3-dbus`, necesarios para `dh_auto_test`.

### Changed

- El helper multi-serie `scripts/ppa-release-series.sh` queda local; no se versiona en el árbol público.

## [0.6.3] - 2026-12-28

### Added

- Preset de fábrica `lift`: más brillo y aclarado de oscuros.
- Slider de backlight de 1% junto a `+`/`−`.
- Al Guardar se muestra `cambios guardados` a la izquierda.

### Fixed

- Lista y textos de presets de fábrica; valores de Mas contraste, Colores vivos, Luz de día, Extremo y Cine.
- El tinte se aplica como ganancia de color, para que día frío y noche cálida no se inviertan en tema oscuro.
- Backlight en la escala de GNOME (`SetBacklight`), sincronizado con las teclas. `+`/`−` redondean a decenas, salvo 1%.
- El brillo se autoguarda. Cancelar restaura el último color guardado y cierra la ventana.
- La primera apertura respeta iniciar minimizado; un segundo arranque reabre la ventana.
- Al reinstalar o cambiar de versión se reinstalan los presets de fábrica.

### Changed

- Defaults de configuración: opciones de sesión tildadas y Gammastep en `together`.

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
