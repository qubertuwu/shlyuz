#!/usr/bin/env python3
"""Шлюз (shlyuz) — Native cross-platform desktop window host.

- Linux: PyGObject (GTK 3 + WebKit2 4.1), 1120x720 (min 900x600), zero Electron overhead.
  Falls back to xdg-open / browser when WebKit2 is unavailable or --browser is passed.
- Windows: pywebview (Edge WebView2) when bundled, or Edge/Chrome --app=URL frameless mode.
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

from server import start_server  # noqa: E402


def _open_linux_gtk(url: str, icon_path: Path, on_close) -> bool:
    try:
        import gi  # type: ignore[import-not-found]

        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gdk, Gtk, WebKit2  # type: ignore[import-not-found]
    except Exception:
        return False

    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", True)

    win = Gtk.Window(title="Шлюз — OpenCode Tunnel")
    win.set_default_size(1120, 720)
    win.set_size_request(900, 600)
    win.set_position(Gtk.WindowPosition.CENTER)
    if icon_path.is_file():
        try:
            win.set_icon_from_file(str(icon_path))
        except Exception:
            pass

    rgba = Gdk.RGBA()
    rgba.parse("#0E0F11")
    win.override_background_color(Gtk.StateFlags.NORMAL, rgba)

    wv = WebKit2.WebView()
    wv.set_background_color(rgba)
    wk_settings = wv.get_settings()
    wk_settings.set_enable_developer_extras(False)
    wk_settings.set_enable_smooth_scrolling(True)
    wv.load_uri(url)

    win.add(wv)

    def _handle_destroy(*_args) -> None:
        on_close()
        Gtk.main_quit()

    win.connect("destroy", _handle_destroy)
    signal.signal(signal.SIGINT, lambda *_: Gtk.main_quit())
    signal.signal(signal.SIGTERM, lambda *_: Gtk.main_quit())

    win.show_all()
    Gtk.main()
    return True


def _open_windows_app(url: str, on_close) -> bool:
    # 1. Try pywebview (Edge WebView2) when packaged in standalone Windows .exe
    try:
        import webview  # type: ignore[import-not-found]

        win = webview.create_window(
            "Шлюз — OpenCode Tunnel",
            url,
            width=1120,
            height=720,
            min_size=(900, 600),
            background_color="#0E0F11",
        )
        webview.start(gui="edgechromium")
        on_close()
        return True
    except Exception:
        pass

    # 2. Fallback to Edge / Chrome --app mode
    candidates = [
        shutil.which("msedge"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("chrome"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    for browser in candidates:
        if browser and Path(browser).is_file():
            proc = subprocess.Popen([browser, f"--app={url}", "--window-size=1120,720"])
            try:
                proc.wait()
            except KeyboardInterrupt:
                pass
            on_close()
            return True

    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Шлюз — OpenCode WARP / Throne VLESS Desktop")
    ap.add_argument("--port", type=int, default=0, help="Local bind port (default: ephemeral)")
    ap.add_argument("--demo", action="store_true", help="Demo mode with sample telemetry")
    ap.add_argument("--browser", action="store_true", help="Open in default web browser instead of native window")
    ap.add_argument("--tun", action="store_true", help="Start with TUN isolation enabled (requires root/admin)")
    args = ap.parse_args()

    httpd, url, _ = start_server(port=args.port, demo=args.demo)
    if args.tun:
        httpd.controller.use_tun = True

    def _cleanup() -> None:
        try:
            httpd.controller.action_stop()
        except Exception:
            pass
        try:
            httpd.shutdown()
        except Exception:
            pass

    icon_path = APP_DIR / "icon.svg"

    if not args.browser:
        if sys.platform == "win32":
            if _open_windows_app(url, _cleanup):
                return 0
        else:
            if _open_linux_gtk(url, icon_path, _cleanup):
                return 0

    print(f"Шлюз запущен в браузере: {url}", flush=True)
    webbrowser.open(url)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        _cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
