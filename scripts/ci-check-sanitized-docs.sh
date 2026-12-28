#!/usr/bin/env bash
# Falla si archivos trackeados (o el árbol público) contienen paths de home
# o fugas de rutas Projects locales. Seguro para CI en repo público.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

fail=0

# Patrones armados en runtime para que este archivo no se auto-detecte.
PAT_HOME="/"
PAT_HOME+="home/"
PAT_PROJECTS="/"
PAT_PROJECTS+="Projects/(01_|02_|04_|05_|06_|_shared)"
PAT_SHARED_KEYS="/"
PAT_SHARED_KEYS+="home/[^[:space:]]*_shared-keys"

collect_files() {
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    mapfile -t files < <(git ls-files)
    if [[ "${#files[@]}" -gt 0 ]]; then
      return 0
    fi
  fi
  # Sin commits aún: escanear el árbol público (sin .cursor / dist / build)
  mapfile -t files < <(
    find . -type f \
      ! -path './.git/*' \
      ! -path './.cursor/*' \
      ! -path './dist/*' \
      ! -path './build/*' \
      ! -path './__pycache__/*' \
      ! -path './debian/display-contrast/*' \
      ! -path './debian/.debhelper/*' \
      ! -name '*.pyc' \
      | sed 's|^\./||'
  )
}

collect_files

if [[ "${#files[@]}" -eq 0 ]]; then
  echo "SKIP: no files to scan"
  exit 0
fi

check_pattern() {
  local label="$1"
  local pattern="$2"
  local hits
  hits="$(rg -n --no-heading -e "$pattern" -- "${files[@]}" 2>/dev/null || true)"
  if [[ -n "$hits" ]]; then
    echo "FAIL: $label"
    echo "$hits"
    fail=1
  fi
}

check_pattern "absolute home paths" "$PAT_HOME"
check_pattern "local Projects path leak" "$PAT_PROJECTS"
check_pattern "hardcoded home shared-keys path" "$PAT_SHARED_KEYS"

# .cursor no debe versionarse en repo público
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  tracked_cursor="$(git ls-files '.cursor' '.cursor/*' 2>/dev/null || true)"
  if [[ -n "$tracked_cursor" ]]; then
    echo "FAIL: .cursor/ must not be tracked"
    echo "$tracked_cursor"
    fail=1
  fi
fi

if [[ "$fail" -ne 0 ]]; then
  echo "Sanitized-docs check failed"
  exit 1
fi

echo "Sanitized-docs OK"
