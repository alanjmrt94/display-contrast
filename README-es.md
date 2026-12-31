# display-contrast

<small>por [alanjmrt94](https://github.com/alanjmrt94) · Launchpad: [~alanjmrt94](https://launchpad.net/~alanjmrt94) · PPA: [ubuntu-tools](https://launchpad.net/~alanjmrt94/+archive/ubuntu/ubuntu-tools) · <a href="README.md"><img src="https://flagcdn.com/w20/gb.png" width="20" alt="Read in English" /> Read in English</a></small>

Ajuste nativo de **contraste / gamma / viveza / tinte** para **GNOME en Wayland**, usando `org.gnome.Mutter.DisplayConfig` de Mutter (LUT de gamma por CRTC y CTM opcional). Incluye diálogo GTK con vista previa en vivo, presets por CLI, control de backlight y restauración al iniciar sesión.

Código fuente público del paquete Ubuntu del PPA `display-contrast`.

**Versión:** 0.7.10 — Reaplica la LUT de gamma después de cambiar la luz nocturna, para que un preset no vuelva a la curva de fábrica.

## Características

- UI con vista previa (presets + deslizadores)
- Presets de sistema y personalizados (XDG config). Al reinstalar o cambiar de versión se reinstalan los perfiles de fábrica
- Autostart: restaurar LUT al login y/o abrir la app (opcionalmente minimizada a bandeja). Por defecto las opciones de sesión van activas y Gammastep en `together`
- Backlight en la escala de GNOME: `+`/`−` saltan a decenas (piso 1%), el slider mueve de a 1% y el valor se guarda al momento
- Guardar muestra `cambios guardados`; Cancelar restaura el último color guardado y cierra la ventana
- Luz nocturna, ganancia RGB por canal y forzar CTM (experimentales)
- Lanzador de herramientas externas (GCM, gammastep, nvidia-settings)
- `doctor` / `status` para Mutter, hooks de autostart y apps de color conflictivas
- Idioma de la UI: español e inglés; default `auto` (locale del sistema). Forzar con `--lang auto|es|en` o `UI_LANG`

## Requisitos

- Ubuntu / GNOME con **Wayland** (Mutter)
- `python3`, `python3-dbus`, `python3-gi`, `gir1.2-gtk-3.0`
- Bandeja en GNOME: **`gir1.2-ayatanaappindicator3-0.1`** (recomendado). `gir1.2-ayatanaappindicatorglib-2.0` solo de respaldo.

Detalle: [`docs/ubuntu.md`](docs/ubuntu.md).

## Instalación

### Desde el PPA (recomendado)

```bash
sudo add-apt-repository ppa:alanjmrt94/ubuntu-tools
sudo apt update
sudo apt install display-contrast
```

### Desde el código (install de usuario)

```bash
make install
# o desde el árbol:
./display-contrast          # UI GTK
./display-contrast status
./display-contrast doctor
./display-contrast list
./display-contrast preset extreme
./display-contrast bright 45%
./display-contrast restore
./display-contrast gammastep status
./display-contrast --version
```

## Configuración

| Ruta | Uso |
|------|-----|
| `~/.config/display-contrast.json` | Últimos valores + opciones de sesión |
| `~/.config/display-contrast-presets.json` | Presets personalizados |
| `~/.config/autostart/display-contrast-restore.desktop` | Reaplicar al login |
| `~/.config/autostart/display-contrast.desktop` | Abrir UI al login |
| `~/.local/state/display-contrast/restore.log` | Últimos restores (doctor / UI) |

## Limitaciones

- Pensado para **GNOME Mutter** (no KDE / protocolos gamma de wlroots).
- Muchos paneles internos no exponen CTM; la viveza es principalmente por LUT.
- El “Digital Vibrance” de NVIDIA no aplica al eDP interno manejado por Intel en setups híbridos.
- Gammastep también escribe la LUT. En Configuración elegí **juntos**, **override** o **deshabilitar**.

Más detalle: [`docs/mutter-displayconfig.md`](docs/mutter-displayconfig.md).

## Desarrollo y CI

```bash
make check
make help
```

GitHub Actions: sintaxis, tests unitarios, smoke CLI (`--help` / `--version` / `list`) y sanitizado de docs por fugas de rutas locales en archivos versionados.

Identificadores de código en inglés; UI y docs de producto en español.

Commits: [Conventional Commits](https://www.conventionalcommits.org/).

## Empaquetado

| Canal | Notas |
|-------|--------|
| Install de usuario (`make install`) | Listo |
| Binario / fuente Debian (`make deb`, `make deb-src`) | Listo |
| Multi-serie (`make ppa-series`) | Helper del mantenedor (local, no va al árbol público). Firma paquetes fuente por serie Ubuntu |
| Subida a Launchpad | Solo mantenedor (`make upload` / `ppa-series-upload`) |

Clave pública: [`keys/alanjmrt94-signing-key.asc`](keys/alanjmrt94-signing-key.asc). Ver [`packaging/README.md`](packaging/README.md).

## Donaciones

Si esta herramienta te sirve, podés apoyar el trabajo acá:

[https://cafecito.app/alanjmrt94](https://cafecito.app/alanjmrt94)

## Novedades

Todas las versiones, cambios y correcciones: **[CHANGELOG-es.md](CHANGELOG-es.md)**. Inglés: [CHANGELOG.md](CHANGELOG.md).

## Licencia

[LicenseRef-alanjmrt94-NDNS](LICENSE) — Copyright (c) 2025-2026 alanjmrt94.

- **Permitido:** usar y redistribuir copias **sin modificar** (incluida la instalación desde este PPA); conservar copyright y aviso de licencia.
- **No permitido:** modificar el software, crear derivados, ni **vender** / cobrar por copias.

Texto completo: [`LICENSE`](LICENSE).
