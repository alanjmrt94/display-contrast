#!/usr/bin/env python3
"""Ajuste nativo de contraste / gamma / saturacion en GNOME Wayland (Mutter).

Usa org.gnome.Mutter.DisplayConfig (SetCrtcGamma + SetOutputCTM).
El panel eDP lo maneja Intel; nvidia-settings Digital Vibrance no aplica al panel interno.

Comandos: status | doctor | list | preset | set | restore | bright | tools
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from i18n import current_language, set_language, t, tf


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

_VERSION_FILE = Path(__file__).resolve().parent / "VERSION"
try:
    __version__ = _VERSION_FILE.read_text(encoding="utf-8").strip()
except OSError:
    __version__ = "0.5.0"

try:
    import dbus
except ImportError:
    try:
        from i18n import t as _t_missing
    except ImportError:
        _t_missing = lambda _k: "Falta el paquete python3-dbus."  # noqa: E731
    print(_t_missing("missing_dbus"), file=sys.stderr)
    sys.exit(1)

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
STATE_HOME = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
STATE_DIR = STATE_HOME / "display-contrast"
STATE_FILE = CONFIG_DIR / "display-contrast.json"
CUSTOM_PRESETS_FILE = CONFIG_DIR / "display-contrast-presets.json"
RESTORE_LOG = STATE_DIR / "restore.log"
UI_LOCK_FILE = STATE_DIR / "ui.lock"
UI_SHOW_FILE = STATE_DIR / "ui.show"
_UI_LOCK_FH = None
AUTOSTART_DIR = CONFIG_DIR / "autostart"
AUTOSTART_RESTORE = AUTOSTART_DIR / "display-contrast-restore.desktop"
AUTOSTART_APP = AUTOSTART_DIR / "display-contrast.desktop"
# Nombre anterior (solo restore); se migra al separar las opciones.
AUTOSTART_DESKTOP = AUTOSTART_RESTORE
SCRIPT_DIR = Path(__file__).resolve().parent

# Competidores habituales de LUT / color en autostart XDG.
COLOR_COMPETITORS = (
    "gammastep",
    "redshift",
    "gnome-color",
)

# Relación con Gammastep (misma LUT de temperatura / gamma).
GAMMASTEP_MODES = ("together", "override", "disable")
DEFAULT_GAMMASTEP_MODE = "together"
GAMMASTEP_AUTOSTART = AUTOSTART_DIR / "gammastep-indicator.desktop"
def gammastep_mode_label(mode: str) -> str:
    return {
        "together": t("gs_together"),
        "override": t("gs_override"),
        "disable": t("gs_disable"),
    }.get(mode, mode)

# Cache del modo «juntos»: base de Gammastep y última LUT compuesta por CRTC.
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

# Presets: contrast, gamma, brightness, saturation (viveza), tint (-1 azul .. +1 ambar),
# night_light: None = no tocar | False = off | int Kelvin
DEFAULT_PRESET = "reset"

AUTHOR_GITHUB = "https://github.com/alanjmrt94"
AUTHOR_NAME = "alanjmrt94"
# Filas visibles en la lista de presets (el resto scrollea dentro del marco).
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
        "contrast": 1.30,
        "gamma": 0.51,
        "brightness": 0.27,
        "saturation": 0.98,
        "tint": 0.02,
        "night_light": False,
    },
    "vivid": {
        "label": "Colores vivos",
        "contrast": 1.03,
        "gamma": 1.11,
        "brightness": -0.04,
        "saturation": 0.94,
        "tint": 0.31,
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
        "contrast": 1.30,
        "gamma": 1.11,
        "brightness": 0.0,
        "saturation": 0.96,
        "tint": 0.05,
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


def mutter():
    bus = dbus.SessionBus()
    proxy = bus.get_object(
        "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig"
    )
    return dbus.Interface(proxy, "org.gnome.Mutter.DisplayConfig")


def serial_of(iface) -> int:
    return int(iface.GetCurrentState()[0])


def resolve_wrapper() -> Path:
    """Binario a usar en Exec= de autostart (instalación actual, no PATH)."""
    # Desarrollo: wrapper al lado del .py (repo).
    local = SCRIPT_DIR / "display-contrast"
    if local.is_file() and os.access(local, os.X_OK):
        return local.resolve()
    # Deb / install usuario: .py en <prefix>/share/display-contrast → <prefix>/bin
    if SCRIPT_DIR.name == "display-contrast" and (SCRIPT_DIR / "display-contrast.py").is_file():
        sibling = SCRIPT_DIR.parent.parent / "bin" / "display-contrast"
        if sibling.is_file():
            return sibling.resolve()
    usr_bin = Path("/usr/bin/display-contrast")
    if usr_bin.is_file() and os.access(usr_bin, os.X_OK):
        return usr_bin
    which = shutil.which("display-contrast")
    if which:
        return Path(which).resolve()
    return local


def desktop_exec_quote(value: str) -> str:
    """Cita un token de Exec= si tiene espacios u otros caracteres reservados."""
    text = str(value)
    if text and not any(ch in text for ch in ' \t\n"\'\\><~|&;$*?#`()'):
        return text
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("`", "\\`")
        .replace("$", "\\$")
    )
    return f'"{escaped}"'


def desktop_exec_line(wrapper: Path, *args: str) -> str:
    parts = [desktop_exec_quote(str(wrapper))]
    parts.extend(desktop_exec_quote(arg) for arg in args)
    return " ".join(parts)


def append_restore_log(ok: bool, message: str) -> None:
    """Registro corto del último restore (UI / doctor)."""
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        status = "OK" if ok else "FAIL"
        line = f"{stamp} {status} {message}\n"
        prev = ""
        if RESTORE_LOG.is_file():
            prev = RESTORE_LOG.read_text(encoding="utf-8")
        lines = (prev.splitlines() + [line.rstrip("\n")])[-40:]
        RESTORE_LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def read_last_restore_log() -> str | None:
    if not RESTORE_LOG.is_file():
        return None
    try:
        lines = [
            ln.strip()
            for ln in RESTORE_LOG.read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        return lines[-1] if lines else None
    except OSError:
        return None


def autostart_entry_enabled(path: Path) -> bool:
    """True si el .desktop de autostart no está oculto ni desactivado."""
    if not path.is_file():
        return False
    hidden = False
    enabled = True
    try:
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if line.lower().startswith("hidden="):
                hidden = line.split("=", 1)[1].strip().lower() in ("true", "1")
            elif line.lower().startswith("x-gnome-autostart-enabled="):
                enabled = line.split("=", 1)[1].strip().lower() not in (
                    "false",
                    "0",
                )
    except OSError:
        return False
    return (not hidden) and enabled


def list_color_competitors() -> list[str]:
    """Nombres de .desktop activos en autostart que pueden pisar el LUT."""
    found: list[str] = []
    if not AUTOSTART_DIR.is_dir():
        return found
    for path in sorted(AUTOSTART_DIR.glob("*.desktop")):
        name = path.name.lower()
        if name.startswith("display-contrast"):
            continue
        if not autostart_entry_enabled(path):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore").lower()
        except OSError:
            continue
        if any(key in name or key in text for key in COLOR_COMPETITORS):
            found.append(path.name)
    return found


def normalize_gammastep_mode(value) -> str:
    mode = str(value or DEFAULT_GAMMASTEP_MODE).strip().lower()
    return mode if mode in GAMMASTEP_MODES else DEFAULT_GAMMASTEP_MODE


def gammastep_installed() -> bool:
    return bool(shutil.which("gammastep") or shutil.which("gammastep-indicator"))


def gammastep_running() -> bool:
    try:
        out = subprocess.check_output(["pgrep", "-x", "gammastep"], text=True)
        if out.strip():
            return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass
    try:
        out = subprocess.check_output(
            ["pgrep", "-f", "gammastep-indicator"], text=True
        )
        return bool(out.strip())
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def _write_gammastep_autostart(enabled: bool) -> None:
    """Crea o actualiza el override de usuario del autostart de Gammastep."""
    AUTOSTART_DIR.mkdir(parents=True, exist_ok=True)
    system_desktop = Path("/usr/share/applications/gammastep-indicator.desktop")
    if GAMMASTEP_AUTOSTART.is_file():
        text = GAMMASTEP_AUTOSTART.read_text(encoding="utf-8")
    elif system_desktop.is_file():
        text = system_desktop.read_text(encoding="utf-8")
    else:
        text = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Gammastep Indicator\n"
            "Exec=gammastep-indicator\n"
            "Icon=gammastep\n"
            "Terminal=false\n"
        )
    lines = []
    seen_hidden = False
    seen_enabled = False
    for raw in text.splitlines():
        key = raw.split("=", 1)[0].strip().lower() if "=" in raw else ""
        if key == "hidden":
            lines.append(f"Hidden={'false' if enabled else 'true'}")
            seen_hidden = True
        elif key == "x-gnome-autostart-enabled":
            lines.append(
                f"X-GNOME-Autostart-enabled={'true' if enabled else 'false'}"
            )
            seen_enabled = True
        else:
            lines.append(raw)
    if not seen_hidden:
        lines.append(f"Hidden={'false' if enabled else 'true'}")
    if not seen_enabled:
        lines.append(f"X-GNOME-Autostart-enabled={'true' if enabled else 'false'}")
    GAMMASTEP_AUTOSTART.write_text("\n".join(lines) + "\n", encoding="utf-8")


def stop_gammastep(*, reset_ramps: bool = True) -> None:
    """Detiene Gammastep del usuario; opcionalmente resetea las rampas."""
    for cmd in (
        ["pkill", "-TERM", "-x", "gammastep-indicator"],
        ["pkill", "-TERM", "-x", "gammastep"],
    ):
        subprocess.run(
            cmd,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    if reset_ramps and shutil.which("gammastep"):
        subprocess.run(
            ["gammastep", "-x"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    _TOGETHER_CACHE["base"].clear()
    _TOGETHER_CACHE["written"].clear()


def enforce_gammastep_policy(mode: str | None = None) -> str:
    """Aplica el modo elegido: juntos / override / deshabilitar."""
    mode = normalize_gammastep_mode(
        mode if mode is not None else load_state().get("gammastep_mode")
    )
    prev_mode = _TOGETHER_CACHE.get("mode")
    if not gammastep_installed():
        _TOGETHER_CACHE["mode"] = mode
        return mode
    if mode == "disable":
        _write_gammastep_autostart(False)
        stop_gammastep(reset_ramps=True)
    elif mode == "override":
        # No toca el autostart: en el próximo login restore vuelve a frenarlo.
        stop_gammastep(reset_ramps=True)
    elif prev_mode != "together":
        # Solo invalidar cache al entrar a «juntos», no en cada Guardar.
        _TOGETHER_CACHE["base"].clear()
        _TOGETHER_CACHE["written"].clear()
    _TOGETHER_CACHE["mode"] = mode
    return mode


def compose_lut_onto_base(base, transfer):
    """Aplica la curva propia sobre una rampa ya existente (p. ej. Gammastep)."""
    size = len(transfer)
    max_i = max(size - 1, 1)
    values = []
    for sample in base:
        idx = int(round(int(sample) / 65535.0 * max_i))
        idx = max(0, min(size - 1, idx))
        values.append(dbus.UInt16(int(transfer[idx])))
    return dbus.Array(values, signature="q")


def gamma_ramps_close(left, right, tol: int = 96) -> bool:
    if left is None or right is None:
        return False
    if len(left) != len(right):
        return False
    for a, b in zip(left, right):
        if abs(int(a) - int(b)) > tol:
            return False
    return True


def crtc_is_active(crtc) -> bool:
    """CRTC con modo actual (Mutter: current_mode >= 0 y tamaño > 0)."""
    try:
        mode = int(crtc[6]) if len(crtc) > 6 else -1
        width = int(crtc[4]) if len(crtc) > 4 else 0
        height = int(crtc[5]) if len(crtc) > 5 else 0
        return mode >= 0 and width > 0 and height > 0
    except (TypeError, ValueError, IndexError):
        return False


def active_crtc_indices(crtcs) -> list[int]:
    idxs = [i for i, c in enumerate(crtcs) if crtc_is_active(c)]
    # Fallback: si Mutter aún no marcó modos, probar todos.
    return idxs if idxs else list(range(len(crtcs)))


def crtc_gamma_readable(iface=None) -> bool:
    """True si al menos un CRTC activo permite GetCrtcGamma (sesión lista)."""
    try:
        iface = iface or mutter()
        _ser, crtcs, _outputs, *_rest = iface.GetResources()
        if not crtcs:
            return False
        for idx in active_crtc_indices(crtcs):
            try:
                ser = serial_of(iface)
                red, _g, _b = iface.GetCrtcGamma(
                    dbus.UInt32(ser), dbus.UInt32(idx)
                )
                if len(red) > 0:
                    return True
            except Exception:
                continue
        return False
    except Exception:
        return False


GAMMA_MIN = 0.1
GAMMA_MAX = 5.0


def clamp_gamma(gamma: float) -> float:
    """Gamma usable: mayor que 0 y dentro de un rango razonable."""
    try:
        value = float(gamma)
    except (TypeError, ValueError):
        return 1.0
    if value != value:  # NaN
        return 1.0
    return max(GAMMA_MIN, min(GAMMA_MAX, value))


def _as_float(value, default: float) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if out != out:
        return default
    return out


def _as_bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
    return default


def tone_map(x: float, contrast: float, gamma: float, brightness: float) -> float:
    y = (x - 0.5) * contrast + 0.5 + brightness
    y = max(0.0, min(1.0, y))
    gamma = clamp_gamma(gamma)
    if gamma != 1.0 and y > 0.0:
        y = y ** (1.0 / gamma)
    return y


def apply_shadows_lift(y: float, shadows: float) -> float:
    """Levanta negros sin saturar blancos. shadows 0 = neutro."""
    s = max(0.0, min(0.35, float(shadows)))
    if s < 1e-6:
        return y
    return max(0.0, min(1.0, y + s * (1.0 - y) ** 2))


def apply_viveza_curve(y: float, saturation: float) -> float:
    """Curva S agresiva para Viveza (distinta del contraste lineal).

    sat=1 neutro; >1 mas punch en medios; <1 mas lavado.
    """
    s = max(0.05, float(saturation))
    if abs(s - 1.0) < 1e-6:
        return y
    # Mas marcada que un contraste suave: sat 1.5 → k≈2.6
    k = max(0.2, 1.0 + (s - 1.0) * 2.6)
    if y <= 0.0 or y >= 1.0:
        return y
    if y < 0.5:
        return 0.5 * (2.0 * y) ** k
    return 1.0 - 0.5 * (2.0 * (1.0 - y)) ** k


def make_rgb_luts(
    size: int,
    contrast: float,
    gamma: float,
    brightness: float,
    saturation: float,
    tint: float = 0.0,
    rgb_gain: tuple[float, float, float] | None = None,
    warmth: float = 0.0,
    shadows: float = 0.0,
) -> tuple:
    """Contraste (lineal) + Viveza (S + magenta/verde) + Tinte (azul/ambar).

    - Contraste: expande todos los canales igual desde 0.5
    - Viveza: curva S fuerte + toque magenta↔verde (croma)
    - Tinte: eje distinto ámbar↔azul (R vs B), independiente
    - Calidez (warmth): ámbar/azul suave solo por LUT (no gsettings)
    - Sombras: levanta negros
    """
    s = max(0.0, float(saturation))
    t = max(-1.0, min(1.0, float(tint)))
    w = max(-1.0, min(1.0, float(warmth)))

    # Croma de viveza: >1 empuja magenta (R/B↑ G↓); <1 al reves (mas verdoso/lavado)
    chroma = (s - 1.0) * 0.62
    c_r = 1.0 + chroma * 0.58
    c_g = 1.0 - chroma * 0.52
    c_b = 1.0 + chroma * 0.64

    # Tinte ámbar (+) / azul (−) como ganancia: en tema oscuro el contraste
    # alrededor de 0.5 invertía el color (día se veía rojizo, noche azulado).
    g_r = 1.0 + t * 0.48
    g_g = 1.0 + t * 0.06
    g_b = 1.0 - t * 0.52

    # Calidez experimental (más suave que tinte)
    g_r += w * 0.22
    g_g += w * 0.04
    g_b -= w * 0.26

    gr, gg, gb = rgb_gain if rgb_gain is not None else (1.0, 1.0, 1.0)
    g_r *= max(0.2, min(2.5, float(gr)))
    g_g *= max(0.2, min(2.5, float(gg)))
    g_b *= max(0.2, min(2.5, float(gb)))

    c_r = max(0.2, min(2.6, c_r))
    c_g = max(0.2, min(2.6, c_g))
    c_b = max(0.2, min(2.6, c_b))
    g_r = max(0.2, min(2.6, g_r))
    g_g = max(0.2, min(2.6, g_g))
    g_b = max(0.2, min(2.6, g_b))

    def chan_lut(chroma_f: float, gain: float) -> "dbus.Array":
        values = []
        denom = max(size - 1, 1)
        for i in range(size):
            x = i / denom
            y = tone_map(x, contrast, gamma, brightness)
            y = apply_viveza_curve(y, saturation)
            y = apply_shadows_lift(y, shadows)
            y = 0.5 + (y - 0.5) * chroma_f
            y *= gain
            y = max(0.0, min(1.0, y))
            values.append(dbus.UInt16(int(round(y * 65535.0))))
        return dbus.Array(values, signature="q")

    return chan_lut(c_r, g_r), chan_lut(c_g, g_g), chan_lut(c_b, g_b)


def s31_32_sign_magnitude(value: float) -> int:
    """S31.32 sign-magnitude (formato RandR/Mutter CTM)."""
    temp = int(round(abs(value) * (1 << 32))) & 0x7FFFFFFFFFFFFFFF
    if value < 0:
        temp |= 1 << 63
    return temp


def saturation_ctm(sat: float) -> tuple:
    r, g, b = 0.2126, 0.7152, 0.0722
    m00 = r + (1 - r) * sat
    m01 = g * (1 - sat)
    m02 = b * (1 - sat)
    m10 = r * (1 - sat)
    m11 = g + (1 - g) * sat
    m12 = b * (1 - sat)
    m20 = r * (1 - sat)
    m21 = g * (1 - sat)
    m22 = b + (1 - b) * sat
    c = s31_32_sign_magnitude
    return (
        c(m00),
        c(m01),
        c(m02),
        c(m10),
        c(m11),
        c(m12),
        c(m20),
        c(m21),
        c(m22),
    )


def set_night_light(kelvin) -> None:
    schema = "org.gnome.settings-daemon.plugins.color"
    if kelvin is False:
        subprocess.run(
            ["gsettings", "set", schema, "night-light-enabled", "false"],
            check=False,
        )
    elif isinstance(kelvin, int):
        subprocess.run(
            ["gsettings", "set", schema, "night-light-enabled", "true"],
            check=False,
        )
        subprocess.run(
            [
                "gsettings",
                "set",
                schema,
                "night-light-temperature",
                f"uint32 {kelvin}",
            ],
            check=False,
        )
        subprocess.run(
            ["gsettings", "set", schema, "night-light-schedule-automatic", "false"],
            check=False,
        )


def _sysfs_backlight_dirs() -> list[Path]:
    root = Path("/sys/class/backlight")
    if not root.is_dir():
        return []
    # Preferir paneles reales; amdgpu_bl* / intel_backlight / nvidia_* / acpi_video*
    dirs = [p for p in sorted(root.iterdir()) if p.is_dir()]
    preferred = []
    rest = []
    for p in dirs:
        name = p.name.lower()
        if any(k in name for k in ("intel", "amdgpu", "nvidia", "ddcci")):
            preferred.append(p)
        else:
            rest.append(p)
    return preferred + rest


BACKLIGHT_MIN = 1
BACKLIGHT_MAX = 100


def clamp_backlight_percent(percent: float) -> int:
    return int(round(max(float(BACKLIGHT_MIN), min(float(BACKLIGHT_MAX), percent))))


def _sysfs_backlight_percent() -> float | None:
    """Respaldo lineal si Mutter no expone el backlight."""
    for bl in _sysfs_backlight_dirs():
        try:
            raw_path = bl / "actual_brightness"
            if not raw_path.is_file():
                raw_path = bl / "brightness"
            cur = int(raw_path.read_text())
            mx = int((bl / "max_brightness").read_text())
            if mx > 0:
                return 100.0 * cur / mx
        except Exception:
            continue
    return None


def _mutter_backlight_state() -> dict | None:
    """Estado GNOME/Mutter: porcentaje relativo a min..max, el mismo de las teclas."""
    try:
        iface = mutter()
        props = dbus.Interface(iface, "org.freedesktop.DBus.Properties")
        serial, items = props.Get("org.gnome.Mutter.DisplayConfig", "Backlight")
        chosen = None
        for item in items:
            info = dict(item)
            if bool(info.get("active", True)):
                chosen = info
                break
        if chosen is None and items:
            chosen = dict(items[0])
        if not chosen:
            return None
        mn = int(chosen["min"])
        mx = int(chosen["max"])
        val = int(chosen["value"])
        if mx <= mn:
            return None
        return {
            "serial": int(serial),
            "connector": str(chosen["connector"]),
            "min": mn,
            "max": mx,
            "value": val,
            "percent": 100.0 * (val - mn) / (mx - mn),
        }
    except Exception:
        return None


def _mutter_backlight_percent() -> float | None:
    state = _mutter_backlight_state()
    if state is not None:
        return float(state["percent"])
    try:
        iface = mutter()
        _ser, _crtcs, outputs, *_rest = iface.GetResources()
        for out in outputs:
            props = out[7] if len(out) > 7 else {}
            val = props.get("backlight")
            if val is not None and int(val) >= 0:
                return float(val)
    except Exception:
        pass
    return None


def backlight_percent() -> float | None:
    # Misma escala que GNOME y las teclas de brillo.
    mutter_bp = _mutter_backlight_percent()
    if mutter_bp is not None:
        return mutter_bp
    return _sysfs_backlight_percent()


def _change_mutter_backlight(percent: int) -> float:
    state = _mutter_backlight_state()
    iface = mutter()
    if state is not None:
        raw = state["min"] + int(
            round((state["max"] - state["min"]) * (percent / 100.0))
        )
        raw = max(state["min"], min(state["max"], raw))
        # El serial puede cambiar; releer justo antes de escribir.
        fresh = _mutter_backlight_state() or state
        iface.SetBacklight(
            dbus.UInt32(int(fresh["serial"])),
            str(fresh["connector"]),
            dbus.Int32(raw),
        )
        live = backlight_percent()
        return float(live if live is not None else percent)

    ser, _crtcs, outputs, *_rest = iface.GetResources()
    if not outputs:
        raise RuntimeError(t("err_no_outputs"))
    target = 0
    for idx, out in enumerate(outputs):
        props = out[7] if len(out) > 7 else {}
        if props.get("backlight") is not None:
            target = idx
            break
    try:
        new = iface.ChangeBacklight(
            dbus.UInt32(ser), dbus.UInt32(target), dbus.Int32(percent)
        )
        return float(new)
    except Exception:
        if target != 0:
            new = iface.ChangeBacklight(
                dbus.UInt32(ser), dbus.UInt32(0), dbus.Int32(percent)
            )
            return float(new)
        raise


def _backlight_matches(live: float | None, target: int) -> bool:
    if live is None:
        return False
    return abs(int(round(live)) - int(target)) <= 1


def set_backlight_percent(percent: float) -> float:
    """Ajusta el backlight en la escala de GNOME y devuelve el % real."""
    target = clamp_backlight_percent(percent)
    applied = _change_mutter_backlight(target)
    live = backlight_percent()
    if live is not None and not _backlight_matches(live, target):
        time.sleep(0.05)
        applied = _change_mutter_backlight(target)
        live = backlight_percent()
    if live is not None:
        return live
    return float(applied)


def bump_backlight(delta_percent: float) -> float | None:
    cur = backlight_percent()
    if cur is None:
        return None
    return set_backlight_percent(cur + delta_percent)


def stepped_backlight_target(current: float, direction: int) -> int:
    """Siguiente/anterior múltiplo de 10; el piso usable es 1%."""
    cur = clamp_backlight_percent(current)
    if direction > 0:
        if cur >= BACKLIGHT_MAX:
            return BACKLIGHT_MAX
        return min(BACKLIGHT_MAX, ((cur // 10) + 1) * 10)
    if cur <= 10:
        return BACKLIGHT_MIN
    if cur % 10 == 0:
        prev = cur - 10
    else:
        prev = (cur // 10) * 10
    return BACKLIGHT_MIN if prev < 10 else prev


def remember_backlight() -> None:
    bp = backlight_percent()
    if bp is None:
        return
    st = load_state()
    st["backlight_percent"] = round(float(bp), 1)
    save_state(st)


def load_custom_presets() -> dict:
    if CUSTOM_PRESETS_FILE.is_file():
        try:
            data = json.loads(CUSTOM_PRESETS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    return {}


def save_custom_presets(presets: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CUSTOM_PRESETS_FILE.write_text(
        json.dumps(presets, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


BUILTIN_PRESET_KEYS = (
    "contrast",
    "gamma",
    "brightness",
    "saturation",
    "tint",
    "night_light",
)


def builtin_presets_fingerprint() -> str:
    """Huella de versión + valores de los presets de fábrica."""
    payload = {
        "version": __version__,
        "presets": {
            key: {
                "label": meta.get("label"),
                **{field: meta.get(field) for field in BUILTIN_PRESET_KEYS},
            }
            for key, meta in PRESETS.items()
        },
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def refresh_builtin_presets() -> None:
    """Al reinstalar o cambiar versión, reinstala los perfiles de fábrica."""
    customs = load_custom_presets()
    cleaned = {k: v for k, v in customs.items() if k not in PRESETS}
    if cleaned != customs:
        save_custom_presets(cleaned)

    if not STATE_FILE.is_file():
        return

    st = load_state()
    fingerprint = builtin_presets_fingerprint()
    if (
        st.get("app_version") == __version__
        and st.get("builtin_presets_fp") == fingerprint
    ):
        return

    name = st.get("preset")
    if name in PRESETS:
        preset = PRESETS[name]
        for key in BUILTIN_PRESET_KEYS:
            st[key] = preset[key]
    st["app_version"] = __version__
    st["builtin_presets_fp"] = fingerprint
    save_state(st)


def migrate_retired_custom_presets() -> None:
    """Quita el personalizado «5» (valores absorbidos por Extreme builtin)."""
    customs = load_custom_presets()
    if "5" not in customs:
        return
    del customs["5"]
    save_custom_presets(customs)
    st = load_state()
    if st.get("preset") == "5":
        st["preset"] = DEFAULT_PRESET
        # Alinear valores al Extreme nuevo si el estado aún era el viejo «5».
        ext = PRESETS[DEFAULT_PRESET]
        for key in ("contrast", "gamma", "brightness", "saturation", "tint", "night_light"):
            st[key] = ext[key]
        save_state(st)


def next_auto_preset_name(customs: dict | None = None) -> str:
    customs = customs if customs is not None else load_custom_presets()
    n = 1
    while str(n) in customs or str(n) in PRESETS:
        n += 1
    return str(n)


def merged_presets() -> dict:
    """Builtin + personalizados (los personalizados no pisan ids builtin)."""
    out = {k: dict(v) for k, v in PRESETS.items()}
    for key, val in load_custom_presets().items():
        if key in PRESETS:
            continue
        entry = dict(val)
        entry.setdefault("label", key)
        entry["custom"] = True
        out[key] = entry
    return out


def snapshot_values(
    contrast: float,
    gamma: float,
    brightness: float,
    saturation: float,
    tint: float,
    night_light,
    label: str,
) -> dict:
    return {
        "label": label,
        "contrast": float(contrast),
        "gamma": float(gamma),
        "brightness": float(brightness),
        "saturation": float(saturation),
        "tint": float(tint),
        "night_light": night_light,
        "custom": True,
    }


def save_state(state: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    prev = load_state()
    keep = (
        "persist",
        "apply_on_login",
        "start_on_login",
        "start_minimized",
        "close_to_tray",
        "gammastep_mode",
        "preset",
        "backlight_percent",
        "exp_rgb_r",
        "exp_rgb_g",
        "exp_rgb_b",
        "exp_force_ctm",
        "exp_warmth",
        "exp_shadows",
        "app_version",
        "builtin_presets_fp",
    )
    for key in keep:
        if key not in state and key in prev:
            state[key] = prev[key]
    if "apply_on_login" not in state:
        state["apply_on_login"] = bool(state.get("persist", True))
    state["persist"] = bool(state.get("apply_on_login", True))
    if state.get("apply_on_login") and "backlight_percent" not in state:
        bp = backlight_percent()
        if bp is not None:
            state["backlight_percent"] = round(bp, 1)
    STATE_FILE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def load_state() -> dict:
    d = dict(PRESETS[DEFAULT_PRESET])
    base = {
        "contrast": d["contrast"],
        "gamma": d["gamma"],
        "brightness": d["brightness"],
        "saturation": d["saturation"],
        "tint": d["tint"],
        "night_light": d["night_light"],
        "persist": True,
        "apply_on_login": True,
        "start_on_login": True,
        "start_minimized": True,
        "close_to_tray": True,
        "gammastep_mode": DEFAULT_GAMMASTEP_MODE,
        "preset": DEFAULT_PRESET,
        "exp_rgb_r": 1.0,
        "exp_rgb_g": 1.0,
        "exp_rgb_b": 1.0,
        "exp_force_ctm": False,
        "exp_warmth": 0.0,
        "exp_shadows": 0.0,
    }
    stored: dict = {}
    if STATE_FILE.is_file():
        try:
            raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                stored = raw
                base.update(raw)
        except json.JSONDecodeError:
            pass
    if "apply_on_login" not in stored:
        base["apply_on_login"] = bool(base.get("persist", True))
    defaults = {
        "contrast": d["contrast"],
        "gamma": d["gamma"],
        "brightness": d["brightness"],
        "saturation": d["saturation"],
        "tint": d["tint"],
        "exp_rgb_r": 1.0,
        "exp_rgb_g": 1.0,
        "exp_rgb_b": 1.0,
        "exp_warmth": 0.0,
        "exp_shadows": 0.0,
    }
    for key, default in defaults.items():
        base[key] = _as_float(base.get(key), default)
    base["gamma"] = clamp_gamma(base["gamma"])
    base["contrast"] = max(0.0, min(3.0, base["contrast"]))
    for flag, default in (
        ("persist", True),
        ("apply_on_login", True),
        ("start_on_login", True),
        ("start_minimized", True),
        ("close_to_tray", True),
        ("exp_force_ctm", False),
    ):
        base[flag] = _as_bool(base.get(flag), default)
    if not isinstance(base.get("preset"), str):
        base["preset"] = DEFAULT_PRESET
    nl = base.get("night_light")
    if nl is not None and not isinstance(nl, (bool, int, float)):
        base["night_light"] = d.get("night_light")
    base["persist"] = bool(base.get("apply_on_login", True))
    base["gammastep_mode"] = normalize_gammastep_mode(base.get("gammastep_mode"))
    return base


def apply(
    contrast: float = 1.0,
    gamma: float = 1.0,
    brightness: float = 0.0,
    saturation: float = 1.0,
    tint: float = 0.0,
    night_light=None,
    preset: str | None = None,
    persist: bool | None = None,
    rgb_gain: tuple[float, float, float] | None = None,
    force_ctm: bool | None = None,
    warmth: float | None = None,
    shadows: float | None = None,
    crtc: int | None = None,
    output: int | None = None,
    save: bool = True,
) -> int:
    """Aplica LUT (y CTM si hay). Devuelve cuántos CRTC recibieron SetCrtcGamma."""
    contrast = _as_float(contrast, 1.0)
    gamma = clamp_gamma(gamma)
    brightness = _as_float(brightness, 0.0)
    saturation = _as_float(saturation, 1.0)
    tint = _as_float(tint, 0.0)
    mode = normalize_gammastep_mode(load_state().get("gammastep_mode"))
    if save:
        enforce_gammastep_policy(mode)
    compose_together = mode == "together" and gammastep_running()
    if compose_together:
        # La temperatura la deja Gammastep; no pisar con luz nocturna / calidez.
        night_light = None
        warmth = 0.0

    iface = mutter()
    _ser, crtcs, outputs, *_rest = iface.GetResources()
    crtc_indices = (
        [crtc] if crtc is not None else active_crtc_indices(crtcs)
    )
    if not crtc_indices:
        raise RuntimeError(t("err_no_crtcs"))

    size = None
    for idx in crtc_indices:
        try:
            ser = serial_of(iface)
            red, _green, _blue = iface.GetCrtcGamma(
                dbus.UInt32(ser), dbus.UInt32(idx)
            )
            size = len(red)
            break
        except Exception:
            continue
    if size is None:
        raise RuntimeError(t("err_gamma_read"))

    warm = 0.0 if warmth is None else float(warmth)
    shad = 0.0 if shadows is None else float(shadows)
    lut_r, lut_g, lut_b = make_rgb_luts(
        size,
        contrast,
        gamma,
        brightness,
        saturation,
        tint,
        rgb_gain=rgb_gain,
        warmth=warm,
        shadows=shad,
    )
    applied = 0
    last_err: Exception | None = None
    for idx in crtc_indices:
        try:
            ser = serial_of(iface)
            use_r, use_g, use_b = lut_r, lut_g, lut_b
            if compose_together:
                cur_r, cur_g, cur_b = iface.GetCrtcGamma(
                    dbus.UInt32(ser), dbus.UInt32(idx)
                )
                written = _TOGETHER_CACHE["written"].get(idx)
                cached_base = _TOGETHER_CACHE["base"].get(idx)
                if written and cached_base and gamma_ramps_close(cur_r, written[0]):
                    # La pantalla sigue mostrando nuestra LUT compuesta: no
                    # volver a usarla como base (eso acumulaba el tinte).
                    base = cached_base
                else:
                    # Gammastep reescribió la rampa, o es la primera composición.
                    base = (cur_r, cur_g, cur_b)
                    _TOGETHER_CACHE["base"][idx] = base
                use_r = compose_lut_onto_base(base[0], lut_r)
                use_g = compose_lut_onto_base(base[1], lut_g)
                use_b = compose_lut_onto_base(base[2], lut_b)
                _TOGETHER_CACHE["written"][idx] = (use_r, use_g, use_b)
            else:
                _TOGETHER_CACHE["written"][idx] = (use_r, use_g, use_b)
            iface.SetCrtcGamma(
                dbus.UInt32(ser), dbus.UInt32(idx), use_r, use_g, use_b
            )
            applied += 1
        except Exception as exc:
            last_err = exc
            continue

    if applied == 0:
        detail = f": {last_err}" if last_err else ""
        raise RuntimeError(tf("err_gamma_apply", detail=detail))

    # CTM real solo si el driver lo expone (este eDP Intel no lo hace en Wayland).
    matrix = saturation_ctm(saturation)
    out_indices = [output] if output is not None else list(range(len(outputs)))
    for idx in out_indices:
        try:
            out = outputs[idx]
            props = out[7] if len(out) > 7 else {}
            if not force_ctm and not bool(props.get("supports-color-transform", False)):
                continue
            ser = serial_of(iface)
            iface.SetOutputCTM(
                dbus.UInt32(ser), dbus.UInt32(idx), matrix
            )
        except Exception:
            continue

    if night_light is not None:
        set_night_light(night_light)

    if not save:
        return applied

    state = {
        "contrast": contrast,
        "gamma": gamma,
        "brightness": brightness,
        "saturation": saturation,
        "tint": tint,
        "night_light": night_light,
        "preset": preset,
    }
    if persist is not None:
        state["persist"] = persist
        state["apply_on_login"] = persist
    if rgb_gain is not None:
        state["exp_rgb_r"] = float(rgb_gain[0])
        state["exp_rgb_g"] = float(rgb_gain[1])
        state["exp_rgb_b"] = float(rgb_gain[2])
    if force_ctm is not None:
        state["exp_force_ctm"] = bool(force_ctm)
    if warmth is not None:
        state["exp_warmth"] = float(warmth)
    if shadows is not None:
        state["exp_shadows"] = float(shadows)
    save_state(state)
    ensure_session_hooks(load_state())
    return applied


def apply_identity_gamma() -> int:
    """LUT lineal temporal (diagnóstico). No guarda estado."""
    iface = mutter()
    _ser, crtcs, _outputs, *_rest = iface.GetResources()
    idxs = active_crtc_indices(crtcs)
    if not idxs:
        raise RuntimeError(t("err_no_active_crtcs"))
    size = None
    for idx in idxs:
        try:
            ser = serial_of(iface)
            red, _g, _b = iface.GetCrtcGamma(dbus.UInt32(ser), dbus.UInt32(idx))
            size = len(red)
            break
        except Exception:
            continue
    if not size:
        raise RuntimeError(t("err_lut_size"))
    denom = max(size - 1, 1)
    linear = dbus.Array(
        [dbus.UInt16(int(round(i * 65535.0 / denom))) for i in range(size)],
        signature="q",
    )
    applied = 0
    for idx in idxs:
        try:
            ser = serial_of(iface)
            iface.SetCrtcGamma(
                dbus.UInt32(ser), dbus.UInt32(idx), linear, linear, linear
            )
            applied += 1
        except Exception:
            continue
    if applied == 0:
        raise RuntimeError(t("err_identity"))
    return applied


def _write_autostart_desktop(
    path: Path, *, name: str, comment: str, exec_line: str, delay: int
) -> None:
    AUTOSTART_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""[Desktop Entry]
Type=Application
Name={name}
Comment={comment}
Exec={exec_line}
Icon=preferences-color
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay={delay}
StartupNotify=false
Categories=Settings;
""",
        encoding="utf-8",
    )


