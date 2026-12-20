"""Swarm AI Agent — Standalone Windows Desktop Application Entrypoint (v4.0).

Supports:
- Frozen-exe Python execution (`--exec-py <file>` and `--exec-code <code>`) so `run_python`
  and `/selfdev` work 100% natively even when Python is NOT installed on Windows!
- Native Desktop Window via pywebview (Windows WebView2) with automatic Edge App Mode / Browser fallback.
- System Tray Icon (pystray) for 24/7 background execution (`--minimized` for Windows Startup).

© 2026 Mostafa Abbasi | +989125123036 | surveyigngg@gmail.com
"""

from __future__ import annotations

import os
import runpy
import shutil
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any, Optional

# ----------------------------------------------------------------------
# 1. FROZEN PYTHON SUBPROCESS RUNNER (MUST EXECUTE BEFORE ANY GUI/SERVER!)
# ----------------------------------------------------------------------
if len(sys.argv) >= 3 and sys.argv[1] == "--exec-py":
    target_script = sys.argv[2]
    sys.argv = [target_script] + sys.argv[3:]
    runpy.run_path(target_script, run_name="__main__")
    sys.exit(0)

if len(sys.argv) >= 3 and sys.argv[1] == "--exec-code":
    exec(compile(sys.argv[2], "<swarm_exec>", "exec"), {"__name__": "__main__"})
    sys.exit(0)

from desktop_server import LocalDesktopServer
from runtime_manager import WindowsRuntimeManager, get_bundle_dir


def _open_in_edge_app_or_browser(url: str) -> None:
    if os.name == "nt":
        edge_paths = [
            Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        ]
        for ep in edge_paths:
            if ep.is_file():
                subprocess.Popen([str(ep), f"--app={url}", "--window-size=1120,780"])
                return
    webbrowser.open(url)


def _start_system_tray(
    manager: WindowsRuntimeManager,
    server: LocalDesktopServer,
    show_window_cb: Any,
    quit_cb: Any,
) -> Optional[Any]:
    try:
        import pystray  # type: ignore
        from PIL import Image  # type: ignore

        icon_path = get_bundle_dir() / "assets" / "app_icon.png"
        img = Image.open(str(icon_path)) if icon_path.is_file() else Image.new("RGBA", (64, 64), (2, 132, 199, 255))

        menu = pystray.Menu(
            pystray.MenuItem("باز کردن Swarm AI Agent", lambda: show_window_cb(), default=True),
            pystray.MenuItem("شروع سرویس ۲۴ ساعته", lambda: manager.start_service()),
            pystray.MenuItem("توقف سرویس", lambda: manager.stop_service()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("خروج کامل", lambda: quit_cb()),
        )
        tray = pystray.Icon("SwarmAIAgent", img, "Swarm AI Agent v4.2", menu)
        threading.Thread(target=tray.run, name="SystemTrayThread", daemon=True).start()
        return tray
    except Exception:
        return None


def main() -> None:
    minimized = "--minimized" in sys.argv
    bundle_dir = get_bundle_dir()
    web_dir = bundle_dir / "web"

    manager = WindowsRuntimeManager()
    server = LocalDesktopServer(manager, web_dir)
    server.start()

    # If configured and launched minimized at Windows startup, auto-start the 24/7 background agent!
    if minimized and manager.is_setup_complete():
        manager.start_service()

    webview_win: list[Any] = []
    quit_event = threading.Event()
    tray_ref: list[Any] = []

    def show_window() -> None:
        if webview_win:
            try:
                webview_win[0].show()
                webview_win[0].restore()
                return
            except Exception:
                pass
        _open_in_edge_app_or_browser(server.url)

    def quit_app() -> None:
        manager.stop_service()
        server.stop()
        if tray_ref:
            try:
                tray_ref[0].stop()
            except Exception:
                pass
        if webview_win:
            try:
                webview_win[0].destroy()
            except Exception:
                pass
        quit_event.set()
        os._exit(0)

    tray = _start_system_tray(manager, server, show_window, quit_app)
    if tray is not None:
        tray_ref.append(tray)

    # Prefer native desktop window via pywebview (Windows WebView2); seamless fallback to Edge App Mode!
    use_webview = False
    if not minimized:
        try:
            import webview  # type: ignore

            win = webview.create_window(
                "Swarm AI Agent v4.2 — Mostafa Abbasi",
                server.url,
                width=1140,
                height=780,
                min_size=(820, 600),
                text_select=True,
            )
            webview_win.append(win)

            def on_closing() -> bool:
                cfg = manager._load_or_init_cfg()
                if cfg.get("minimize_to_tray", True) and tray_ref:
                    try:
                        win.hide()
                        return False  # Keep running silently in system tray!
                    except Exception:
                        pass
                return True

            win.events.closing += on_closing
            use_webview = True
            webview.start(gui="edgechromium" if os.name == "nt" else None)
            quit_app()
            return
        except Exception as exc:
            manager.append_log("WARN", f"pywebview fallback to Edge App window: {exc}")

    if not use_webview:
        if not minimized:
            _open_in_edge_app_or_browser(server.url)
        try:
            while not quit_event.is_set():
                quit_event.wait(1.0)
        except KeyboardInterrupt:
            quit_app()


if __name__ == "__main__":
    main()
