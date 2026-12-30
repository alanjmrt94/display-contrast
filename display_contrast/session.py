"""Autostart, restore y convivencia con Gammastep."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from i18n import t, tf

from display_contrast.const import (
    AUTOSTART_APP,
    AUTOSTART_DIR,
    AUTOSTART_RESTORE,
    COLOR_COMPETITORS,
    GAMMASTEP_AUTOSTART,
    RESTORE_LOG,
    SCRIPT_DIR,
    STATE_DIR,
    TOOLS,
    _TOGETHER_CACHE,
    normalize_gammastep_mode,
    tool_label,
)
from display_contrast.state import (
    load_state,
    save_state,
)
from display_contrast.mutter import (
    _backlight_matches,
    apply,
    backlight_percent,
    clamp_backlight_percent,
    set_backlight_percent,
    wait_for_mutter,
)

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

    # gsd-color anima gamma al cambiar luz nocturna; reaplicar cuando se asienta.
    from display_contrast.mutter import lut_settle_needed, settle_lut

    if lut_settle_needed():
        settle_lut(lambda: _apply_saved_state(st, save=False))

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