def ensure_autostart(enabled: bool) -> None:
    """Compat: solo la opción «aplicar configuración al inicio»."""
    st = load_state()
    st["apply_on_login"] = bool(enabled)
    st["persist"] = bool(enabled)
    save_state(st)
    ensure_session_hooks(load_state())


def ensure_session_hooks(st: dict | None = None) -> None:
    """Dos .desktop separados: restaurar LUT vs abrir el programa."""
    st = st if st is not None else load_state()
    apply_on = bool(st.get("apply_on_login", st.get("persist", True)))
    start_on = bool(st.get("start_on_login", True))
    minimized = bool(st.get("start_minimized", True))
    wrapper = resolve_wrapper()

    if apply_on:
        _write_autostart_desktop(
            AUTOSTART_RESTORE,
            name=t("autostart_restore_name"),
            comment=t("autostart_restore_comment"),
            exec_line=desktop_exec_line(wrapper, "restore"),
            delay=4,
        )
    elif AUTOSTART_RESTORE.is_file():
        AUTOSTART_RESTORE.unlink()

    if start_on:
        ui_cmd = (
            desktop_exec_line(wrapper, "ui", "--minimized")
            if minimized
            else desktop_exec_line(wrapper, "ui")
        )
        _write_autostart_desktop(
            AUTOSTART_APP,
            name=t("autostart_app_name"),
            comment=t("autostart_app_comment"),
            exec_line=ui_cmd,
            delay=6,
        )
    elif AUTOSTART_APP.is_file():
        AUTOSTART_APP.unlink()


