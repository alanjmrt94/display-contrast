"""Constantes, rutas XDG y tablas de presets."""

from __future__ import annotations

import os
from pathlib import Path

from i18n import t, tf


def preset_label(name: str, meta: dict) -> str:
    if name in PRESETS:
        key = f"preset_{name}"
        translated = t(key)
        if translated != key:
            return translated
    return str(meta.get("label", name))


def tool_label(key: str, meta: dict) -> str:
    translated = t(f"tool_{key.replace('-', '_')}")
    if translated != f"tool_{key.replace('-', '_')}":
        return translated
    return str(meta.get("label", key))


# Repo y layout instalado: VERSION / wrapper viven junto a display-contrast.py,
# un nivel arriba del paquete display_contrast/.
_PKG_DIR = Path(__file__).resolve().parent
SCRIPT_DIR = _PKG_DIR.parent if _PKG_DIR.name == "display_contrast" else _PKG_DIR
_VERSION_FILE = SCRIPT_DIR / "VERSION"

try:
    __version__ = _VERSION_FILE.read_text(encoding="utf-8").strip()
except OSError:
    __version__ = "0.5.0"

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))

STATE_HOME = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))

STATE_DIR = STATE_HOME / "display-contrast"

STATE_FILE = CONFIG_DIR / "display-contrast.json"

CUSTOM_PRESETS_FILE = CONFIG_DIR / "display-contrast-presets.json"

RESTORE_LOG = STATE_DIR / "restore.log"

UI_LOCK_FILE = STATE_DIR / "ui.lock"

UI_SHOW_FILE = STATE_DIR / "ui.show"

AUTOSTART_DIR = CONFIG_DIR / "autostart"

AUTOSTART_RESTORE = AUTOSTART_DIR / "display-contrast-restore.desktop"

AUTOSTART_APP = AUTOSTART_DIR / "display-contrast.desktop"

AUTOSTART_DESKTOP = AUTOSTART_RESTORE

COLOR_COMPETITORS = (
    "gammastep",
    "redshift",
    "gnome-color",
)

GAMMASTEP_MODES = ("together", "override", "disable")

DEFAULT_GAMMASTEP_MODE = "together"

GAMMASTEP_AUTOSTART = AUTOSTART_DIR / "gammastep-indicator.desktop"


def gammastep_mode_label(mode: str) -> str:
    return {
        "together": t("gs_together"),
        "override": t("gs_override"),
        "disable": t("gs_disable"),
    }.get(mode, mode)


_TOGETHER_CACHE: dict = {"base": {}, "written": {}, "mode": None}

SETTINGS_DEFAULTS = {
    "persist": True,
    "apply_on_login": True,
    "start_on_login": True,
    "start_minimized": True,
    "close_to_tray": True,
    "exp_rgb_r": 1.0,
    "exp_rgb_g": 1.0,
    "exp_rgb_b": 1.0,
    "exp_force_ctm": False,
    # Calidez solo por LUT (no toca gsettings de luz nocturna).
    "exp_warmth": 0.0,
    # Levantado de sombras 0..0.25 (útil en paneles lavados / oscuros).
    "exp_shadows": 0.0,
}


def color_mode_label(cm: int) -> str:
    if cm == 0:
        return t("color_srgb")
    if cm == 1:
        return "BT.2100"
    if cm == 2:
        return "BT.2100 / HDR"
    return tf("color_mode_n", cm=cm)


DEFAULT_PRESET = "reset"

AUTHOR_GITHUB = "https://github.com/alanjmrt94"

AUTHOR_NAME = "alanjmrt94"

PRESET_VISIBLE_ROWS = 8

PRESET_ROW_HEIGHT_PX = 28

PRESETS: dict[str, dict] = {
    "reset": {
        "label": "Restablecer (de fábrica/default)",
        "contrast": 1.0,
        "gamma": 1.0,
        "brightness": 0.0,
        "saturation": 1.0,
        "tint": 0.0,
        "night_light": False,
    },
    "contrast": {
        "label": "Mas contraste",
        "contrast": 1.25,
        "gamma": 0.69,
        "brightness": 0.11,
        "saturation": 1.03,
        "tint": -0.11,
        "night_light": False,
    },
    "vivid": {
        "label": "Colores vivos",
        "contrast": 1.04,
        "gamma": 1.11,
        "brightness": -0.04,
        "saturation": 1.04,
        "tint": 0.40,
        "night_light": False,
    },
    "daylight": {
        "label": "Luz de dia (frio)",
        "contrast": 1.1,
        "gamma": 1.15,
        "brightness": 0.0,
        "saturation": 1.07,
        "tint": -0.18,
        "night_light": False,
    },
    "night": {
        "label": "Noche (calido)",
        "contrast": 1.08,
        "gamma": 0.95,
        "brightness": -0.05,
        "saturation": 0.95,
        "tint": 0.28,
        "night_light": 3400,
    },
    "extreme": {
        "label": "Extremo",
        # Valores del antiguo preset personalizado «5».
        "contrast": 1.48,
        "gamma": 1.33,
        "brightness": 0.04,
        "saturation": 0.96,
        "tint": 0.02,
        "night_light": False,
    },
    "soft": {
        "label": "Suave",
        "contrast": 0.92,
        "gamma": 1.08,
        "brightness": 0.02,
        "saturation": 0.88,
        "tint": 0.08,
        "night_light": 4500,
    },
    "lift": {
        "label": "Mas brillo (aclara oscuros)",
        # Valores del preset personalizado «CS».
        "contrast": 0.95,
        "gamma": 1.05,
        "brightness": 0.05,
        "saturation": 1.0,
        "tint": 0.0,
        "night_light": False,
    },
    "cinema": {
        "label": "Cine (contraste + calido suave)",
        "contrast": 1.18,
        "gamma": 0.98,
        "brightness": -0.03,
        "saturation": 1.06,
        "tint": 0.22,
        "night_light": 4200,
    },
}

TOOLS = {
    "gcm": {
        "label": "GNOME Color Manager (perfiles ICC)",
        "bin": "gcm-viewer",
        "args": [],
    },
    "gcm-prefs": {
        "label": "Preferencias de color del sistema",
        "bin": "gnome-control-center",
        "args": ["color"],
    },
    "gammastep": {
        "label": "Gammastep (temperatura continua)",
        "bin": "gammastep-indicator",
        "fallback": "gammastep",
        "args": [],
    },
    "nvidia": {
        "label": "NVIDIA Settings",
        "bin": "nvidia-settings",
        "args": [],
    },
}


def normalize_gammastep_mode(value) -> str:
    mode = str(value or DEFAULT_GAMMASTEP_MODE).strip().lower()
    return mode if mode in GAMMASTEP_MODES else DEFAULT_GAMMASTEP_MODE


BUILTIN_PRESET_KEYS = (
    "contrast",
    "gamma",
    "brightness",
    "saturation",
    "tint",
    "night_light",
)
