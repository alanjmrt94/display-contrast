"""Mutter DisplayConfig, apply, backlight y modos."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

import dbus

from i18n import t, tf

from display_contrast.const import (
    _TOGETHER_CACHE,
    normalize_gammastep_mode,
)
from display_contrast.tone import (
    _as_float,
    clamp_gamma,
    make_rgb_luts,
    saturation_ctm,
)
from display_contrast.state import (
    load_state,
    save_state,
)

def mutter():
    bus = dbus.SessionBus()
    proxy = bus.get_object(
        "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig"
    )
    return dbus.Interface(proxy, "org.gnome.Mutter.DisplayConfig")

def serial_of(iface) -> int:
    return int(iface.GetCurrentState()[0])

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

# gsd-color anima gamma ~2–5 s al cambiar luz nocturna y puede pisar otra vez.
LUT_SETTLE_STABLE_S = 0.55
LUT_SETTLE_TIMEOUT_S = 6.0
LUT_SETTLE_HOLD_S = 1.60
LUT_SETTLE_POLL_S = 0.08
LUT_SETTLE_RETRIES = 4
_NIGHT_LIGHT_SCHEMA = "org.gnome.settings-daemon.plugins.color"
_night_light_changed = False


def _gsettings_get(key: str) -> str:
    try:
        proc = subprocess.run(
            ["gsettings", "get", _NIGHT_LIGHT_SCHEMA, key],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return ""
    return (proc.stdout or "").strip()


def set_night_light(kelvin) -> bool:
    """Aplica luz nocturna. True si cambió gsettings (gsd-color puede pisar la LUT)."""
    if kelvin is False:
        if _gsettings_get("night-light-enabled") == "false":
            return False
        subprocess.run(
            ["gsettings", "set", _NIGHT_LIGHT_SCHEMA, "night-light-enabled", "false"],
            check=False,
        )
        return True
    if isinstance(kelvin, int):
        want_temp = f"uint32 {int(kelvin)}"
        enabled = _gsettings_get("night-light-enabled") == "true"
        same_temp = _gsettings_get("night-light-temperature") == want_temp
        auto_off = _gsettings_get("night-light-schedule-automatic") == "false"
        if enabled and same_temp and auto_off:
            return False
        subprocess.run(
            ["gsettings", "set", _NIGHT_LIGHT_SCHEMA, "night-light-enabled", "true"],
            check=False,
        )
        subprocess.run(
            [
                "gsettings",
                "set",
                _NIGHT_LIGHT_SCHEMA,
                "night-light-temperature",
                want_temp,
            ],
            check=False,
        )
        subprocess.run(
            [
                "gsettings",
                "set",
                _NIGHT_LIGHT_SCHEMA,
                "night-light-schedule-automatic",
                "false",
            ],
            check=False,
        )
        return True
    return False


def night_light_enabled() -> bool:
    return _gsettings_get("night-light-enabled") == "true"


def lut_settle_needed() -> bool:
    """True si este apply cambió gsettings y gsd-color puede pisar la LUT."""
    return _night_light_changed


def gamma_fingerprint():
    """Muestra corta de la rampa del primer CRTC activo, o None."""
    try:
        iface = mutter()
        _ser, crtcs, *_rest = iface.GetResources()
        indices = active_crtc_indices(crtcs)
        if not indices:
            return None
        ser = serial_of(iface)
        red, green, blue = iface.GetCrtcGamma(
            dbus.UInt32(ser), dbus.UInt32(indices[0])
        )
        n = len(red)
        if n <= 0:
            return None
        mid = n // 2
        return (int(red[1]), int(red[mid]), int(green[mid]), int(blue[mid]))
    except Exception:
        return None


def wait_for_gamma_stable(
    timeout_s: float = LUT_SETTLE_TIMEOUT_S,
    stable_s: float = LUT_SETTLE_STABLE_S,
) -> None:
    """Espera a que gsd-color deje de animar la rampa, o al timeout."""
    deadline = time.time() + timeout_s
    last = object()
    stable_at = time.time()
    while time.time() < deadline:
        cur = gamma_fingerprint()
        now = time.time()
        if cur != last:
            last = cur
            stable_at = now
        elif now - stable_at >= stable_s:
            return
        time.sleep(LUT_SETTLE_POLL_S)


def _gamma_held(expected, hold_s: float = LUT_SETTLE_HOLD_S) -> bool:
    """True si la rampa no cambia durante hold_s."""
    deadline = time.time() + hold_s
    while time.time() < deadline:
        time.sleep(LUT_SETTLE_POLL_S)
        if gamma_fingerprint() != expected:
            return False
    return True


def settle_lut(reapply) -> None:
    """Reaplica la LUT cuando gsd-color ya no está animando gamma."""
    wait_for_gamma_stable()
    for _attempt in range(LUT_SETTLE_RETRIES):
        reapply()
        expected = gamma_fingerprint()
        if _gamma_held(expected):
            return
        wait_for_gamma_stable(timeout_s=2.5)
    reapply()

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
    from display_contrast.session import enforce_gammastep_policy, gammastep_running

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

    # Luz nocturna antes de la LUT: gsd-color anima gamma al cambiar gsettings.
    global _night_light_changed
    _night_light_changed = False
    if night_light is not None:
        _night_light_changed = bool(set_night_light(night_light))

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
    from display_contrast.session import ensure_session_hooks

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

