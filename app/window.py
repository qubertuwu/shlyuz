#!/usr/bin/env python3
"""Shluz — Full Native Desktop Application Host.

Features:
- Linux: Frameless CSD GTK 3 + WebKit2 4.1 window (1140x720, min 920x600),
  native JS<->GTK titlebar bridge (drag, minimize, maximize, hide-to-tray, quit),
  AyatanaAppIndicator3 system tray icon (Waybar / Hyprland / GNOME / KDE),
  single-instance Unix socket wakeup, and desktop notifications.
- Windows: Native Edge WebView2 (pywebview) or frameless Edge/Chrome --app mode.
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Callable

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

# Prevent blank/frozen WebKitGTK surface on NVIDIA + Wayland (Hyprland)
if sys.platform != "win32":
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")

from server import ShluzHTTPServer, start_server  # noqa: E402


def _run_tray_bg(fn: Callable[[], Any]) -> threading.Thread:
    """Execute a tray action in a daemon thread so GTK's main loop never blocks."""
    t = threading.Thread(target=fn, daemon=True)
    t.start()
    return t


def _instance_socket_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and Path(runtime).is_dir():
        return Path(runtime) / "shluz-desktop.sock"
    uid = os.getuid() if hasattr(os, "getuid") else 0
    return Path(f"/tmp/shluz-desktop-{uid}.sock")


def _try_focus_existing_instance() -> bool:
    if sys.platform == "win32":
        return False
    sock_path = _instance_socket_path()
    if not sock_path.exists():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.8)
            s.connect(str(sock_path))
            s.sendall(b"SHOW\n")
            return True
    except OSError:
        try:
            sock_path.unlink()
        except OSError:
            pass
        return False


def _start_instance_listener(on_show) -> socket.socket | None:
    if sys.platform == "win32":
        return None
    sock_path = _instance_socket_path()
    try:
        if sock_path.exists():
            sock_path.unlink()
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(sock_path))
        srv.listen(4)
    except OSError:
        return None

    def _loop() -> None:
        while True:
            try:
                conn, _ = srv.accept()
                with conn:
                    data = conn.recv(64)
                    if b"SHOW" in data:
                        on_show()
            except OSError:
                break

    threading.Thread(target=_loop, daemon=True).start()
    return srv


