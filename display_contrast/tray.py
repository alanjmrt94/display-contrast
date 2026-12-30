"""Bandeja Ayatana, lock de UI y helpers de escritorio."""
from __future__ import annotations

import fcntl
import os
import time
from pathlib import Path

from i18n import t

from display_contrast.const import (
    STATE_DIR,
    UI_LOCK_FILE,
    UI_SHOW_FILE,
)

_UI_LOCK_FH = None

def _sanitize_gtk_modules_for_wayland() -> None:
    """Evita Gdk-CRITICAL de appmenu-gtk-module en Wayland (ventana aun no realizada)."""
    modules = os.environ.get("GTK_MODULES", "")
    if not modules:
        return
    cleaned = [
        m
        for m in modules.split(":")
        if m and m not in ("appmenu-gtk-module", "unity-gtk-module")
    ]
    if cleaned:
        os.environ["GTK_MODULES"] = ":".join(cleaned)
    else:
        os.environ.pop("GTK_MODULES", None)

TRAY_BACKENDS = (
    {
        "id": "ayatana-gtk3",
        "namespace": "AyatanaAppIndicator3",
        "version": "0.1",
        "kind": "gtk3",
        "package": "gir1.2-ayatanaappindicator3-0.1",
        "dbusmenu": True,
    },
    {
        "id": "appindicator3",
        "namespace": "AppIndicator3",
        "version": "0.1",
        "kind": "gtk3",
        "package": "gir1.2-appindicator3-0.1",
        "dbusmenu": True,
    },
    {
        "id": "ayatana-glib",
        "namespace": "AyatanaAppIndicatorGlib",
        "version": "2.0",
        "kind": "glib",
        "package": "gir1.2-ayatanaappindicatorglib-2.0",
        "dbusmenu": False,
    },
)

def read_os_release() -> dict[str, str]:
    """Lee /etc/os-release; vacío si no está disponible."""
    data: dict[str, str] = {}
    try:
        text = Path("/etc/os-release").read_text(encoding="utf-8")
    except OSError:
        return data
    for line in text.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        data[key] = val.strip().strip('"')
    return data

def ubuntu_series_info() -> tuple[str, tuple[int, int] | None]:
    """Codename y VERSION_ID de Ubuntu, si aplica."""
    rel = read_os_release()
    codename = (rel.get("UBUNTU_CODENAME") or rel.get("VERSION_CODENAME") or "").lower()
    version_id = rel.get("VERSION_ID") or ""
    parsed: tuple[int, int] | None = None
    try:
        parts = version_id.split(".")
        parsed = (int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)
    except ValueError:
        parsed = None
    return codename, parsed

def desktop_session_tokens() -> set[str]:
    """Tokens del escritorio actual (ubuntu, gnome, lomiri, …)."""
    raw = " ".join(
        (
            os.environ.get("XDG_CURRENT_DESKTOP", ""),
            os.environ.get("XDG_SESSION_DESKTOP", ""),
            os.environ.get("DESKTOP_SESSION", ""),
        )
    ).lower()
    tokens: set[str] = set()
    for chunk in raw.replace(":", " ").replace(";", " ").split():
        if chunk:
            tokens.add(chunk)
    return tokens

def tray_host_prefers_gio_menu() -> bool:
    """Lomiri/Ayatana pueden consumir menús Gio; GNOME y SNI clásico usan dbusmenu."""
    return bool(desktop_session_tokens() & {"lomiri", "ayatana", "unity8"})

def probe_tray_backend(namespace: str, version: str):
    """Devuelve el módulo GI si el typelib está instalado."""
    import gi

    try:
        gi.require_version(namespace, version)
        module = __import__("gi.repository", fromlist=[namespace])
        return getattr(module, namespace)
    except (ValueError, ImportError, AttributeError):
        return None

def available_tray_backends() -> list[dict]:
    """Backends AppIndicator realmente instalados en esta máquina."""
    found: list[dict] = []
    for item in TRAY_BACKENDS:
        module = probe_tray_backend(item["namespace"], item["version"])
        if module is None:
            continue
        entry = dict(item)
        entry["module"] = module
        found.append(entry)
    return found

def tray_backend_preference_ids() -> list[str]:
    """Orden según host de bandeja, serie Ubuntu y lo instalado.

    GNOME / ubuntu-appindicators y la mayoría de hosts SNI necesitan dbusmenu
    (AyatanaAppIndicator3 o AppIndicator3). El backend Glib queda de último
    recurso, salvo escritorios Lomiri/Ayatana que sí hablan menús Gio.
    En Ubuntu < 22.04 se prefiere AppIndicator3 si está presente.
    """
    _codename, version = ubuntu_series_info()
    dbusmenu_order = ["ayatana-gtk3", "appindicator3", "ayatana-glib"]
    if version is not None and version < (22, 4):
        dbusmenu_order = ["appindicator3", "ayatana-gtk3", "ayatana-glib"]
    if tray_host_prefers_gio_menu():
        return ["ayatana-glib", "ayatana-gtk3", "appindicator3"]
    return dbusmenu_order

def choose_tray_backend() -> dict | None:
    """Elige el backend más adecuado entre los instalados."""
    available = {item["id"]: item for item in available_tray_backends()}
    if not available:
        return None
    for backend_id in tray_backend_preference_ids():
        chosen = available.get(backend_id)
        if chosen is not None:
            return chosen
    return next(iter(available.values()))

def load_tray_indicator_backend():
    """Carga AppIndicator compatible con la sesión y lo instalado.

    Returns:
        (kind, module) where kind is \"glib\" (Gio.Menu) or \"gtk3\" (Gtk.Menu).
    """
    chosen = choose_tray_backend()
    if chosen is None:
        raise ImportError(
            t("tray_import")
        )
    return chosen["kind"], chosen["module"]

def acquire_ui_lock() -> bool:
    """Una sola instancia de la UI. False si ya hay otra corriendo."""
    global _UI_LOCK_FH
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(UI_LOCK_FILE, "a+", encoding="utf-8")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return False
    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    _UI_LOCK_FH = fh
    return True

def request_ui_show() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    UI_SHOW_FILE.write_text(str(time.time()), encoding="utf-8")

