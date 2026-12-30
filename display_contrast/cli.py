"""CLI argparse y comandos de texto."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from i18n import set_language, t, tf

from display_contrast.const import (
    AUTOSTART_APP,
    AUTOSTART_RESTORE,
    GAMMASTEP_AUTOSTART,
    PRESETS,
    STATE_FILE,
    TOOLS,
    __version__,
    normalize_gammastep_mode,
    preset_label,
    tool_label,
)
from display_contrast.tone import clamp_gamma
from display_contrast.state import (
    load_custom_presets,
    load_state,
    merged_presets,
    migrate_retired_custom_presets,
    next_auto_preset_name,
    refresh_builtin_presets,
    save_custom_presets,
    save_state,
    snapshot_values,
)
from display_contrast.mutter import (
    apply,
    apply_from_dict,
    backlight_percent,
    bump_backlight,
    crtc_gamma_readable,
    mutter,
    serial_of,
    set_backlight_percent,
    lut_settle_needed,
    settle_lut,
)
from display_contrast.session import (
    _desktop_exec_line,
    autostart_entry_enabled,
    cmd_restore,
    enforce_gammastep_policy,
    ensure_session_hooks,
    gammastep_installed,
    gammastep_running,
    list_color_competitors,
    read_last_restore_log,
    resolve_wrapper,
    cmd_tools,
)
from display_contrast.tray import (
    choose_tray_backend,
    desktop_session_tokens,
    tray_host_prefers_gio_menu,
    ubuntu_series_info,
)
from display_contrast.ui import cmd_ui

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
    if lut_settle_needed():
        settle_lut(lambda: apply_from_dict(load_state(), save=False, preset=name))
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

def cmd_persist(enabled: bool) -> int:
    st = load_state()
    st["apply_on_login"] = enabled
    st["persist"] = enabled
    save_state(st)
    ensure_session_hooks(st)
    print(tf("persist_state", state=t("enabled") if enabled else t("disabled")))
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
        if lut_settle_needed():
            settle_lut(lambda: apply_from_dict(load_state(), save=False))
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

