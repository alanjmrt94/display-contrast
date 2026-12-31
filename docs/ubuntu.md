# Ubuntu — dependencias e instalación

## Paquetes runtime

```bash
sudo apt update
sudo apt install -y \
  python3 \
  python3-dbus \
  python3-gi \
  gir1.2-gtk-3.0 \
  gir1.2-ayatanaappindicator3-0.1
```

En **GNOME / Ubuntu** usá `gir1.2-ayatanaappindicator3-0.1`. Ese backend exporta menú `com.canonical.dbusmenu`, que es el que consume la extensión Ubuntu AppIndicators.

`gir1.2-ayatanaappindicatorglib-2.0` queda solo de respaldo (o para escritorios Lomiri/Ayatana). En GNOME el icono puede verse, pero el clic y el menú no responden.

Opcionales (herramientas externas desde la UI / CLI `tools`):

```bash
sudo apt install -y gnome-color-manager gammastep nvidia-settings
```

## Instalación de usuario (ahora)

Desde el clone:

```bash
make install              # ~/.local/bin + menú aplicaciones
make install AUTOSTART=1  # + plantilla de autostart de la app
make uninstall
```

Asegurate de tener `~/.local/bin` en el `PATH` (Ubuntu lo incluye por defecto en sesiones gráficas).

## PPA Launchpad

PPA: [ppa:alanjmrt94/ubuntu-tools](https://launchpad.net/~alanjmrt94/+archive/ubuntu/ubuntu-tools).

```bash
sudo add-apt-repository ppa:alanjmrt94/ubuntu-tools
sudo apt update
sudo apt install display-contrast
```

Build local de fuente/firma (sin `dput` salvo pedido explícito): ver [`packaging/README.md`](../packaging/README.md).
El paquete 0.7.10 declara `python3` y `python3-dbus` en Build-Depends. El source de Focal usa `debhelper-compat` 12; Jammy y posteriores usan 13. Las series de upload incluyen `stonking`. Instala man pages en inglés y español.

## Sesión GNOME

- Preferí **Wayland** (Mutter). En X11 el comportamiento puede diferir.
- El restore al login escribe `.desktop` en `~/.config/autostart/` (opción “Aplicar configuración al inicio” en la UI).
- `display-contrast restore` espera CRTCs listos, reintenta y reaplica a los ~8 s / ~20 s (por si `gsd-color` u otras apps pisan el LUT).
- `display-contrast doctor` valida Mutter, hooks y detecta competidores (p. ej. gammastep) en autostart.
- En GNOME la bandeja necesita Ayatana AppIndicator GTK3 (`gir1.2-ayatanaappindicator3-0.1`).
- La primera apertura respeta «Iniciar minimizado». Si la app ya está en la bandeja, volver a abrirla muestra la ventana.
- Al reinstalar o subir de versión se reinstalan los presets de fábrica. Los personalizados y las opciones de sesión se conservan.
- Si actualizás o reinstalás el `.deb` (`sudo apt install` / `upgrade`) y la app ya estaba abierta, el paquete la cierra y la vuelve a abrir en tu sesión, con el mismo modo (ventana o bandeja). `apt` corre como root; la UI sigue siendo de tu usuario. Si no estaba abierta, no se lanza sola.

## Gammastep

`gammastep-indicator` es el icono de bandeja de **Gammastep**: ajusta la temperatura de color según la hora (más cálida de noche). Escribe la misma LUT de gamma que `display-contrast`.

No viene con GNOME de fábrica. En esta clase de instalación suele estar porque:

- alguien lo instaló a mano (`apt install gammastep`), o
- un paquete lo sugiere (`display-contrast` lo lista en `Suggests`, y escritorios como Budgie lo recomiendan).

El paquete `gammastep` instala `gammastep` y `gammastep-indicator`. El `.desktop` de usuario en `~/.config/autostart/` aparece cuando el indicador se habilita al inicio.

Como ambos tocan la LUT, hay tres modos (`Configuración` o CLI):

```bash
display-contrast gammastep status
display-contrast gammastep together   # Gammastep = temperatura; display-contrast compone contraste
display-contrast gammastep override   # display-contrast manda y frena Gammastep en la sesión
display-contrast gammastep disable    # apaga autostart de Gammastep y detiene el proceso
```

`disable` no desinstala el paquete.
