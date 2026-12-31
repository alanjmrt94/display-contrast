#!/usr/bin/env bash
# Instalador de usuario: wrapper + motor Python + .desktop.
#
# Uso:
#   bash packaging/ubuntu/install.sh
#   bash packaging/ubuntu/install.sh --autostart
#   bash packaging/ubuntu/install.sh --uninstall
#   sudo bash packaging/ubuntu/install.sh --prefix /usr
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APP=display-contrast

PREFIX=""
AUTOSTART=0
UNINSTALL=0

usage() {
  cat <<'EOF'
Uso: packaging/ubuntu/install.sh [opciones]

  (sin flags)     Instala en ~/.local (bin + share + menú aplicaciones)
  --autostart     También copia el .desktop a autostart/
  --prefix DIR    Raíz (default: ~/.local). Sistema: --prefix /usr
  --uninstall     Quita binario, datos y .desktop de este prefijo
  -h, --help      Ayuda

Tras instalar, asegurate de tener ~/.local/bin en el PATH.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
  --prefix)
    PREFIX="${2:-}"
    [[ -n "$PREFIX" ]] || {
      echo "falta valor de --prefix" >&2
      exit 1
    }
    shift 2
    ;;
  --autostart)
    AUTOSTART=1
    shift
    ;;
  --uninstall)
    UNINSTALL=1
    shift
    ;;
  -h | --help)
    usage
    exit 0
    ;;
  *)
    echo "opción desconocida: $1" >&2
    usage >&2
    exit 1
    ;;
  esac
done

if [[ -z "$PREFIX" ]]; then
  PREFIX="${HOME}/.local"
fi

BIN_DIR="${PREFIX}/bin"
DATA_PREFIX="${PREFIX}/share"
SHARE_APP="${DATA_PREFIX}/display-contrast"
APP_DESKTOP_DIR="${DATA_PREFIX}/applications"
AUTOSTART_DIR="${HOME}/.config/autostart"
BIN_DEST="${BIN_DIR}/${APP}"

uninstall_all() {
  rm -f "${BIN_DEST}"
  rm -rf "${SHARE_APP}"
  rm -f "${APP_DESKTOP_DIR}/${APP}.desktop"
  rm -f "${AUTOSTART_DIR}/${APP}.desktop"
  rm -f "${PREFIX}/share/man/man1/${APP}.1"
  rm -f "${PREFIX}/share/man/es/man1/${APP}.1"
  echo "quitado de ${PREFIX}"
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_DESKTOP_DIR}" 2>/dev/null || true
  fi
}

install_all() {
  local wrapper="${ROOT}/display-contrast"
  local py="${ROOT}/display-contrast.py"
  local ver="${ROOT}/VERSION"
  local desktop_src="${ROOT}/packaging/desktop/${APP}.desktop"

  [[ -x "$wrapper" || -f "$wrapper" ]] || {
    echo "falta $wrapper" >&2
    exit 1
  }
  [[ -f "$py" ]] || {
    echo "falta $py" >&2
    exit 1
  }
  [[ -f "$desktop_src" ]] || {
    echo "falta $desktop_src" >&2
    exit 1
  }

  install -d -m 755 "${BIN_DIR}"
  install -d -m 755 "${SHARE_APP}"
  install -d -m 755 "${SHARE_APP}/display_contrast"
  install -d -m 755 "${APP_DESKTOP_DIR}"
  install -d -m 755 "${PREFIX}/share/man/man1"
  install -d -m 755 "${PREFIX}/share/man/es/man1"

  install -m 755 "$wrapper" "${BIN_DEST}"
  install -m 644 "$py" "${SHARE_APP}/display-contrast.py"
  if [[ -f "${ROOT}/i18n.py" ]]; then
    install -m 644 "${ROOT}/i18n.py" "${SHARE_APP}/i18n.py"
  fi
  if [[ -f "$ver" ]]; then
    install -m 644 "$ver" "${SHARE_APP}/VERSION"
  fi
  if [[ -d "${ROOT}/display_contrast" ]]; then
    install -m 644 "${ROOT}/display_contrast/"*.py "${SHARE_APP}/display_contrast/"
  fi
  if [[ -f "${ROOT}/man/display-contrast.1" ]]; then
    install -m 644 "${ROOT}/man/display-contrast.1" "${PREFIX}/share/man/man1/display-contrast.1"
  fi
  if [[ -f "${ROOT}/man/es/man1/display-contrast.1" ]]; then
    install -m 644 "${ROOT}/man/es/man1/display-contrast.1" \
      "${PREFIX}/share/man/es/man1/display-contrast.1"
  fi

  # .desktop con Exec absoluto para menú de usuario
  {
    echo "[Desktop Entry]"
    echo "Type=Application"
    echo "Name=Display Contrast"
    echo "Name[es]=Contraste y color"
    echo "Comment=Native contrast and color adjustment (GNOME Mutter)"
    echo "Comment[es]=Ajuste nativo de contraste y color (GNOME Mutter)"
    echo "Exec=\"${BIN_DEST}\""
    echo "Icon=preferences-color"
    echo "Terminal=false"
    echo "Categories=Settings;DesktopSettings;"
    echo "StartupNotify=false"
    echo "Keywords=contrast;gamma;color;display;saturation;"
  } >"${APP_DESKTOP_DIR}/${APP}.desktop"
  chmod 644 "${APP_DESKTOP_DIR}/${APP}.desktop"

  if [[ "$AUTOSTART" -eq 1 ]]; then
    mkdir -p "${AUTOSTART_DIR}"
    {
      echo "[Desktop Entry]"
      echo "Type=Application"
      echo "Name=Display Contrast"
      echo "Name[es]=Contraste y color"
      echo "Comment=Opens the contrast adjustment"
      echo "Comment[es]=Abre el ajuste de contraste"
      echo "Exec=\"${BIN_DEST}\""
      echo "Icon=preferences-color"
      echo "Terminal=false"
      echo "X-GNOME-Autostart-enabled=true"
      echo "X-GNOME-Autostart-Delay=6"
    } >"${AUTOSTART_DIR}/${APP}.desktop"
    chmod 644 "${AUTOSTART_DIR}/${APP}.desktop"
    echo "autostart: ${AUTOSTART_DIR}/${APP}.desktop"
  fi

  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_DESKTOP_DIR}" 2>/dev/null || true
  fi

  echo "instalado: ${BIN_DEST}"
  echo "motor:     ${SHARE_APP}/display-contrast.py"
  echo "menú:      ${APP_DESKTOP_DIR}/${APP}.desktop"
}

if [[ "$UNINSTALL" -eq 1 ]]; then
  uninstall_all
else
  install_all
fi