def wait_for_mutter(timeout: float = 45.0) -> bool:
    """Espera D-Bus Mutter y al menos un CRTC con gamma legible."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            iface = mutter()
            serial_of(iface)
            if crtc_gamma_readable(iface):
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def _apply_saved_state(st: dict, *, save: bool) -> int:
    return apply(
        contrast=float(st.get("contrast", 1.0)),
        gamma=float(st.get("gamma", 1.0)),
        brightness=float(st.get("brightness", 0.0)),
        saturation=float(st.get("saturation", 1.0)),
        tint=float(st.get("tint", 0.0)),
        night_light=st.get("night_light", None),
        preset=st.get("preset"),
        persist=st.get("apply_on_login", True) if save else None,
        rgb_gain=(
            float(st.get("exp_rgb_r", 1.0)),
            float(st.get("exp_rgb_g", 1.0)),
            float(st.get("exp_rgb_b", 1.0)),
        ),
        force_ctm=bool(st.get("exp_force_ctm", False)),
        warmth=float(st.get("exp_warmth", 0.0)),
        shadows=float(st.get("exp_shadows", 0.0)),
        save=save,
    )


def cmd_restore() -> int:
    """Reaplica LUT al login con reintentos y pasadas diferidas."""
    st = load_state()
    if not st.get("apply_on_login", st.get("persist", True)):
        msg = t("restore_disabled")
        print(msg)
        append_restore_log(True, msg)
        return 0

    if not wait_for_mutter(timeout=45.0):
        msg = t("mutter_unavailable")
        print(msg, file=sys.stderr)
        append_restore_log(False, msg)
        return 1

    mode = enforce_gammastep_policy(st.get("gammastep_mode"))
    # Espera corta: el compositor termina de armar el CRTC.
    time.sleep(1.0)
    if mode == "together" and gammastep_running():
        # Dejar que Gammastep escriba temperatura antes de componer.
        time.sleep(2.0)

    applied = 0
    last_exc: Exception | None = None
    deadline = time.time() + 50.0
    while time.time() < deadline:
        try:
            applied = _apply_saved_state(st, save=True)
            if applied > 0:
                break
        except Exception as exc:
            last_exc = exc
            print(tf("restore_retry", exc=exc), file=sys.stderr)
            time.sleep(1.5)
    else:
        msg = tf("restore_failed", exc=last_exc)
        print(msg, file=sys.stderr)
        append_restore_log(False, msg)
        return 1

    bp = st.get("backlight_percent")
    if bp is not None:
        try:
            target = clamp_backlight_percent(float(bp))
            set_backlight_percent(target)
            live = backlight_percent()
            if live is not None and not _backlight_matches(live, target):
                set_backlight_percent(target)
        except Exception as exc:
            print(tf("bl_warn", exc=exc), file=sys.stderr)

    summary = (
        f"preset={st.get('preset')} contraste={st.get('contrast')} "
        f"sat={st.get('saturation')} crtcs={applied}"
    )
    print(tf("restored", summary=summary))
    append_restore_log(True, summary)

    # Pasadas diferidas absolutas: gsd-color / gammastep pueden pisar el LUT.
    t0 = time.time()
    for target in (8.0, 20.0):
        wait = target - (time.time() - t0)
        if wait > 0:
            time.sleep(wait)
        try:
            n = _apply_saved_state(st, save=False)
            print(tf("reapply_later", t=target, n=n), file=sys.stderr)
            append_restore_log(True, f"reapply +{target:.0f}s crtcs={n}")
        except Exception as exc:
            print(tf("reapply_fail", t=target, exc=exc), file=sys.stderr)
            append_restore_log(False, f"reapply +{target:.0f}s {exc}")

    return 0


def _desktop_exec_line(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("Exec="):
                return line[5:].strip()
    except OSError:
        return None
    return None


def cmd_status() -> int:
    st = load_state()
    wrapper = resolve_wrapper()
    yn = lambda flag: t("yes") if flag else t("no")
    print(
        tf(
            "status_line1",
            c=st.get("contrast"),
            g=st.get("gamma"),
            b=st.get("brightness"),
            s=st.get("saturation"),
            t=st.get("tint", 0.0),
            nl=st.get("night_light"),
        )
    )
    print(
        tf(
            "status_line2",
            p=st.get("preset"),
            apply=st.get("apply_on_login", st.get("persist", True)),
            start=st.get("start_on_login", True),
            min=st.get("start_minimized", True),
            tray=st.get("close_to_tray", True),
            gs=normalize_gammastep_mode(st.get("gammastep_mode")),
        )
    )
    print(
        tf(
            "status_gs",
            inst=yn(gammastep_installed()),
            run=yn(gammastep_running()),
            auto=yn(autostart_entry_enabled(GAMMASTEP_AUTOSTART)),
        )
    )
    print(tf("status_wrapper", path=wrapper, exists=yn(wrapper.is_file())))
    rest_exec = _desktop_exec_line(AUTOSTART_RESTORE)
    app_exec = _desktop_exec_line(AUTOSTART_APP)
    print(
        tf("status_restore", on=yn(AUTOSTART_RESTORE.is_file()), path=AUTOSTART_RESTORE)
        + (f" Exec={rest_exec}" if rest_exec else "")
    )
    print(
        tf("status_app", on=yn(AUTOSTART_APP.is_file()), path=AUTOSTART_APP)
        + (f" Exec={app_exec}" if app_exec else "")
    )
    print(tf("status_state", path=STATE_FILE))
    last = read_last_restore_log()
    print(tf("last_restore_cli", last=last or t("no_log")))
    comps = list_color_competitors()
    if comps:
        print(tf("competitors", names=", ".join(comps)))
    try:
        out = subprocess.check_output(
            [
                "gsettings",
                "get",
                "org.gnome.settings-daemon.plugins.color",
                "night-light-enabled",
            ],
            text=True,
        ).strip()
        temp = subprocess.check_output(
            [
                "gsettings",
                "get",
                "org.gnome.settings-daemon.plugins.color",
                "night-light-temperature",
            ],
            text=True,
        ).strip()
        print(tf("gnome_night", en=out, temp=temp))
    except Exception:
        pass
    bp = backlight_percent()
    if bp is not None:
        print(tf("backlight", bp=bp))
        if st.get("backlight_percent") is not None:
            print(tf("backlight_saved", bp=st["backlight_percent"]))
    for key, meta in TOOLS.items():
        bin_name = meta["bin"]
        fb = meta.get("fallback")
        ok = shutil.which(bin_name) or (fb and shutil.which(fb))
        print(tf("tool_line", key=key, ok="OK" if ok else t("missing"), bin=bin_name))
    return 0


def cmd_doctor() -> int:
    """Diagnóstico de sesión Mutter, hooks y posibles conflictos."""
    issues = 0
    wrapper = resolve_wrapper()
    print(tf("doctor_version", v=__version__))
    print(tf("doctor_wrapper", path=wrapper))
    if not wrapper.is_file():
        print(t("doctor_wrapper_missing"))
        issues += 1
    elif not os.access(wrapper, os.X_OK):
        print(t("doctor_wrapper_exec"))
        issues += 1
    else:
        print(t("ok"))

    tray = choose_tray_backend()
    codename, _ver = ubuntu_series_info()
    desktop = ",".join(sorted(desktop_session_tokens())) or "?"
    if tray is None:
        print(t("tray_none"))
        issues += 1
    else:
        print(
            tf(
                "tray_backend",
                ns=tray["namespace"],
                ver=tray["version"],
                kind=tray["kind"],
                ubuntu=codename or "?",
                desktop=desktop,
            )
        )
        if not tray["dbusmenu"] and not tray_host_prefers_gio_menu():
            print(t("tray_dbusmenu"))
            issues += 1

    print(tf("state_ok", path=STATE_FILE, ok="OK" if STATE_FILE.is_file() else t("missing_state")))
    st = load_state()
    apply_on = bool(st.get("apply_on_login", st.get("persist", True)))
    start_on = bool(st.get("start_on_login", True))
    print(tf("apply_start", apply=apply_on, start=start_on))

    try:
        iface = mutter()
        serial_of(iface)
        print(t("mutter_ok"))
        if crtc_gamma_readable(iface):
            print(t("gamma_ok"))
        else:
            print(t("gamma_bad"))
            issues += 1
    except Exception as exc:
        print(tf("mutter_err", exc=exc))
        issues += 1

    for label, path, wanted in (
        ("restore", AUTOSTART_RESTORE, apply_on),
        ("app", AUTOSTART_APP, start_on),
    ):
        exists = path.is_file()
        exec_line = _desktop_exec_line(path)
        print(
            tf(
                "autostart_present",
                label=label,
                state=t("present") if exists else t("absent"),
                path=path,
            )
        )
        if wanted and not exists:
            print(t("autostart_missing"))
            issues += 1
        elif not wanted and exists:
            print(t("autostart_stale"))
        if exists and exec_line:
            print(f"  Exec={exec_line}")
            # El Exec debería apuntar al wrapper actual o a un display-contrast en PATH.
            if "display-contrast" not in exec_line:
                print(t("exec_bad"))
                issues += 1
            elif wrapper.is_file() and str(wrapper) not in exec_line:
                # Puede ser otro path válido (p. ej. /usr/bin vs ~/.local/bin)
                first = exec_line.split()[0] if exec_line else ""
                if first and not Path(first).is_file() and not shutil.which(first):
                    print(tf("exec_unresolved", first=first))
                    issues += 1
                else:
                    print(t("exec_mismatch"))

    last = read_last_restore_log()
    print(tf("last_restore_cli", last=last or t("no_log")))
    if last:
        parts = last.split(None, 2)
        if len(parts) >= 2 and parts[1] == "FAIL":
            print(t("restore_fail"))
            issues += 1

    yn = lambda flag: t("yes") if flag else t("no")
    mode = normalize_gammastep_mode(load_state().get("gammastep_mode"))
    print(
        tf(
            "gs_doctor",
            mode=mode,
            inst=yn(gammastep_installed()),
            run=yn(gammastep_running()),
            auto=yn(autostart_entry_enabled(GAMMASTEP_AUTOSTART)),
        )
    )
    comps = list_color_competitors()
    if comps and mode == "together":
        print(tf("together_warn", names=", ".join(comps)))
    elif comps:
        print(tf("lut_warn", names=", ".join(comps)))
        issues += 1
    else:
        print(t("no_competitors"))

    session = os.environ.get("XDG_SESSION_TYPE", "?")
    wayland = os.environ.get("WAYLAND_DISPLAY", "")
    print(tf("session", type=session, wl=wayland or t("empty")))
    if session == "wayland" or wayland:
        print(t("wayland_ok"))
    else:
        print(t("wayland_warn"))

    if issues:
        print(tf("doctor_issues", n=issues))
        return 1
    print(t("doctor_ok"))
    return 0


def cmd_preset(name: str) -> int:
    all_p = merged_presets()
    if name not in all_p:
        print(tf("unknown_preset", name=name), file=sys.stderr)
        print(tf("available", names=", ".join(all_p)), file=sys.stderr)
        return 1
    p = all_p[name]
    st = load_state()
    apply(
        contrast=p["contrast"],
        gamma=p["gamma"],
        brightness=p["brightness"],
        saturation=p["saturation"],
        tint=float(p.get("tint", 0.0)),
        night_light=p["night_light"],
        preset=name,
        persist=True,
        rgb_gain=(
            float(st.get("exp_rgb_r", 1.0)),
            float(st.get("exp_rgb_g", 1.0)),
            float(st.get("exp_rgb_b", 1.0)),
        ),
        force_ctm=bool(st.get("exp_force_ctm", False)),
        warmth=float(st.get("exp_warmth", 0.0)),
        shadows=float(st.get("exp_shadows", 0.0)),
    )
    print(tf("preset_applied", label=preset_label(name, p), name=name))
    print(t("preset_login"))
    return 0


def cmd_bright(spec: str) -> int:
    """spec: 40% | +5 | -5 | get  (porcentaje; +/- relativo)"""
    if spec in ("get", "status", "?"):
        bp = backlight_percent()
        print(f"{bp:.0f}%" if bp is not None else t("unknown"))
        return 0 if bp is not None else 1
    try:
        if spec.endswith("%"):
            spec = spec[:-1]
        if spec.startswith("+"):
            if bump_backlight(float(spec[1:])) is None:
                print(t("bl_read_fail"), file=sys.stderr)
                return 1
        elif spec.startswith("-"):
            if bump_backlight(-float(spec[1:])) is None:
                print(t("bl_read_fail"), file=sys.stderr)
                return 1
        elif spec.endswith("-") and spec[:-1].replace(".", "", 1).isdigit():
            # compat brightnessctl "10%-"
            if bump_backlight(-float(spec[:-1])) is None:
                print(t("bl_read_fail"), file=sys.stderr)
                return 1
        else:
            set_backlight_percent(float(spec))
    except Exception as exc:
        print(tf("bl_error", exc=exc), file=sys.stderr)
        return 1
    bp = backlight_percent()
    st = load_state()
    if bp is not None:
        st["backlight_percent"] = round(bp, 1)
        save_state(st)
        print(tf("bl_saved", bp=bp))
        return 0
    print(t("bl_unread"), file=sys.stderr)
    return 1


def cmd_preset_save(name: str | None) -> int:
    customs = load_custom_presets()
    raw = (name or "").strip()
    if not raw:
        raw = next_auto_preset_name(customs)
    if raw in PRESETS:
        print(
            tf("system_name", name=raw),
            file=sys.stderr,
        )
        return 1
    st = load_state()
    customs[raw] = snapshot_values(
        contrast=float(st.get("contrast", 1.0)),
        gamma=float(st.get("gamma", 1.0)),
        brightness=float(st.get("brightness", 0.0)),
        saturation=float(st.get("saturation", 1.0)),
        tint=float(st.get("tint", 0.0)),
        night_light=st.get("night_light", False),
        label=raw,
    )
    save_custom_presets(customs)
    st["preset"] = raw
    save_state(st)
    print(tf("custom_saved", name=raw))
    return 0


def cmd_preset_delete(name: str) -> int:
    customs = load_custom_presets()
    if name not in customs:
        print(tf("custom_missing", name=name), file=sys.stderr)
        return 1
    del customs[name]
    save_custom_presets(customs)
    print(tf("deleted", name=name))
    return 0


def cmd_tools(name: str | None) -> int:
    if name is None or name == "list":
        for key, meta in TOOLS.items():
            bin_name = meta["bin"]
            fb = meta.get("fallback")
            path = shutil.which(bin_name) or (fb and shutil.which(fb))
            print(f"  {key:12}  {tool_label(key, meta)}  [{path or t('not_installed')}]")
        print(t("bright_help"))
        return 0
    if name not in TOOLS:
        print(tf("unknown_tool", name=name), file=sys.stderr)
        return 1
    meta = TOOLS[name]
    bin_path = shutil.which(meta["bin"])
    if not bin_path and meta.get("fallback"):
        bin_path = shutil.which(meta["fallback"])
    if not bin_path:
        print(tf("not_found", bin=meta["bin"]), file=sys.stderr)
        return 1
    subprocess.Popen([bin_path, *meta.get("args", [])], start_new_session=True)
    print(tf("launched", path=bin_path))
    return 0


def cmd_persist(enabled: bool) -> int:
    st = load_state()
    st["apply_on_login"] = enabled
    st["persist"] = enabled
    save_state(st)
    ensure_session_hooks(st)
    print(tf("persist_state", state=t("enabled") if enabled else t("disabled")))
    return 0


def apply_from_dict(st: dict, *, save: bool, preset: str | None = None) -> None:
    apply(
        contrast=float(st.get("contrast", 1.0)),
        gamma=float(st.get("gamma", 1.0)),
        brightness=float(st.get("brightness", 0.0)),
        saturation=float(st.get("saturation", 1.0)),
        tint=float(st.get("tint", 0.0)),
        night_light=st.get("night_light", None),
        preset=preset if preset is not None else st.get("preset"),
        persist=bool(st.get("apply_on_login", st.get("persist", True))) if save else None,
        rgb_gain=(
            float(st.get("exp_rgb_r", 1.0)),
            float(st.get("exp_rgb_g", 1.0)),
            float(st.get("exp_rgb_b", 1.0)),
        ),
        force_ctm=bool(st.get("exp_force_ctm", False)),
        warmth=float(st.get("exp_warmth", 0.0)),
        shadows=float(st.get("exp_shadows", 0.0)),
        save=save,
    )


def rgb_gain_from_values(r: float, g: float, b: float) -> tuple[float, float, float]:
    return (float(r), float(g), float(b))


def list_display_connectors() -> list[dict]:
    """Modos y frecuencia actual por conector (Mutter GetCurrentState)."""
    iface = mutter()
    _serial, monitors, logical, _props = iface.GetCurrentState()
    current_scale = {}
    for lm in logical:
        scale = float(lm[2])
        for spec in lm[5]:
            current_scale[str(spec[0])] = scale
    out = []
    for mon in monitors:
        spec = mon[0]
        connector = str(spec[0])
        props = mon[2] if len(mon) > 2 else {}
        modes = []
        current_id = None
        for mode in mon[1]:
            mid = str(mode[0])
            width = int(mode[1])
            height = int(mode[2])
            refresh = float(mode[3])
            extra = mode[6] if len(mode) > 6 and isinstance(mode[6], dict) else {}
            is_current = bool(extra.get("is-current"))
            if is_current:
                current_id = mid
            modes.append(
                {
                    "id": mid,
                    "width": width,
                    "height": height,
                    "refresh": refresh,
                    "current": is_current,
                    "preferred": bool(extra.get("is-preferred")),
                }
            )
        color_modes = []
        raw_cm = props.get("supported-color-modes")
        if raw_cm:
            color_modes = [int(x) for x in raw_cm]
        out.append(
            {
                "connector": connector,
                "name": str(props.get("display-name", connector)),
                "modes": modes,
                "current_id": current_id,
                "scale": current_scale.get(connector, 1.0),
                "color_mode": int(props.get("color-mode", 0)),
                "color_modes": color_modes,
            }
        )
    return out


def apply_connector_mode(
    connector: str,
    mode_id: str,
    *,
    scale: float | None = None,
    color_mode: int | None = None,
    persistent: bool = False,
) -> None:
    """Cambia modo/frecuencia (experimental). method 1 = temporal, 2 = persistente."""
    iface = mutter()
    serial, monitors, logical, _props = iface.GetCurrentState()
    mode_by_connector = {}
    for mon in monitors:
        conn = str(mon[0][0])
        cur = None
        for mode in mon[1]:
            extra = mode[6] if len(mode) > 6 and isinstance(mode[6], dict) else {}
            if extra.get("is-current"):
                cur = str(mode[0])
                break
        mode_by_connector[conn] = cur

    packed = dbus.Array([], signature="(iiduba(ssa{sv}))")
    for lm in logical:
        x, y, sc, transform, primary, mons, _lm_props = (
            int(lm[0]),
            int(lm[1]),
            float(lm[2]),
            int(lm[3]),
            bool(lm[4]),
            lm[5],
            lm[6] if len(lm) > 6 else {},
        )
        inner = dbus.Array([], signature="(ssa{sv})")
        used_scale = float(scale) if scale is not None else sc
        for spec in mons:
            conn = str(spec[0])
            use_id = mode_id if conn == connector else mode_by_connector.get(conn)
            if not use_id:
                continue
            extra: dict = {}
            if color_mode is not None and conn == connector:
                extra["color-mode"] = dbus.UInt32(int(color_mode), variant_level=1)
            inner.append((conn, str(use_id), extra))
        packed.append(
            (
                dbus.Int32(x),
                dbus.Int32(y),
                dbus.Double(used_scale),
                dbus.UInt32(transform),
                dbus.Boolean(primary),
                inner,
            )
        )
    method = 2 if persistent else 1
    iface.ApplyMonitorsConfig(
        dbus.UInt32(serial), dbus.UInt32(method), packed, dbus.Dictionary({}, signature="sv")
    )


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


# Catálogo de backends de bandeja. kind=gtk3 usa Gtk.Menu + dbusmenu;
# kind=glib usa Gio.Menu (aún no lo consume GNOME/ubuntu-appindicators).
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


def cmd_ui(start_minimized: bool = False) -> int:
    """Dialogo GTK: presets + deslizadores custom; vista previa en vivo."""
    if not acquire_ui_lock():
        # Un arranque manual reabre la ventana; el autostart minimizado no.
        if not start_minimized:
            request_ui_show()
        return 0

    if os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("GDK_BACKEND"):
        os.environ["GDK_BACKEND"] = "wayland"
    _sanitize_gtk_modules_for_wayland()

    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk, GLib, Gdk
    except Exception as exc:
        print(tf("gtk_missing", exc=exc), file=sys.stderr)
        return 1

    GLib.set_prgname("display-contrast")
    Gdk.set_program_class("display-contrast")

    migrate_retired_custom_presets()
    refresh_builtin_presets()
    enforce_gammastep_policy()
    first_run = not STATE_FILE.is_file()
    snapshot = dict(load_state())
    if first_run:
        # Primera apertura: persistir defaults y autostart antes de mostrar.
        save_state(snapshot)
        refresh_builtin_presets()
        snapshot = dict(load_state())
    ensure_session_hooks(snapshot)
    # Autostart usa --minimized. En la primera apertura manual también
    # respetar «iniciar minimizado» si el default/estado lo pide.
    hide_on_start = bool(start_minimized) or (
        first_run and bool(snapshot.get("start_minimized", True))
    )
    snap_backlight = backlight_percent()
    all_p = merged_presets()

    # Siempre inicializar desde el estado guardado (no pisar con DEFAULT_PRESET).
    saved_preset = snapshot.get("preset")
    init_name = saved_preset if saved_preset in all_p else "custom"
    dflt = PRESETS[DEFAULT_PRESET]
    init_vals = {
        "name": init_name,
        "contrast": float(snapshot.get("contrast", dflt["contrast"])),
        "gamma": float(snapshot.get("gamma", dflt["gamma"])),
        "brightness": float(snapshot.get("brightness", dflt["brightness"])),
        "saturation": float(snapshot.get("saturation", dflt["saturation"])),
        "tint": float(snapshot.get("tint", dflt["tint"])),
        "night_light": snapshot.get("night_light", dflt["night_light"]),
    }

    state = {
        "name": init_vals["name"],
        "contrast": float(init_vals["contrast"]),
        "gamma": float(init_vals["gamma"]),
        "brightness": float(init_vals["brightness"]),
        "saturation": float(init_vals["saturation"]),
        "tint": float(init_vals.get("tint", 0.0)),
        "night_light": init_vals.get("night_light", False),
        "rgb_r": float(snapshot.get("exp_rgb_r", 1.0)),
        "rgb_g": float(snapshot.get("exp_rgb_g", 1.0)),
        "rgb_b": float(snapshot.get("exp_rgb_b", 1.0)),
        "force_ctm": bool(snapshot.get("exp_force_ctm", False)),
        "warmth": float(snapshot.get("exp_warmth", 0.0)),
        "shadows": float(snapshot.get("exp_shadows", 0.0)),
        "busy": False,
        "preview_pending": False,
        "syncing": False,
        "sync_gen": 0,
        "preview_id": 0,
    }

    DIALOG_WIDTH = 540
    DIALOG_HEIGHT = 700

    def active_monitor():
        display = Gdk.Display.get_default()
        if display is None or display.get_n_monitors() < 1:
            return None, None
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        gdk_win = win.get_window() if win.get_realized() else None
        if gdk_win is not None:
            monitor = display.get_monitor_at_window(gdk_win) or monitor
        return display, monitor

    def monitor_workarea() -> tuple[int, int, int, int]:
        """x, y, ancho y alto del área usable (sin panel)."""
        _display, monitor = active_monitor()
        if monitor is None:
            return 0, 0, 1366, 768
        work = monitor.get_workarea()
        return int(work.x), int(work.y), int(work.width), int(work.height)

    win = Gtk.Window(title="Contraste y color")
    win.set_resizable(True)
    win.set_border_width(12)
    win.set_type_hint(Gdk.WindowTypeHint.DIALOG)
    _wx, _wy, wa_w, wa_h = monitor_workarea()
    # Ancho anterior fijo. Alto 700 si entra; si no, el área de trabajo menos título.
    dialog_w = DIALOG_WIDTH if wa_w >= DIALOG_WIDTH + 24 else max(360, wa_w - 24)
    dialog_h = min(DIALOG_HEIGHT, max(420, wa_h - 64))
    win.set_default_size(dialog_w, dialog_h)
    win.set_position(Gtk.WindowPosition.CENTER)

    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    win.add(root)

    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    author_link = Gtk.LinkButton.new_with_label(AUTHOR_GITHUB, AUTHOR_NAME)
    author_link.set_relief(Gtk.ReliefStyle.NONE)
    author_link.set_tooltip_text(AUTHOR_GITHUB)
    ver_lab = Gtk.Label(label=f"v{__version__}")
    ver_lab.set_xalign(0)
    ver_lab.get_style_context().add_class("dim-label")
    header.pack_start(author_link, False, False, 0)
    header.pack_start(ver_lab, False, False, 0)
    root.pack_start(header, False, False, 0)

    notebook = Gtk.Notebook()
    notebook.set_scrollable(True)
    root.pack_start(notebook, True, True, 0)

    def make_tab_scroll() -> tuple:
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_min_content_height(120)
        try:
            sc.set_propagate_natural_height(False)
        except AttributeError:
            pass
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_border_width(8)
        sc.add(box)
        return sc, box

    body_scroll, body = make_tab_scroll()
    notebook.append_page(body_scroll, Gtk.Label(label=t("tab_adjust")))

    intro = Gtk.Label(label=t("intro"))
    intro.set_line_wrap(True)
    intro.set_xalign(0)
    body.pack_start(intro, False, False, 0)

    status = Gtk.Label(label="")
    status.set_xalign(0)
    body.pack_start(status, False, False, 0)

    def update_status() -> None:
        bp = backlight_percent()
        bl = f"{bp:.0f}%" if bp is not None else "?"
        label = (
            preset_label(state["name"], all_p[state["name"]])
            if state["name"] in all_p
            else t("custom_preset")
        )
        status.set_markup(
            tf(
                "preview_line",
                preview=t("preview"),
                label=label,
                c=state["contrast"],
                s=state["saturation"],
                t=state["tint"],
                g=state["gamma"],
                b=state["brightness"],
                bl=bl,
            )
        )

    def apply_preview() -> None:
        # Si ya hay un apply en curso, marcar pendiente y reintentar al terminar
        # (cambios rápidos de preset no deben perderse).
        if state["busy"]:
            state["preview_pending"] = True
            return
        state["busy"] = True
        try:
            while True:
                state["preview_pending"] = False
                try:
                    apply(
                        contrast=state["contrast"],
                        gamma=state["gamma"],
                        brightness=state["brightness"],
                        saturation=state["saturation"],
                        tint=state["tint"],
                        night_light=state["night_light"],
                        preset=state["name"] if state["name"] in all_p else None,
                        rgb_gain=(state["rgb_r"], state["rgb_g"], state["rgb_b"]),
                        force_ctm=state["force_ctm"],
                        warmth=state["warmth"],
                        shadows=state["shadows"],
                        save=False,
                    )
                    update_status()
                except Exception as exc:
                    status.set_markup(
                        f"<b>Vista previa:</b> error al aplicar LUT\n{exc}"
                    )
                if not state["preview_pending"]:
                    break
        finally:
            state["busy"] = False
            if state["preview_pending"]:
                schedule_preview()

    save_notice_holder: dict = {"label": None}

    def clear_save_notice() -> None:
        lab = save_notice_holder.get("label")
        if lab is not None:
            lab.set_text("")

    def schedule_preview() -> None:
        clear_save_notice()
        state["preview_id"] += 1
        my_id = state["preview_id"]

        def _run() -> bool:
            if my_id == state["preview_id"]:
                apply_preview()
            return False

        GLib.timeout_add(40, _run)

    # --- Presets ---
    frame = Gtk.Frame(label=t("frame_presets"))
    body.pack_start(frame, False, False, 0)
    preset_outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    preset_outer.set_border_width(8)
    frame.add(preset_outer)

    preset_scroll = Gtk.ScrolledWindow()
    preset_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    preset_h = PRESET_VISIBLE_ROWS * PRESET_ROW_HEIGHT_PX
    preset_scroll.set_min_content_height(preset_h)
    try:
        preset_scroll.set_max_content_height(preset_h)
    except AttributeError:
        pass
    try:
        preset_scroll.set_propagate_natural_height(False)
    except AttributeError:
        pass
    preset_scroll.set_size_request(-1, preset_h)
    radio_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    preset_scroll.add(radio_box)
    preset_outer.pack_start(preset_scroll, False, False, 0)

    radios: dict[str, Gtk.RadioButton] = {}

    def clear_radios() -> None:
        for child in list(radio_box.get_children()):
            radio_box.remove(child)
        radios.clear()

    def on_radio_toggled(button: Gtk.RadioButton, preset_name: str) -> None:
        if state["syncing"] or not button.get_active():
            return
        if preset_name == "custom":
            state["name"] = "custom"
            schedule_preview()
            return
        preview_preset(preset_name)

    def rebuild_radios(active: str | None) -> None:
        nonlocal all_p
        all_p = merged_presets()
        clear_radios()
        rb_custom = Gtk.RadioButton.new_with_label_from_widget(
            None, "Personalizado (deslizadores)"
        )
        radios["custom"] = rb_custom
        radio_box.pack_start(rb_custom, False, False, 0)
        group = rb_custom
        # Builtin primero, luego personalizados
        builtins = [k for k in PRESETS]
        customs = [k for k in all_p if k not in PRESETS]
        for key in builtins + customs:
            meta = all_p[key]
            tag = " ★" if meta.get("custom") else ""
            rb = Gtk.RadioButton.new_with_label_from_widget(
                group, f"{preset_label(key, meta)}{tag}"
            )
            radios[key] = rb
            radio_box.pack_start(rb, False, False, 0)
        for key, rb in radios.items():
            rb.connect("toggled", on_radio_toggled, key)
        state["syncing"] = True
        try:
            target = active if active in radios else "custom"
            radios[target].set_active(True)
        finally:
            state["syncing"] = False
        radio_box.show_all()

    exp_refs: dict = {}

    def sync_exp_from_state() -> None:
        sw = exp_refs.get("nl_switch")
        sc = exp_refs.get("nl_scale")
        if sw is None:
            return
        state["syncing"] = True
        try:
            nl = state["night_light"]
            on = isinstance(nl, int)
            sw.set_active(on)
            if sc is not None:
                sc.set_sensitive(on)
                if on:
                    sc.set_value(float(nl))
        finally:
            state["syncing"] = False

    def preview_preset(name: str) -> None:
        nonlocal all_p
        all_p = merged_presets()
        # Nunca descartar por busy: el apply en curso usa el estado más reciente.
        if name not in all_p:
            return
        p = all_p[name]
        state["name"] = name
        state["contrast"] = float(p["contrast"])
        state["gamma"] = float(p["gamma"])
        state["brightness"] = float(p["brightness"])
        state["saturation"] = float(p["saturation"])
        state["tint"] = float(p.get("tint", 0.0))
        state["night_light"] = p["night_light"]
        set_sliders(
            state["contrast"],
            state["saturation"],
            state["tint"],
            state["gamma"],
            state["brightness"],
        )
        sync_exp_from_state()
        schedule_preview()

    # placeholders filled after set_sliders exists — rebuild after sliders
    # --- Sliders ---
    slider_frame = Gtk.Frame(label=t("frame_manual"))
    body.pack_start(slider_frame, False, False, 0)
    slider_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    slider_box.set_border_width(8)
    slider_frame.add(slider_box)

    scales: dict[str, Gtk.Scale] = {}
    value_labels: dict[str, Gtk.Label] = {}

    def make_slider(
        key: str,
        title: str,
        lo: float,
        hi: float,
        step: float,
        initial: float,
    ) -> None:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lab = Gtk.Label(label=title)
        lab.set_width_chars(14)
        lab.set_xalign(0)
        adj = Gtk.Adjustment(
            value=initial,
            lower=lo,
            upper=hi,
            step_increment=step,
            page_increment=step * 5,
        )
        scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        val_lab = Gtk.Label(label=f"{initial:.2f}")
        val_lab.set_width_chars(5)
        row.pack_start(lab, False, False, 0)
        row.pack_start(scale, True, True, 0)
        row.pack_start(val_lab, False, False, 0)
        slider_box.pack_start(row, False, False, 0)
        scales[key] = scale
        value_labels[key] = val_lab

    make_slider("contrast", t("slider_contrast"), 0.50, 2.00, 0.01, state["contrast"])
    make_slider("saturation", t("slider_vibrance"), 0.00, 2.00, 0.01, state["saturation"])
    make_slider("tint", t("slider_tint"), -1.00, 1.00, 0.01, state["tint"])
    make_slider("gamma", t("slider_gamma"), 0.50, 2.00, 0.01, state["gamma"])
    make_slider("brightness", t("slider_bright"), -0.30, 0.30, 0.01, state["brightness"])

    def set_sliders(
        contrast: float,
        saturation: float,
        tint: float,
        gamma: float,
        brightness: float,
    ) -> None:
        # sync_gen + idle: ignora value-changed diferidos al programar presets.
        state["sync_gen"] += 1
        gen = state["sync_gen"]
        state["syncing"] = True
        try:
            scales["contrast"].set_value(contrast)
            scales["saturation"].set_value(saturation)
            scales["tint"].set_value(tint)
            scales["gamma"].set_value(gamma)
            scales["brightness"].set_value(brightness)
            value_labels["contrast"].set_text(f"{contrast:.2f}")
            value_labels["saturation"].set_text(f"{saturation:.2f}")
            value_labels["tint"].set_text(f"{tint:.2f}")
            value_labels["gamma"].set_text(f"{gamma:.2f}")
            value_labels["brightness"].set_text(f"{brightness:.2f}")
        finally:

            def _end_sync() -> bool:
                if state["sync_gen"] == gen:
                    state["syncing"] = False
                return False

            GLib.idle_add(_end_sync)

    def on_slider_changed(scale: Gtk.Scale, key: str) -> None:
        if state["syncing"]:
            return
        val = round(scale.get_value(), 2)
        # Evitar marcar «custom» por ruido de set_value al cambiar de preset.
        if abs(float(state.get(key, val)) - val) < 1e-9 and state["name"] != "custom":
            value_labels[key].set_text(f"{val:.2f}")
            return
        value_labels[key].set_text(f"{val:.2f}")
        state[key] = val
        state["name"] = "custom"
        if "custom" in radios and not radios["custom"].get_active():
            state["syncing"] = True
            try:
                radios["custom"].set_active(True)
            finally:
                state["syncing"] = False
        schedule_preview()

    for key, scale in scales.items():
        scale.connect("value-changed", on_slider_changed, key)

    rebuild_radios(init_name)

    preset_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    preset_outer.pack_start(preset_btns, False, False, 0)

    def on_save_preset(_btn=None) -> None:
        dialog = Gtk.Dialog(title=t("save_preset_title"), transient_for=win, modal=True)
        dialog.add_buttons(
            t("cancel"), Gtk.ResponseType.CANCEL, t("save"), Gtk.ResponseType.OK
        )
        box = dialog.get_content_area()
        box.set_spacing(8)
        box.set_border_width(10)
        box.pack_start(
            Gtk.Label(
                label=t("preset_name_prompt"),
                xalign=0,
            ),
            False,
            False,
            0,
        )
        entry = Gtk.Entry()
        entry.set_placeholder_text(next_auto_preset_name())
        box.pack_start(entry, False, False, 0)
        dialog.show_all()
        resp = dialog.run()
        name = entry.get_text().strip()
        dialog.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        if not name:
            name = next_auto_preset_name()
        if name in PRESETS:
            err = Gtk.MessageDialog(
                transient_for=win,
                message_type=Gtk.MessageType.ERROR,
                buttons=Gtk.ButtonsType.OK,
                text=tf("system_preset", name=name),
            )
            err.run()
            err.destroy()
            return
        # Validado: persistir valores actuales y guardar el preset
        apply(
            contrast=state["contrast"],
            gamma=state["gamma"],
            brightness=state["brightness"],
            saturation=state["saturation"],
            tint=state["tint"],
            night_light=state["night_light"],
            preset=name,
            persist=chk_apply.get_active(),
            rgb_gain=(state["rgb_r"], state["rgb_g"], state["rgb_b"]),
            force_ctm=state["force_ctm"],
            warmth=state["warmth"],
            shadows=state["shadows"],
            save=True,
        )
        customs = load_custom_presets()
        customs[name] = snapshot_values(
            state["contrast"],
            state["gamma"],
            state["brightness"],
            state["saturation"],
            state["tint"],
            state["night_light"],
            name,
        )
        save_custom_presets(customs)
        st = load_state()
        st["preset"] = name
        save_state(st)
        state["name"] = name
        rebuild_radios(name)
        update_status()

    def on_delete_preset(_btn=None) -> None:
        name = state["name"]
        customs = load_custom_presets()
        if name not in customs:
            err = Gtk.MessageDialog(
                transient_for=win,
                message_type=Gtk.MessageType.INFO,
                buttons=Gtk.ButtonsType.OK,
                text=t("need_custom"),
            )
            err.run()
            err.destroy()
            return
        q = Gtk.MessageDialog(
            transient_for=win,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text=tf("confirm_delete", name=name),
        )
        resp = q.run()
        q.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        del customs[name]
        save_custom_presets(customs)
        state["name"] = "custom"
        rebuild_radios("custom")
        update_status()

    btn_save_preset = Gtk.Button(label=t("save_preset"))
    btn_del_preset = Gtk.Button(label=t("delete_preset"))
    btn_save_preset.connect("clicked", on_save_preset)
    btn_del_preset.connect("clicked", on_delete_preset)
    preset_btns.pack_start(btn_save_preset, True, True, 0)
    preset_btns.pack_start(btn_del_preset, True, True, 0)

    # Backlight: leer siempre el valor actual del sistema.
    bl_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    body.pack_start(bl_box, False, False, 0)
    bl_box.pack_start(Gtk.Label(label="Backlight"), False, False, 0)
    bl_value = Gtk.Label(label="")
    bl_value.set_width_chars(4)
    bl_box.pack_start(bl_value, False, False, 0)
    bl_sync = {"busy": False, "dragging": False}
    bl_adj = Gtk.Adjustment(
        value=BACKLIGHT_MIN,
        lower=0,
        upper=BACKLIGHT_MAX,
        step_increment=1,
        page_increment=10,
    )
    bl_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=bl_adj)
    bl_scale.set_digits(0)
    bl_scale.set_draw_value(False)
    bl_scale.set_hexpand(True)
    bl_scale.set_size_request(140, -1)

    def show_bl_error(exc: Exception) -> None:
        err = Gtk.MessageDialog(
            transient_for=win,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=f"No se pudo cambiar el backlight:\n{exc}",
        )
        err.run()
        err.destroy()

    def refresh_bl_controls() -> None:
        bp = backlight_percent()
        if bp is None:
            bl_value.set_text("?%")
            return
        shown = int(round(max(0.0, min(float(BACKLIGHT_MAX), bp))))
        bl_value.set_text(f"{shown}%")
        bl_sync["busy"] = True
        try:
            bl_scale.set_value(shown)
        finally:
            bl_sync["busy"] = False

    def apply_bl_percent(percent: float, *, persist: bool) -> None:
        try:
            set_backlight_percent(percent)
            if persist:
                remember_backlight()
            refresh_bl_controls()
            update_status()
        except Exception as exc:
            show_bl_error(exc)
            refresh_bl_controls()

    def bump_bright(direction: int) -> None:
        cur = backlight_percent()
        if cur is None:
            show_bl_error(RuntimeError("No se pudo leer el backlight actual."))
            return
        apply_bl_percent(stepped_backlight_target(cur, direction), persist=True)

    def on_bl_scale(_scale: Gtk.Scale) -> None:
        if bl_sync["busy"]:
            return
        apply_bl_percent(bl_scale.get_value(), persist=True)

    def on_bl_press(*_args) -> bool:
        bl_sync["dragging"] = True
        return False

    def on_bl_release(*_args) -> bool:
        bl_sync["dragging"] = False
        refresh_bl_controls()
        return False

    btn_down = Gtk.Button(label="−")
    btn_up = Gtk.Button(label="+")
    btn_down.connect("clicked", lambda *_: bump_bright(-1))
    btn_up.connect("clicked", lambda *_: bump_bright(1))
    bl_scale.connect("value-changed", on_bl_scale)
    bl_scale.connect("button-press-event", on_bl_press)
    bl_scale.connect("button-release-event", on_bl_release)
    bl_box.pack_start(btn_down, False, False, 0)
    bl_box.pack_start(btn_up, False, False, 0)
    bl_box.pack_start(bl_scale, True, True, 0)
    refresh_bl_controls()

    exp_scroll, exp_box = make_tab_scroll()
    notebook.append_page(exp_scroll, Gtk.Label(label=t("tab_exp")))

    exp_intro = Gtk.Label(
        label=t("exp_intro")
    )
    exp_intro.set_line_wrap(True)
    exp_intro.set_xalign(0)
    exp_box.pack_start(exp_intro, False, False, 0)
    exp_status = Gtk.Label(label="")
    exp_status.set_line_wrap(True)
    exp_status.set_xalign(0)
    exp_box.pack_start(exp_status, False, False, 0)

    nl_frame = Gtk.Frame(label=t("night_frame"))
    exp_box.pack_start(nl_frame, False, False, 0)
    nl_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    nl_box.set_border_width(8)
    nl_frame.add(nl_box)
    nl_switch = Gtk.CheckButton(label=t("night_on"))
    nl_init = state["night_light"]
    nl_switch.set_active(isinstance(nl_init, int))
    nl_box.pack_start(nl_switch, False, False, 0)
    nl_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    nl_box.pack_start(nl_row, False, False, 0)
    nl_row.pack_start(Gtk.Label(label=t("kelvin")), False, False, 0)
    nl_adj = Gtk.Adjustment(
        value=float(nl_init) if isinstance(nl_init, int) else 4000,
        lower=1700,
        upper=6500,
        step_increment=50,
        page_increment=200,
    )
    nl_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=nl_adj)
    nl_scale.set_digits(0)
    nl_scale.set_hexpand(True)
    nl_scale.set_sensitive(isinstance(nl_init, int))
    nl_row.pack_start(nl_scale, True, True, 0)
    exp_refs["nl_switch"] = nl_switch
    exp_refs["nl_scale"] = nl_scale

    def on_nl_changed(_w=None) -> None:
        if state["syncing"]:
            return
        if nl_switch.get_active():
            state["night_light"] = int(round(nl_scale.get_value()))
            nl_scale.set_sensitive(True)
        else:
            state["night_light"] = False
            nl_scale.set_sensitive(False)
        schedule_preview()

    nl_switch.connect("toggled", lambda *_: on_nl_changed())
    nl_scale.connect("value-changed", lambda *_: on_nl_changed())

    rgb_frame = Gtk.Frame(label=t("rgb_frame"))
    exp_box.pack_start(rgb_frame, False, False, 0)
    rgb_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    rgb_box.set_border_width(8)
    rgb_frame.add(rgb_box)

    rgb_scales: dict[str, Gtk.Scale] = {}

    def make_rgb_slider(key: str, title: str) -> None:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lab = Gtk.Label(label=title)
        lab.set_width_chars(8)
        lab.set_xalign(0)
        adj = Gtk.Adjustment(
            value=float(state[key]),
            lower=0.50,
            upper=1.80,
            step_increment=0.01,
            page_increment=0.05,
        )
        scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        scale.set_digits(2)
        scale.set_hexpand(True)

        def _chg(sc, k=key):
            if state["syncing"]:
                return
            state[k] = round(sc.get_value(), 2)
            schedule_preview()

        scale.connect("value-changed", _chg)
        row.pack_start(lab, False, False, 0)
        row.pack_start(scale, True, True, 0)
        rgb_box.pack_start(row, False, False, 0)
        rgb_scales[key] = scale

    make_rgb_slider("rgb_r", t("red"))
    make_rgb_slider("rgb_g", t("green"))
    make_rgb_slider("rgb_b", t("blue"))

    def reset_rgb_gain(_btn=None) -> None:
        state["syncing"] = True
        try:
            for key in ("rgb_r", "rgb_g", "rgb_b"):
                state[key] = 1.0
                rgb_scales[key].set_value(1.0)
        finally:
            state["syncing"] = False
        schedule_preview()

    rgb_reset = Gtk.Button(label=t("rgb_reset"))
    rgb_reset.connect("clicked", reset_rgb_gain)
    rgb_box.pack_start(rgb_reset, False, False, 0)

    tone_frame = Gtk.Frame(label=t("tone_frame"))
    exp_box.pack_start(tone_frame, False, False, 0)
    tone_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    tone_box.set_border_width(8)
    tone_frame.add(tone_box)
    tone_hint = Gtk.Label(
        label=t("tone_hint")
    )
    tone_hint.set_line_wrap(True)
    tone_hint.set_xalign(0)
    tone_box.pack_start(tone_hint, False, False, 0)

    exp_scales: dict[str, Gtk.Scale] = {}

    def make_exp_slider(
        key: str, title: str, lo: float, hi: float, step: float
    ) -> None:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lab = Gtk.Label(label=title)
        lab.set_width_chars(10)
        lab.set_xalign(0)
        adj = Gtk.Adjustment(
            value=float(state[key]),
            lower=lo,
            upper=hi,
            step_increment=step,
            page_increment=step * 5,
        )
        scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        scale.set_digits(2)
        scale.set_hexpand(True)
        val = Gtk.Label(label=f"{float(state[key]):.2f}")
        val.set_width_chars(5)

        def _chg(sc, k=key, vl=val):
            if state["syncing"]:
                return
            state[k] = round(sc.get_value(), 2)
            vl.set_text(f"{state[k]:.2f}")
            schedule_preview()

        scale.connect("value-changed", _chg)
        row.pack_start(lab, False, False, 0)
        row.pack_start(scale, True, True, 0)
        row.pack_start(val, False, False, 0)
        tone_box.pack_start(row, False, False, 0)
        exp_scales[key] = scale

    make_exp_slider("warmth", t("warmth"), -1.0, 1.0, 0.01)
    make_exp_slider("shadows", t("shadows"), 0.0, 0.25, 0.01)

    def reset_tone_extras(_btn=None) -> None:
        state["syncing"] = True
        try:
            state["warmth"] = 0.0
            state["shadows"] = 0.0
            exp_scales["warmth"].set_value(0.0)
            exp_scales["shadows"].set_value(0.0)
        finally:
            state["syncing"] = False
        schedule_preview()

    tone_reset = Gtk.Button(label=t("tone_reset"))
    tone_reset.connect("clicked", reset_tone_extras)
    tone_box.pack_start(tone_reset, False, False, 0)

    def on_identity_lut(_btn=None) -> None:
        try:
            n = apply_identity_gamma()
            exp_status.set_text(tf("identity_ok", n=n))
        except Exception as exc:
            exp_status.set_text(tf("identity_fail", exc=exc))

    id_btn = Gtk.Button(label=t("identity_btn"))
    id_btn.connect("clicked", on_identity_lut)
    exp_box.pack_start(id_btn, False, False, 0)

    ctm_check = Gtk.CheckButton(label=t("force_ctm"))
    ctm_check.set_active(state["force_ctm"])
    exp_box.pack_start(ctm_check, False, False, 0)

    def on_ctm_toggled(btn):
        state["force_ctm"] = btn.get_active()
        schedule_preview()

    ctm_check.connect("toggled", on_ctm_toggled)

    mode_frame = Gtk.Frame(label=t("mode_frame"))
    exp_box.pack_start(mode_frame, False, False, 0)
    mode_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    mode_box.set_border_width(8)
    mode_frame.add(mode_box)
    persist_mode_check = Gtk.CheckButton(label=t("persist_mode"))
    persist_mode_check.set_active(False)
    mode_box.pack_start(persist_mode_check, False, False, 0)

    conn_combo = Gtk.ComboBoxText()
    rate_combo = Gtk.ComboBoxText()
    color_combo = Gtk.ComboBoxText()
    mode_box.pack_start(Gtk.Label(label=t("monitor"), xalign=0), False, False, 0)
    mode_box.pack_start(conn_combo, False, False, 0)
    mode_box.pack_start(Gtk.Label(label=t("mode_hz"), xalign=0), False, False, 0)
    mode_box.pack_start(rate_combo, False, False, 0)
    mode_box.pack_start(Gtk.Label(label=t("color_mode"), xalign=0), False, False, 0)
    mode_box.pack_start(color_combo, False, False, 0)
    connectors_cache: list[dict] = []

    def refresh_display_combos(_btn=None) -> None:
        nonlocal connectors_cache
        conn_combo.remove_all()
        rate_combo.remove_all()
        color_combo.remove_all()
        try:
            connectors_cache = list_display_connectors()
        except Exception as exc:
            exp_status.set_text(tf("mutter_read_fail", exc=exc))
            connectors_cache = []
            return
        for item in connectors_cache:
            conn_combo.append_text(f"{item['name']} ({item['connector']})")
        if connectors_cache:
            conn_combo.set_active(0)

    def on_connector_changed(_c=None) -> None:
        rate_combo.remove_all()
        color_combo.remove_all()
        idx = conn_combo.get_active()
        if idx < 0 or idx >= len(connectors_cache):
            return
        item = connectors_cache[idx]
        current_i = 0
        for i, mode in enumerate(item["modes"]):
            mark = " ●" if mode["current"] else ""
            rate_combo.append_text(
                f"{mode['width']}×{mode['height']} @ {mode['refresh']:.3f} Hz{mark}"
            )
            if mode["current"]:
                current_i = i
        if item["modes"]:
            rate_combo.set_active(current_i)
        cms = item.get("color_modes") or [item.get("color_mode", 0)]
        cur_cm = int(item.get("color_mode", 0))
        cm_i = 0
        for i, cm in enumerate(cms):
            label = color_mode_label(cm)
            color_combo.append_text(f"{label} ({cm})")
            if cm == cur_cm:
                cm_i = i
        if cms:
            color_combo.set_active(cm_i)

    conn_combo.connect("changed", on_connector_changed)
    refresh_btn = Gtk.Button(label=t("refresh_list"))
    refresh_btn.connect("clicked", refresh_display_combos)
    apply_mode_btn = Gtk.Button(label=t("try_mode"))

    def on_apply_mode(_btn=None) -> None:
        idx = conn_combo.get_active()
        midx = rate_combo.get_active()
        cidx = color_combo.get_active()
        if idx < 0 or midx < 0 or idx >= len(connectors_cache):
            return
        item = connectors_cache[idx]
        mode = item["modes"][midx]
        cms = item.get("color_modes") or [item.get("color_mode", 0)]
        cm = int(cms[cidx]) if 0 <= cidx < len(cms) else None
        try:
            apply_connector_mode(
                item["connector"],
                mode["id"],
                color_mode=cm,
                persistent=persist_mode_check.get_active(),
            )
            exp_status.set_text(
                tf("mode_applied", w=mode["width"], h=mode["height"], hz=mode["refresh"])
            )
            GLib.timeout_add(400, lambda: (apply_preview(), False)[1])
            refresh_display_combos()
        except Exception as exc:
            exp_status.set_text(tf("mode_error", exc=exc))

    apply_mode_btn.connect("clicked", on_apply_mode)
    mode_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    mode_btns.pack_start(refresh_btn, True, True, 0)
    mode_btns.pack_start(apply_mode_btn, True, True, 0)
    mode_box.pack_start(mode_btns, False, False, 0)
    GLib.idle_add(lambda: (refresh_display_combos(), False)[1])

    tools_frame = Gtk.Frame(label=t("ext_tools"))
    exp_box.pack_start(tools_frame, False, False, 0)
    tools_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    tools_box.set_homogeneous(True)
    tools_box.set_border_width(8)
    tools_frame.add(tools_box)
    for tool_id, label in (
        ("gcm", "ICC"),
        ("gcm-prefs", "Color"),
        ("gammastep", "Gammastep"),
        ("nvidia", "NVIDIA"),
    ):
        b = Gtk.Button(label=label)
        b.connect("clicked", lambda _w, tid=tool_id: cmd_tools(tid))
        tools_box.pack_start(b, True, True, 0)

    reap_btn = Gtk.Button(label=t("reapply_lut"))
    reap_btn.connect("clicked", lambda *_: apply_preview())
    exp_box.pack_start(reap_btn, False, False, 0)

    cfg_scroll, cfg_box = make_tab_scroll()
    notebook.append_page(cfg_scroll, Gtk.Label(label=t("tab_cfg")))
    cfg_intro = Gtk.Label(
        label=t("cfg_intro")
    )
    cfg_intro.set_line_wrap(True)
    cfg_intro.set_xalign(0)
    cfg_box.pack_start(cfg_intro, False, False, 0)

    chk_start = Gtk.CheckButton(label=t("start_login"))
    chk_apply = Gtk.CheckButton(label=t("apply_login"))
    chk_min = Gtk.CheckButton(label=t("start_min"))
    chk_tray = Gtk.CheckButton(label=t("close_tray"))
    chk_start.set_active(bool(snapshot.get("start_on_login", True)))
    chk_apply.set_active(
        bool(snapshot.get("apply_on_login", snapshot.get("persist", True)))
    )
    chk_min.set_active(bool(snapshot.get("start_minimized", True)))
    chk_tray.set_active(bool(snapshot.get("close_to_tray", True)))
    gammastep_combo = Gtk.ComboBoxText()
    for mode_id in GAMMASTEP_MODES:
        gammastep_combo.append(mode_id, gammastep_mode_label(mode_id))
    gammastep_combo.set_active_id(
        normalize_gammastep_mode(snapshot.get("gammastep_mode"))
    )
    for w, hint in (
        (chk_start, t("hint_start")),
        (chk_apply, t("hint_apply")),
        (chk_min, t("hint_min")),
        (chk_tray, t("hint_tray")),
    ):
        cfg_box.pack_start(w, False, False, 0)
        h = Gtk.Label(label=hint)
        h.set_line_wrap(True)
        h.set_xalign(0)
        h.get_style_context().add_class("dim-label")
        cfg_box.pack_start(h, False, False, 0)

    cfg_box.pack_start(Gtk.Label(label="Gammastep", xalign=0), False, False, 0)
    cfg_box.pack_start(gammastep_combo, False, False, 0)
    gammastep_hint = Gtk.Label(
        label=t("gs_hint")
    )
    gammastep_hint.set_line_wrap(True)
    gammastep_hint.set_xalign(0)
    gammastep_hint.get_style_context().add_class("dim-label")
    cfg_box.pack_start(gammastep_hint, False, False, 0)

    cfg_note = Gtk.Label(
        label=t("tray_note")
    )
    cfg_note.set_line_wrap(True)
    cfg_note.set_xalign(0)
    cfg_box.pack_start(cfg_note, False, False, 0)

    cfg_status = Gtk.Label(label="")
    cfg_status.set_line_wrap(True)
    cfg_status.set_xalign(0)
    cfg_status.set_selectable(True)
    cfg_box.pack_start(cfg_status, False, False, 0)

    def refresh_cfg_status() -> None:
        wrapper = resolve_wrapper()
        lines = [
            tf("wrapper_ok", path=wrapper)
            if wrapper.is_file()
            else tf("wrapper_missing_cfg", path=wrapper),
            tf("autostart_restore_yes", exec=_desktop_exec_line(AUTOSTART_RESTORE) or "?")
            if AUTOSTART_RESTORE.is_file()
            else t("autostart_restore_no"),
            tf("autostart_app_yes", exec=_desktop_exec_line(AUTOSTART_APP) or "?")
            if AUTOSTART_APP.is_file()
            else t("autostart_app_no"),
        ]
        last = read_last_restore_log()
        lines.append(tf("last_restore", last=last or t("no_log")))
        mode = normalize_gammastep_mode(load_state().get("gammastep_mode"))
        lines.append(
            tf(
                "gs_status",
                mode=gammastep_mode_label(mode),
                run=t("running") if gammastep_running() else t("stopped"),
            )
        )
        comps = list_color_competitors()
        if comps and mode == "together":
            lines.append(tf("together_over", names=", ".join(comps)))
        elif comps:
            lines.append(tf("color_warn", names=", ".join(comps)))
        cfg_status.set_text("\n".join(lines))

    refresh_cfg_status()

    actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    root.pack_start(actions, False, False, 0)
    save_notice = Gtk.Label(label="")
    save_notice.set_xalign(0)
    save_notice.set_hexpand(True)
    actions.pack_start(save_notice, True, True, 0)
    save_notice_holder["label"] = save_notice
    action_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    actions.pack_end(action_btns, False, False, 0)

    result = {"ok": False, "alive": True}
    tray_holder: dict = {"indicator": None}

    def collect_settings() -> dict:
        return {
            "apply_on_login": chk_apply.get_active(),
            "persist": chk_apply.get_active(),
            "start_on_login": chk_start.get_active(),
            "start_minimized": chk_min.get_active(),
            "close_to_tray": chk_tray.get_active(),
            "gammastep_mode": normalize_gammastep_mode(
                gammastep_combo.get_active_id()
            ),
            "exp_rgb_r": state["rgb_r"],
            "exp_rgb_g": state["rgb_g"],
            "exp_rgb_b": state["rgb_b"],
            "exp_force_ctm": state["force_ctm"],
            "exp_warmth": state["warmth"],
            "exp_shadows": state["shadows"],
        }

    def persist_settings_only() -> None:
        st = load_state()
        st.update(collect_settings())
        save_state(st)
        enforce_gammastep_policy(st.get("gammastep_mode"))
        ensure_session_hooks(st)
        refresh_cfg_status()

    def tray_wanted() -> bool:
        return (
            chk_tray.get_active()
            or chk_min.get_active()
            or start_minimized
            or hide_on_start
        )

    def hide_to_tray() -> None:
        ensure_tray()
        win.hide()

    def show_from_tray(_w=None) -> None:
        win.show()
        win.deiconify()
        win.present()
        refresh_bl_controls()
        update_status()
        GLib.idle_add(center_on_workarea)

    def quit_app(*, restore: bool) -> None:
        result["alive"] = False
        if restore:
            apply_from_dict(snapshot, save=False, preset=snapshot.get("preset"))
            STATE_FILE.write_text(
                json.dumps(snapshot, indent=2) + "\n", encoding="utf-8"
            )
            remember_backlight()
            ensure_session_hooks(snapshot)
            result["ok"] = False
        else:
            result["ok"] = True
        if tray_holder["indicator"] is not None:
            try:
                tray_holder["indicator"].set_status(0)
            except Exception:
                pass
        win.destroy()
        Gtk.main_quit()

    def ensure_tray() -> bool:
        if tray_holder["indicator"] is not None:
            return True
        try:
            kind, AppInd = load_tray_indicator_backend()
        except Exception as exc:
            err = Gtk.MessageDialog(
                transient_for=win,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.OK,
                text=tf("tray_missing", exc=exc),
            )
            err.run()
            err.destroy()
            return False

        ind = AppInd.Indicator.new(
            "display-contrast",
            "preferences-color",
            AppInd.IndicatorCategory.APPLICATION_STATUS,
        )
        ind.set_title(t("tray_title"))
        ind.set_status(AppInd.IndicatorStatus.ACTIVE)

        if kind == "glib":
            # API nueva: Gio.Menu + acciones con namespace «indicator.»
            from gi.repository import Gio

            menu = Gio.Menu()
            menu.append(t("tray_show"), "indicator.show")
            menu.append(t("save"), "indicator.save")
            menu.append(t("quit"), "indicator.quit")
            actions = Gio.SimpleActionGroup()
            act_show = Gio.SimpleAction.new("show", None)
            act_save = Gio.SimpleAction.new("save", None)
            act_quit = Gio.SimpleAction.new("quit", None)
            act_show.connect("activate", lambda *_: show_from_tray())
            act_save.connect("activate", lambda *_: on_save(quit_after=False))
            act_quit.connect("activate", lambda *_: quit_app(restore=False))
            for act in (act_show, act_save, act_quit):
                actions.add_action(act)
            ind.set_actions(actions)
            ind.set_menu(menu)
        else:
            menu = Gtk.Menu()
            it_show = Gtk.MenuItem(label=t("tray_show"))
            it_save = Gtk.MenuItem(label=t("save"))
            it_quit = Gtk.MenuItem(label=t("quit"))
            it_show.connect("activate", lambda *_: show_from_tray())
            it_save.connect("activate", lambda *_: on_save(quit_after=False))
            it_quit.connect("activate", lambda *_: quit_app(restore=False))
            for it in (it_show, it_save, it_quit):
                menu.append(it)
            menu.show_all()
            ind.set_menu(menu)

        tray_holder["indicator"] = ind
        tray_holder["backend"] = kind
        return True

    def restore_saved_state() -> None:
        """Vuelve al último color guardado. El backlight se autoguarda aparte."""
        apply_from_dict(snapshot, save=False, preset=snapshot.get("preset"))
        STATE_FILE.write_text(
            json.dumps(snapshot, indent=2) + "\n", encoding="utf-8"
        )
        remember_backlight()
        enforce_gammastep_policy(snapshot.get("gammastep_mode"))
        ensure_session_hooks(snapshot)

        saved_name = snapshot.get("preset")
        state["name"] = saved_name if saved_name in merged_presets() else "custom"
        state["contrast"] = float(snapshot.get("contrast", state["contrast"]))
        state["gamma"] = float(snapshot.get("gamma", state["gamma"]))
        state["brightness"] = float(snapshot.get("brightness", state["brightness"]))
        state["saturation"] = float(snapshot.get("saturation", state["saturation"]))
        state["tint"] = float(snapshot.get("tint", state["tint"]))
        state["night_light"] = snapshot.get("night_light", state["night_light"])
        state["rgb_r"] = float(snapshot.get("exp_rgb_r", 1.0))
        state["rgb_g"] = float(snapshot.get("exp_rgb_g", 1.0))
        state["rgb_b"] = float(snapshot.get("exp_rgb_b", 1.0))
        state["force_ctm"] = bool(snapshot.get("exp_force_ctm", False))
        state["warmth"] = float(snapshot.get("exp_warmth", 0.0))
        state["shadows"] = float(snapshot.get("exp_shadows", 0.0))

        set_sliders(
            state["contrast"],
            state["saturation"],
            state["tint"],
            state["gamma"],
            state["brightness"],
        )
        rebuild_radios(state["name"])
        sync_exp_from_state()
        state["syncing"] = True
        try:
            for key in ("rgb_r", "rgb_g", "rgb_b"):
                rgb_scales[key].set_value(state[key])
            exp_scales["warmth"].set_value(state["warmth"])
            exp_scales["shadows"].set_value(state["shadows"])
            ctm_check.set_active(state["force_ctm"])
            chk_start.set_active(bool(snapshot.get("start_on_login", True)))
            chk_apply.set_active(
                bool(snapshot.get("apply_on_login", snapshot.get("persist", True)))
            )
            chk_min.set_active(bool(snapshot.get("start_minimized", True)))
            chk_tray.set_active(bool(snapshot.get("close_to_tray", True)))
            gammastep_combo.set_active_id(
                normalize_gammastep_mode(snapshot.get("gammastep_mode"))
            )
        finally:
            state["syncing"] = False
        refresh_bl_controls()
        update_status()
        clear_save_notice()

    def on_cancel(_btn=None) -> None:
        restore_saved_state()
        if tray_wanted():
            hide_to_tray()
            return
        quit_app(restore=True)

    def on_save(_btn=None, quit_after: bool | None = None) -> None:
        nonlocal snap_backlight
        current = merged_presets()
        preset_name = state["name"] if state["name"] in current else None
        apply(
            contrast=state["contrast"],
            gamma=state["gamma"],
            brightness=state["brightness"],
            saturation=state["saturation"],
            tint=state["tint"],
            night_light=state["night_light"],
            preset=preset_name,
            persist=chk_apply.get_active(),
            rgb_gain=(state["rgb_r"], state["rgb_g"], state["rgb_b"]),
            force_ctm=state["force_ctm"],
            warmth=state["warmth"],
            shadows=state["shadows"],
            save=True,
        )
        persist_settings_only()
        remember_backlight()
        snapshot.clear()
        snapshot.update(load_state())
        live_bp = backlight_percent()
        if live_bp is not None:
            snap_backlight = live_bp
        result["ok"] = True
        save_notice.set_text(t("changes_saved"))
        if tray_wanted():
            ensure_tray()
        # La ventana queda abierta para mostrar la confirmación.
        _ = quit_after

    def on_cfg_toggled(_btn=None) -> None:
        if state["syncing"]:
            return
        persist_settings_only()
        if tray_wanted():
            ensure_tray()

    for chk in (chk_start, chk_apply, chk_min, chk_tray):
        chk.connect("toggled", on_cfg_toggled)
    gammastep_combo.connect("changed", on_cfg_toggled)

    btn_cancel = Gtk.Button(label=t("cancel"))
    btn_save = Gtk.Button(label=t("save"))
    btn_save.get_style_context().add_class("suggested-action")
    btn_cancel.connect("clicked", on_cancel)
    btn_save.connect("clicked", on_save)
    action_btns.pack_start(btn_cancel, False, False, 0)
    action_btns.pack_start(btn_save, False, False, 0)

    def on_close(_w, _e):
        if tray_wanted():
            hide_to_tray()
            return True
        on_cancel()
        return True

    win.connect("delete-event", on_close)

    GLib.idle_add(lambda: (apply_preview(), False)[1])

    # Si también aplica al inicio, reaplicar diferido por si gsd-color pisa el LUT.
    if bool(snapshot.get("apply_on_login", snapshot.get("persist", True))):
        for _ms in (8000, 20000):

            def _deferred_reapply(_t=_ms) -> bool:
                if not result["alive"]:
                    return False
                apply_preview()
                return False

            GLib.timeout_add(_ms, _deferred_reapply)

    def _together_watch() -> bool:
        if not result["alive"]:
            return False
        if normalize_gammastep_mode(load_state().get("gammastep_mode")) != "together":
            return True
        if not gammastep_running():
            return True
        apply_preview()
        return True

    GLib.timeout_add_seconds(3, _together_watch)

    def _bl_watch() -> bool:
        if not result["alive"]:
            return False
        if not bl_sync.get("dragging"):
            before = load_state().get("backlight_percent")
            refresh_bl_controls()
            update_status()
            live = backlight_percent()
            if live is not None and (
                before is None or abs(float(before) - float(live)) >= 0.5
            ):
                remember_backlight()
        return True

    GLib.timeout_add_seconds(1, _bl_watch)
    win.connect(
        "focus-in-event",
        lambda *_: (refresh_bl_controls(), update_status(), False)[2],
    )

    def center_on_workarea() -> bool:
        wx, wy, wa_w, wa_h = monitor_workarea()
        alloc = win.get_allocation()
        w = alloc.width or dialog_w
        h = alloc.height or dialog_h
        x = wx + max(0, (wa_w - w) // 2)
        y = wy + max(0, (wa_h - h) // 2)
        win.move(x, y)
        return False

    win.realize()
    win.show_all()
    if tray_wanted():
        ensure_tray()
    if hide_on_start and tray_holder["indicator"] is not None:
        win.hide()
    else:
        win.present()
        GLib.idle_add(center_on_workarea)

    def _show_request_watch() -> bool:
        if not result["alive"]:
            return False
        if UI_SHOW_FILE.is_file():
            try:
                UI_SHOW_FILE.unlink()
            except OSError:
                pass
            show_from_tray()
        return True

    GLib.timeout_add(400, _show_request_watch)
    Gtk.main()
    if result["ok"]:
        saved = state["name"] if state["name"] in merged_presets() else "custom"
        print(
            tf(
                "saved_line",
                name=saved,
                c=state["contrast"],
                s=state["saturation"],
                t=state["tint"],
                g=state["gamma"],
                b=state["brightness"],
            )
        )
    else:
        print(t("saved_cancel"))
    return 0


def main() -> int:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--lang", default=None)
    pre_args, _ = pre.parse_known_args()
    if pre_args.lang:
        set_language(pre_args.lang)
    parser = argparse.ArgumentParser(
        prog="display-contrast",
        description=t("desc"),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--lang",
        default="auto",
        choices=["auto", "es", "en"],
        help=t("lang"),
    )
    sub = parser.add_subparsers(dest="cmd")

    p_ui = sub.add_parser("ui", help=t("ui"))
    p_ui.add_argument(
        "--minimized",
        action="store_true",
        help=t("minimized"),
    )
    sub.add_parser("status", help=t("status"))
    sub.add_parser("doctor", help=t("doctor"))
    sub.add_parser("list", help=t("list"))
    sub.add_parser("restore", help=t("restore"))
    p_gs = sub.add_parser(
        "gammastep",
        help=t("gammastep"),
    )
    p_gs.add_argument(
        "mode",
        nargs="?",
        default="status",
        choices=["together", "override", "disable", "status"],
    )
    p_pre = sub.add_parser("preset", help=t("preset"))
    p_pre.add_argument("name", help=t("preset_name"))

    p_save = sub.add_parser("preset-save", help=t("preset_save"))
    p_save.add_argument(
        "name",
        nargs="?",
        default="",
        help=t("preset_save_name"),
    )
    p_del = sub.add_parser("preset-delete", help=t("preset_delete"))
    p_del.add_argument("name")

    p_set = sub.add_parser("set", help=t("set"))
    p_set.add_argument("--contrast", type=float, default=None)
    p_set.add_argument("--gamma", type=float, default=None)
    p_set.add_argument("--brightness", type=float, default=None)
    p_set.add_argument("--saturation", type=float, default=None)
    p_set.add_argument("--tint", type=float, default=None)
    p_set.add_argument(
        "--night-light",
        default=None,
        help=t("night_light"),
    )

    p_br = sub.add_parser("bright", help=t("bright"))
    p_br.add_argument("spec", help=t("bright_spec"))

    p_tools = sub.add_parser("tools", help=t("tools"))
    p_tools.add_argument(
        "name",
        nargs="?",
        default="list",
        help="gcm | gcm-prefs | gammastep | nvidia | list",
    )

    p_pers = sub.add_parser("persist", help=t("persist"))
    p_pers.add_argument("mode", choices=["on", "off"])

    args = parser.parse_args()
    set_language(getattr(args, "lang", "auto"))
    if args.cmd is None:
        parser.print_help()
        return 0
    migrate_retired_custom_presets()
    refresh_builtin_presets()
    if args.cmd == "ui":
        return cmd_ui(start_minimized=bool(getattr(args, "minimized", False)))
    if args.cmd == "status":
        return cmd_status()
    if args.cmd == "doctor":
        return cmd_doctor()
    if args.cmd == "list":
        print(t("system"))
        for k, v in PRESETS.items():
            print(f"  {k:12}  {preset_label(k, v)}")
        customs = load_custom_presets()
        if customs:
            print(t("custom"))
            for k, v in customs.items():
                print(f"  {k:12}  {v.get('label', k)}")
        else:
            print(t("custom_none"))
        return 0
    if args.cmd == "restore":
        return cmd_restore()
    if args.cmd == "gammastep":
        st = load_state()
        if args.mode == "status":
            mode = normalize_gammastep_mode(st.get("gammastep_mode"))
            print(tf("gs_mode", mode=mode))
            print(tf("gs_installed", v=t("yes") if gammastep_installed() else t("no")))
            print(tf("gs_running", v=t("yes") if gammastep_running() else t("no")))
            print(
                tf(
                    "gs_autostart",
                    v=t("yes") if autostart_entry_enabled(GAMMASTEP_AUTOSTART) else t("no"),
                )
            )
            return 0
        st["gammastep_mode"] = args.mode
        save_state(st)
        enforce_gammastep_policy(args.mode)
        print(tf("gs_set", mode=args.mode))
        return 0
    if args.cmd == "preset":
        return cmd_preset(args.name)
    if args.cmd == "preset-save":
        return cmd_preset_save(args.name)
    if args.cmd == "preset-delete":
        return cmd_preset_delete(args.name)
    if args.cmd == "bright":
        return cmd_bright(args.spec)
    if args.cmd == "tools":
        return cmd_tools(args.name)
    if args.cmd == "persist":
        return cmd_persist(args.mode == "on")
    if args.cmd == "set":
        st = load_state()
        contrast = args.contrast if args.contrast is not None else float(st["contrast"])
        gamma = clamp_gamma(
            args.gamma if args.gamma is not None else float(st["gamma"])
        )
        brightness = (
            args.brightness if args.brightness is not None else float(st["brightness"])
        )
        saturation = (
            args.saturation if args.saturation is not None else float(st["saturation"])
        )
        tint = args.tint if args.tint is not None else float(st.get("tint", 0.0))
        nl = st.get("night_light")
        if args.night_light is not None:
            if args.night_light in ("leave", ""):
                nl = None
            elif args.night_light in ("off", "false", "0"):
                nl = False
            else:
                try:
                    nl = int(args.night_light)
                except ValueError:
                    print(tf("night_light_bad", value=args.night_light), file=sys.stderr)
                    return 2
        apply(
            contrast,
            gamma,
            brightness,
            saturation,
            tint,
            nl,
            preset=None,
            persist=True,
        )
        print(
            tf(
                "set_ok",
                c=contrast,
                g=gamma,
                b=brightness,
                s=saturation,
                t=tint,
            )
        )
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