def _open_linux_gtk(
    httpd: ShluzHTTPServer,
    url: str,
    *,
    start_minimized: bool,
    on_quit,
) -> bool:
    try:
        import gi  # type: ignore[import-not-found]

        gi.require_version("Gdk", "3.0")
        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gdk, GLib, Gtk, WebKit2  # type: ignore[import-not-found]
    except Exception as exc:
        print(f"[shluz] GTK3/WebKit2 unavailable: {exc}", file=sys.stderr, flush=True)
        return False

    GLib.set_prgname("shluz")
    GLib.set_application_name("Shluz")

    gtk_settings = Gtk.Settings.get_default()
    if gtk_settings is not None:
        gtk_settings.set_property("gtk-application-prefer-dark-theme", True)

    icon_png = APP_DIR / "icon.png"
    icon_file = str(icon_png if icon_png.is_file() else APP_DIR / "icon.svg")

    win = Gtk.Window(title="Shluz")
    win.set_wmclass("shluz", "Shluz")
    win.set_default_size(1140, 720)
    win.set_size_request(920, 600)
    win.set_position(Gtk.WindowPosition.CENTER)
    win.set_decorated(False)  # Custom frameless desktop titlebar (CSD)
    if Path(icon_file).is_file():
        try:
            win.set_icon_from_file(icon_file)
        except Exception:
            pass

    rgba = Gdk.RGBA()
    rgba.parse("#0A0A0C")
    win.override_background_color(Gtk.StateFlags.NORMAL, rgba)

    is_maximized = {"val": False}
    quitting = {"val": False}
    has_tray = {"val": False}
    last_press: dict[str, Any] = {"x_root": 0, "y_root": 0, "time": 0, "device": None}

    def _show_window(*_args) -> None:
        win.show_all()
        win.deiconify()
        win.present()

    def _quit_app(*_args) -> None:
        if quitting["val"]:
            return
        quitting["val"] = True
        try:
            win.hide()
        except Exception:
            pass
        Gtk.main_quit()

    def _handle_window_action(action: str) -> None:
        def _run() -> bool:
            if action == "minimize":
                win.iconify()
            elif action == "maximize":
                if is_maximized["val"]:
                    win.unmaximize()
                else:
                    win.maximize()
            elif action == "tray":
                if has_tray["val"]:
                    win.hide()
                else:
                    win.iconify()
            elif action == "close":
                if has_tray["val"] and httpd.controller.settings.get("minimize_to_tray", True):
                    win.hide()
                else:
                    _quit_app()
            elif action == "quit":
                _quit_app()
            elif action == "drag":
                display = Gdk.Display.get_default()
                seat = display.get_default_seat() if display else None
                pointer = seat.get_pointer() if seat else None
                rx, ry = 0, 0
                if pointer:
                    _, px, py = pointer.get_position()
                    rx, ry = int(px), int(py)
                if (rx == 0 and ry == 0) or os.environ.get("WAYLAND_DISPLAY"):
                    if last_press["x_root"] or last_press["y_root"]:
                        rx = int(last_press["x_root"])
                        ry = int(last_press["y_root"])
                ts = int(last_press["time"] or Gtk.get_current_event_time())
                gdk_win = win.get_window()
                if last_press["device"] is not None and gdk_win is not None and hasattr(gdk_win, "begin_move_drag_for_device"):
                    gdk_win.begin_move_drag_for_device(last_press["device"], 1, rx, ry, ts)
                else:
                    win.begin_move_drag(1, rx, ry, ts)
            return False

        GLib.idle_add(_run)

    httpd.controller.window_action_handler = _handle_window_action

    # WebKit2 view + native JS message handler
    ucm = WebKit2.UserContentManager()
    ucm.register_script_message_handler("shluzWindow")

    def _on_js_msg(_mgr, js_result) -> None:
        try:
            val = js_result.get_js_value().to_string()
            if val:
                _handle_window_action(val)
        except Exception:
            pass

    ucm.connect("script-message-received::shluzWindow", _on_js_msg)

    wv = WebKit2.WebView.new_with_user_content_manager(ucm)
    wv.set_background_color(rgba)
    wk_settings = wv.get_settings()
    wk_settings.set_enable_developer_extras(False)
    wk_settings.set_enable_smooth_scrolling(True)

    def _on_wv_button_press(_w, ev) -> bool:
        last_press["x_root"] = int(getattr(ev, "x_root", 0))
        last_press["y_root"] = int(getattr(ev, "y_root", 0))
        last_press["time"] = int(getattr(ev, "time", 0))
        last_press["device"] = ev.get_device() if hasattr(ev, "get_device") else None
        return False

    wv.connect("button-press-event", _on_wv_button_press)
    wv.load_uri(url)
    win.add(wv)

    def _on_window_state(_w, ev) -> None:
        is_maximized["val"] = bool(ev.new_window_state & Gdk.WindowState.MAXIMIZED)

    def _on_delete_event(_w, _ev) -> bool:
        if has_tray["val"] and httpd.controller.settings.get("minimize_to_tray", True):
            win.hide()
            return True  # Keep running in system tray
        _quit_app()
        return False

    win.connect("window-state-event", _on_window_state)
    win.connect("delete-event", _on_delete_event)

    # System Tray via AyatanaAppIndicator3 (Waybar / Hyprland / KDE / GNOME)
    indicator: Any = None
    status_item: Any = None
    nodes_submenu: Any = None
    last_nodes_sig: dict[str, Any] = {"sig": None}
    try:
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AppInd  # type: ignore[import-not-found]

        indicator = AppInd.Indicator.new(
            "shluz-desktop",
            icon_file if Path(icon_file).is_file() else "network-vpn",
            AppInd.IndicatorCategory.APPLICATION_STATUS,
        )
        indicator.set_status(AppInd.IndicatorStatus.ACTIVE)
        indicator.set_title("Shluz")

        menu = Gtk.Menu()
        status_item = Gtk.MenuItem(label="Shluz · Остановлен")
        status_item.set_sensitive(False)
        menu.append(status_item)
        menu.append(Gtk.SeparatorMenuItem())

        m_show = Gtk.MenuItem(label="Открыть Shluz")
        m_show.connect("activate", _show_window)
        menu.append(m_show)

        m_rot = Gtk.MenuItem(label="Подключить / Сменить IP")
        m_rot.connect("activate", lambda *_: _run_tray_bg(httpd.controller.action_rotate))
        menu.append(m_rot)

        m_chk = Gtk.MenuItem(label="Проверить квоту")
        m_chk.connect("activate", lambda *_: _run_tray_bg(httpd.controller.action_check))
        menu.append(m_chk)

        proxy_port = httpd.controller.get_proxy_port()
        m_copy_proxy = Gtk.MenuItem(label=f"Скопировать прокси (127.0.0.1:{proxy_port})")

        def _copy_proxy(*_args) -> None:
            addr = f"127.0.0.1:{httpd.controller.get_proxy_port()}"
            cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            cb.set_text(addr, -1)
            cb.store()
            _run_tray_bg(lambda: httpd.controller.notify("Shluz", f"Адрес прокси скопирован: {addr}"))

        m_copy_proxy.connect("activate", _copy_proxy)
        menu.append(m_copy_proxy)

        m_nodes = Gtk.MenuItem(label="Быстрые узлы")
        nodes_submenu = Gtk.Menu()
        m_nodes.set_submenu(nodes_submenu)
        menu.append(m_nodes)

        m_oc = Gtk.MenuItem(label="Запустить OpenCode")
        m_oc.connect("activate", lambda *_: _run_tray_bg(httpd.controller.action_launch_opencode))
        menu.append(m_oc)

        menu.append(Gtk.SeparatorMenuItem())

        m_stop = Gtk.MenuItem(label="Остановить туннель")
        m_stop.connect("activate", lambda *_: _run_tray_bg(httpd.controller.action_stop))
        menu.append(m_stop)

        m_quit = Gtk.MenuItem(label="Выйти из Shluz")
        m_quit.connect("activate", _quit_app)
        menu.append(m_quit)

        def _refresh_tray_nodes(active_tag: str = "") -> None:
            if nodes_submenu is None:
                return
            try:
                nodes_data = httpd.controller.get_nodes()
                raw_nodes = list(nodes_data.get("nodes") or [])
                cur_active = active_tag or str(nodes_data.get("active_tag") or "")
            except Exception:
                return

            ranked = sorted(
                raw_nodes,
                key=lambda n: (
                    not bool(n.get("favorite")),
                    not bool(n.get("live")),
                    int(n["latency"]) if isinstance(n.get("latency"), int) and n["latency"] > 0 else 999999,
                ),
            )[:5]
            sig = tuple(
                (
                    n.get("tag"),
                    n.get("name"),
                    bool(n.get("live")),
                    n.get("latency"),
                    bool(n.get("favorite")),
                    n.get("tag") == cur_active,
                )
                for n in ranked
            )
            if sig == last_nodes_sig["sig"]:
                return
            last_nodes_sig["sig"] = sig

            for child in list(nodes_submenu.get_children()):
                nodes_submenu.remove(child)

            if not ranked:
                empty_item = Gtk.MenuItem(label="Нет доступных узлов")
                empty_item.set_sensitive(False)
                nodes_submenu.append(empty_item)
            else:
                for n in ranked:
                    tag = str(n.get("tag") or "")
                    name = str(n.get("name") or tag)[:32]
                    lat = n.get("latency")
                    lat_s = f" ({lat} ms)" if isinstance(lat, int) and lat > 0 else ""
                    prefix = "● " if tag == cur_active else ("★ " if n.get("favorite") else "")
                    item = Gtk.MenuItem(label=f"{prefix}{name}{lat_s}")
                    item.connect("activate", lambda _w, t=tag: _run_tray_bg(lambda: httpd.controller.action_rotate(node_tag=t)))
                    nodes_submenu.append(item)
            nodes_submenu.show_all()

        _refresh_tray_nodes()
        menu.show_all()
        indicator.set_menu(menu)
        has_tray["val"] = True

        def _update_tray(st: dict[str, Any]) -> None:
            def _apply() -> bool:
                if status_item is None:
                    return False
                s = st.get("status", "idle")
                ex = st.get("exit") or {}
                if s == "connected" and ex.get("ip"):
                    status_item.set_label(f"Shluz · {ex.get('loc', '--')} · {ex.get('ip')}")
                elif s == "rotating":
                    status_item.set_label("Shluz · Ротация...")
                elif s == "quota-exhausted":
                    status_item.set_label("Shluz · Лимит квоты")
                else:
                    status_item.set_label("Shluz · Остановлен")
                _refresh_tray_nodes(str(st.get("active_tag") or ""))
                return False

            GLib.idle_add(_apply)

        httpd.controller.tray_update_handler = _update_tray
    except Exception:
        has_tray["val"] = False

    # Single-instance wakeup socket
    inst_sock = _start_instance_listener(lambda: GLib.idle_add(_show_window))

    signal.signal(signal.SIGINT, lambda *_: GLib.idle_add(_quit_app))
    signal.signal(signal.SIGTERM, lambda *_: GLib.idle_add(_quit_app))

    if not start_minimized or not has_tray["val"]:
        win.show_all()

    try:
        Gtk.main()
    finally:
        if inst_sock:
            try:
                inst_sock.close()
                _instance_socket_path().unlink(missing_ok=True)
            except OSError:
                pass
        on_quit()
    return True


