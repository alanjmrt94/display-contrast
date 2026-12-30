"""Diálogo GTK."""
from __future__ import annotations

import json
import os
import sys
import time

from i18n import t, tf

from display_contrast.const import (
    AUTHOR_GITHUB,
    AUTHOR_NAME,
    AUTOSTART_APP,
    AUTOSTART_RESTORE,
    DEFAULT_PRESET,
    GAMMASTEP_MODES,
    PRESETS,
    PRESET_ROW_HEIGHT_PX,
    PRESET_VISIBLE_ROWS,
    STATE_FILE,
    UI_SHOW_FILE,
    __version__,
    color_mode_label,
    gammastep_mode_label,
    normalize_gammastep_mode,
    preset_label,
)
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
    BACKLIGHT_MAX,
    BACKLIGHT_MIN,
    LUT_SETTLE_HOLD_S,
    LUT_SETTLE_RETRIES,
    LUT_SETTLE_STABLE_S,
    LUT_SETTLE_TIMEOUT_S,
    apply,
    apply_connector_mode,
    apply_from_dict,
    apply_identity_gamma,
    backlight_percent,
    gamma_fingerprint,
    lut_settle_needed,
    list_display_connectors,
    remember_backlight,
    set_backlight_percent,
    stepped_backlight_target,
)
from display_contrast.session import (
    _desktop_exec_line,
    enforce_gammastep_policy,
    ensure_session_hooks,
    gammastep_running,
    list_color_competitors,
    read_last_restore_log,
    resolve_wrapper,
    cmd_tools,
)
from display_contrast.tray import (

    _sanitize_gtk_modules_for_wayland,
    acquire_ui_lock,
    load_tray_indicator_backend,
    request_ui_show,
)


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
        "settle_id": 0,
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

    def schedule_lut_settle() -> None:
        # gsd-color anima gamma varios segundos; reaplicar cuando se estabiliza.
        if not lut_settle_needed():
            return
        state["settle_id"] += 1
        gen = state["settle_id"]
        poll = {
            "phase": "stable",
            "last": object(),
            "stable_at": time.time(),
            "t0": time.time(),
            "hold_fp": None,
            "hold_t0": 0.0,
            "attempt": 0,
        }

        def _alive() -> bool:
            return bool(result["alive"] and gen == state["settle_id"])

        def _begin_stable() -> None:
            poll["phase"] = "stable"
            poll["last"] = object()
            poll["stable_at"] = time.time()
            poll["t0"] = time.time()

        def _poll() -> bool:
            if not _alive():
                return False
            now = time.time()
            cur = gamma_fingerprint()
            if poll["phase"] == "stable":
                if cur != poll["last"]:
                    poll["last"] = cur
                    poll["stable_at"] = now
                timed_out = now - poll["t0"] >= (
                    LUT_SETTLE_TIMEOUT_S if poll["attempt"] == 0 else 2.5
                )
                stable = now - poll["stable_at"] >= LUT_SETTLE_STABLE_S
                if not (stable or timed_out):
                    return True
                apply_preview(settle=False)
                poll["attempt"] += 1
                poll["phase"] = "hold"
                poll["hold_fp"] = gamma_fingerprint()
                poll["hold_t0"] = time.time()
                return True
            # hold: si gsd-color pisa la LUT, esperar de nuevo y reaplicar.
            if cur != poll["hold_fp"]:
                if poll["attempt"] >= LUT_SETTLE_RETRIES:
                    apply_preview(settle=False)
                    return False
                _begin_stable()
                return True
            if now - poll["hold_t0"] >= LUT_SETTLE_HOLD_S:
                return False
            return True

        GLib.timeout_add(80, _poll)

    def apply_preview(*, settle: bool = True) -> None:
        # Si ya hay un apply en curso, marcar pendiente y reintentar al terminar
        # (cambios rápidos de preset no deben perderse).
        if state["busy"]:
            state["preview_pending"] = True
            return
        state["busy"] = True
        applied_ok = False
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
                    applied_ok = True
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
            elif settle and applied_ok:
                schedule_lut_settle()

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
        schedule_lut_settle()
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
        schedule_lut_settle()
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

