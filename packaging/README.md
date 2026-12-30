# Empaquetado display-contrast

| Canal | Ahora | Más adelante |
|-------|-------|-------------|
| **Ubuntu (usuario)** | `make install` / `packaging/ubuntu/install.sh` | — |
| **Debian / PPA** | `make deb` / `deb-src` / `sign` / `ppa-series` | `make upload` / `ppa-series-upload` → PPA |
| **GitHub** | Repo + CI | Releases |
| **AppImage / Flatpak** | No planificado | Backlog baja prioridad |

## Ubuntu (script de usuario)

```bash
make install
make install AUTOSTART=1
make uninstall
```

Instala wrapper + motor Python en `~/.local/bin` (o `PREFIX`), `.desktop` en el menú, y opcionalmente autostart.

## Debian / Launchpad

```bash
make deb          # binario local → dist/
make deb-src      # fuente para PPA → dist/
make sign         # debsign con clave 5077A813… (o SHARED_KEYS)
make ppa-series   # fuente+firma por serie (sin dput; helper local)
# make upload / make ppa-series-upload   # SOLO con pedido explícito
```

Variables útiles:

| Variable | Default |
|----------|---------|
| `DEBSIGN_KEYID` | `5077A813F9AE818752168EA173140C59FF3EBE5D` |
| `LAUNCHPAD_PPA` | `ppa:alanjmrt94/ubuntu-tools` |
| `SHARED_KEYS` | (vacío) — opcional: dir local del mantenedor con `launchpad/ubuntu-tools.env` |
| `PPA_SERIES` | `focal jammy noble resolute stonking` |

Al `configure`, el `.deb` relanza la UI de sistema si ya estaba abierta (como el usuario de la sesión, no como root).

Build-Depends del paquete: `debhelper-compat (= 12)`, `make`, `python3`, `python3-dbus`.
Compat 13 no está en el archivo de Focal; el chroot de Launchpad no trae `python3` si no se declara, y `--help` importa D-Bus.

`scripts/ppa-release-series.sh` es helper local del mantenedor: no se versiona.

Política: **no** `dput` / push remoto sin pedido explícito.