def _open_windows_app(url: str, on_quit) -> bool:
    try:
        import webview  # type: ignore[import-not-found]

        webview.create_window(
            "Shluz",
            url,
            width=1140,
            height=720,
            min_size=(920, 600),
            background_color="#0A0A0C",
        )
        webview.start(gui="edgechromium")
        on_quit()
        return True
    except Exception:
        pass

    candidates = [
        shutil.which("msedge"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    for browser in candidates:
        if browser and Path(browser).is_file():
            proc = subprocess.Popen([browser, f"--app={url}", "--window-size=1140,720"])
            try:
                proc.wait()
            except KeyboardInterrupt:
                pass
            on_quit()
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Shluz — Native OpenCode Tunnel Desktop App")
    ap.add_argument("--port", type=int, default=0, help="Local bind port (default: ephemeral)")
    ap.add_argument("--demo", action="store_true", help="Demo mode with sample telemetry")
    ap.add_argument("--browser", action="store_true", help="Open in default web browser instead of native window")
    ap.add_argument("--minimized", action="store_true", help="Start minimized in system tray (autostart)")
    ap.add_argument("--tun", action="store_true", help="Start with TUN isolation enabled (requires root)")
    args = ap.parse_args()

    if not args.demo and not args.browser and _try_focus_existing_instance():
        return 0

    httpd, url, _ = start_server(
        port=args.port,
        demo=args.demo,
        native_window=not args.browser,
    )
    if args.tun:
        httpd.controller.use_tun = True

    cleaned = {"val": False}

    def _cleanup() -> None:
        if cleaned["val"]:
            return
        cleaned["val"] = True
        try:
            httpd.controller.shutdown()
        except Exception:
            pass
        try:
            httpd.shutdown()
        except Exception:
            pass

    if not args.browser:
        if sys.platform == "win32":
            if _open_windows_app(url, _cleanup):
                return 0
        else:
            if _open_linux_gtk(httpd, url, start_minimized=args.minimized, on_quit=_cleanup):
                return 0
            print(
                "[shluz] Не удалось открыть нативное окно GTK3/WebKit2. "
                "Для запуска в браузере используйте флаг --browser.",
                file=sys.stderr,
                flush=True,
            )
            _cleanup()
            return 1

    print(f"Shluz запущен в браузере: {url}", flush=True)
    webbrowser.open(url)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        _cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
