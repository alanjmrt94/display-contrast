"""Estado persistente y presets de usuario."""
from __future__ import annotations

import hashlib
import json

from display_contrast.const import (
    BUILTIN_PRESET_KEYS,
    CONFIG_DIR,
    CUSTOM_PRESETS_FILE,
    DEFAULT_GAMMASTEP_MODE,
    DEFAULT_PRESET,
    PRESETS,
    STATE_FILE,
    __version__,
    normalize_gammastep_mode,
)
from display_contrast.tone import (
    _as_bool,
    _as_float,
    clamp_gamma,
)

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
        from display_contrast.mutter import backlight_percent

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

