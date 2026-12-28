#!/usr/bin/env bash
# Build, sign and optionally upload display-contrast for multiple Ubuntu series.
# Usage:
#   ./scripts/ppa-release-series.sh              # deb-src + sign for all series
#   UPLOAD=1 ./scripts/ppa-release-series.sh     # also dput to the PPA
#   SERIES="jammy noble" ./scripts/ppa-release-series.sh
#
# NO ejecutar UPLOAD=1 sin pedido explícito del mantenedor.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

# Opcional: export SHARED_KEYS=/path/to/local-keys-dir (con launchpad/ubuntu-tools.env).
if [[ -n "${SHARED_KEYS:-}" && -f "${SHARED_KEYS}/launchpad/ubuntu-tools.env" ]]; then
  # shellcheck disable=SC1091
  set -a
  # shellcheck source=/dev/null
  . "${SHARED_KEYS}/launchpad/ubuntu-tools.env"
  set +a
fi

DEBSIGN_KEYID="${DEBSIGN_KEYID:-5077A813F9AE818752168EA173140C59FF3EBE5D}"
LAUNCHPAD_PPA="${LAUNCHPAD_PPA:-ppa:alanjmrt94/ubuntu-tools}"
UPLOAD="${UPLOAD:-0}"

# Solo series aceptadas por Launchpad PPA (plucky/questing obsolete).
# Override with SERIES="jammy noble"
DEFAULT_SERIES=(focal jammy noble resolute)
if [[ -n "${SERIES:-}" ]]; then
  # shellcheck disable=SC2206
  SERIES_LIST=($SERIES)
else
  SERIES_LIST=("${DEFAULT_SERIES[@]}")
fi

# Single source of truth: VERSION file + DEB_VERSION in the Makefile
makefile_var() {
  local name="$1"
  sed -n "s/^${name}[[:space:]]*=[[:space:]]*//p" Makefile | head -1 | tr -d '[:space:]'
}

VERSION="${VERSION:-$(cat VERSION 2>/dev/null | tr -d '[:space:]')}"
DEB_VERSION="${DEB_VERSION:-$(makefile_var DEB_VERSION)}"
if [[ -z "$VERSION" || -z "$DEB_VERSION" ]]; then
  echo "Error: no se pudo leer VERSION/DEB_VERSION"
  exit 1
fi

CHANGELOG_BAK="$(mktemp)"
cp debian/changelog "$CHANGELOG_BAK"

restore_changelog() {
  cp "$CHANGELOG_BAK" debian/changelog
  rm -f "$CHANGELOG_BAK"
}
trap restore_changelog EXIT

echo "PPA: ${LAUNCHPAD_PPA}"
echo "Version: ${VERSION}-${DEB_VERSION}"
echo "Series: ${SERIES_LIST[*]}"
echo "Sign key: ${DEBSIGN_KEYID}"
echo "Upload: ${UPLOAD}"
echo

for series in "${SERIES_LIST[@]}"; do
  pkg_version="${VERSION}-${DEB_VERSION}~${series}1"
  echo "======== ${series} (${pkg_version}) ========"

  cat > debian/changelog <<EOF
display-contrast (${pkg_version}) ${series}; urgency=medium

  * Build for Ubuntu ${series}.
  * Release for ppa:alanjmrt94/ubuntu-tools.

 -- alanjmrt94 <alanjmartinez94@gmail.com>  $(date -R)
EOF

  # clean-build: no borra dist/ para ir acumulando series firmadas
  make clean-build >/dev/null
  mkdir -p dist
  dpkg-buildpackage -S -us -uc

  # dpkg-buildpackage deja artefactos en el padre; mover a dist/
  shopt -s nullglob
  moved=0
  for f in "../display-contrast_${pkg_version}"*; do
    mv -f "$f" dist/
    moved=1
  done
  shopt -u nullglob
  if [[ "$moved" -eq 0 ]]; then
    echo "Error: no hay artefactos en ../display-contrast_${pkg_version}*"
    exit 1
  fi

  changes="dist/display-contrast_${pkg_version}_source.changes"
  if [[ ! -f "$changes" ]]; then
    echo "Error: missing $changes"
    exit 1
  fi

  if ! command -v debsign >/dev/null 2>&1; then
    echo "Error: debsign not found. Install: sudo apt install devscripts dput"
    exit 1
  fi

  debsign -k "$DEBSIGN_KEYID" "$changes"

  if [[ "$UPLOAD" == "1" ]]; then
    if ! command -v dput >/dev/null 2>&1; then
      echo "Error: dput not found. Install: sudo apt install dput"
      exit 1
    fi
    dput "$LAUNCHPAD_PPA" "$changes"
  else
    echo "Firmado: $changes (sin subir; UPLOAD=1 para dput)"
  fi
  echo
done

echo "Listo. Changelog del repo restaurado. Artefactos en dist/."
if [[ "$UPLOAD" != "1" ]]; then
  echo "Para subir todo: UPLOAD=1 ./scripts/ppa-release-series.sh"
fi
