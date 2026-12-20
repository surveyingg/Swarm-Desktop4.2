"""Full-Access Windows Computer Agent Toolbox (Swarm Agent v4.0).

Includes:
- Screen Capture, Mouse (Click/Drag/Scroll), Unicode/Persian Keyboard & Hotkeys
- Active/All Windows List, Focus, Minimize/Maximize/Close & UI Automation Element Tree
- Installed Apps Discovery, App Launcher, Software Install/Uninstall (winget / .exe / .msi)
- Processes, Windows Services, Scheduled Tasks, Registry Reader, Network & Wi-Fi Profiles
- Hardware: PC Webcam Capture, Microphone Recording, Persian TTS Speakers, Clipboard, Volume, Toast Notify, Power
- Full Filesystem, PowerShell/CMD Shell, Frozen-Safe Python Subprocess (--exec-py)
- Site Health/SSL & Site API File Management, Telegram Artifact Delivery, Swarm, Self-Evolution, GitHub, Playbooks & Connectors

© 2026 Mostafa Abbasi | +989125123036 | surveyigngg@gmail.com
"""

from __future__ import annotations

import ctypes
import datetime
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

from evolution_engine import EvolutionEngine
from github_researcher import GitHubResearcher
from hub_client import HubClient
from jan_ram_guard import read_disk_health, read_system_memory
from skill_loader import SkillLoader
from voice_engine import MicRecorder, speak_on_windows_speakers
from workflow_observer import WorkflowObserver

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _truncate(text: str, limit: int = 12000) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + f"\n... [TRUNCATED {len(text) - limit} chars] ...\n" + text[-half:]


def is_windows_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _run_ps(script: str, timeout: int = 30) -> Dict[str, Any]:
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": _truncate(proc.stdout.strip(), 10000),
            "stderr": _truncate(proc.stderr.strip(), 4000),
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def read_windows_telemetry(workspace_dir: Path) -> Dict[str, Any]:
    meta: Dict[str, Any] = {
        "os": f"Windows-{platform.release()}",
        "os_version": platform.version(),
        "hostname": socket.gethostname(),
        "python": platform.python_version(),
        "frozen_exe": bool(getattr(sys, "frozen", False)),
        "is_admin": is_windows_admin(),
        "runtime": "windows_installer_v4.2",
    }
    mem = read_system_memory()
    if mem.get("ok"):
        meta["ram_pct"] = mem["ram_pct"]
        meta["ram_total_gb"] = mem["ram_total_gb"]
        meta["ram_free_gb"] = mem["ram_free_gb"]
    disk = read_disk_health(workspace_dir)
    if disk.get("ok"):
        meta["disk_free_gb"] = disk["disk_free_gb"]
        meta["disk_total_gb"] = disk["disk_total_gb"]
    try:
        import psutil  # type: ignore

        meta["cpu_pct"] = psutil.cpu_percent(interval=0.2)
        meta["cpu_cores"] = psutil.cpu_count(logical=True)
        bat = psutil.sensors_battery()
        if bat is not None:
            meta["battery_pct"] = int(round(bat.percent))
            meta["battery_plugged"] = bool(bat.power_plugged)
    except Exception:
        pass
    return meta


class WindowsToolbox:
    def __init__(
        self,
        hub: HubClient,
        base_dir: Path,
        backup_dir: str = "backups",
        workspace_dir: str = "workspace",
        command_timeout_sec: int = 120,
        allow_full_desktop_control: bool = True,
        allow_software_install: bool = True,
        allow_power_actions: bool = False,
        llm_proxy: str = "",
        skill_loader: Optional[SkillLoader] = None,
        github_researcher: Optional[GitHubResearcher] = None,
        evolution_engine: Optional[EvolutionEngine] = None,
        workflow_observer: Optional[WorkflowObserver] = None,
    ) -> None:
        self.hub = hub
        self.base_dir = base_dir.resolve()
        self.backup_dir = (self.base_dir / backup_dir).resolve()
        self.workspace_dir = (self.base_dir / workspace_dir).resolve()
        self.command_timeout_sec = int(command_timeout_sec)
        self.allow_full_desktop_control = bool(allow_full_desktop_control)
        self.allow_software_install = bool(allow_software_install)
        self.allow_power_actions = bool(allow_power_actions)
        self.llm_proxy = llm_proxy.strip()
        self.current_task_id: int = 0

        self.skill_loader = skill_loader or SkillLoader(self.base_dir / "skills")
        self.github = github_researcher or GitHubResearcher()
        self.evolution = evolution_engine or EvolutionEngine(
            self.base_dir, hub, self.skill_loader, platform_name="windows", backup_dir=backup_dir
        )
        self.observer = workflow_observer or WorkflowObserver(self.base_dir, hub, workspace_dir=workspace_dir)

        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        self._http = requests.Session()
        self._http.trust_env = False
        self._extra_descriptions: List[str] = []

        self._tools: Dict[str, Callable[..., Any]] = {
            # Core execution & filesystem
            "run_shell": self.run_shell,
            "run_python": self.run_python,
            "read_file": self.read_file,
            "write_file": self.write_file,
            "list_dir": self.list_dir,
            "search_files": self.search_files,
            "send_file_to_telegram": self.send_file_to_telegram,
            # Screen, Mouse, Keyboard, Windows & UI Automation
            "win_screenshot": self.win_screenshot,
            "win_mouse_click": self.win_mouse_click,
            "win_mouse_move": self.win_mouse_move,
            "win_mouse_drag": self.win_mouse_drag,
            "win_mouse_scroll": self.win_mouse_scroll,
            "win_type_text": self.win_type_text,
            "win_hotkey": self.win_hotkey,
            "win_list_windows": self.win_list_windows,
            "win_focus_window": self.win_focus_window,
            "win_window_action": self.win_window_action,
            "win_ui_tree": self.win_ui_tree,
            # Apps, Software Install, Processes, Services & Registry
            "win_list_installed_apps": self.win_list_installed_apps,
            "win_open_app": self.win_open_app,
            "win_open_url": self.win_open_url,
            "win_install_software": self.win_install_software,
            "win_uninstall_software": self.win_uninstall_software,
            "win_list_processes": self.win_list_processes,
            "win_kill_process": self.win_kill_process,
            "win_services": self.win_services,
            "win_scheduled_tasks": self.win_scheduled_tasks,
            "win_registry_read": self.win_registry_read,
            # Hardware: Webcam, Mic, TTS, Clipboard, Notify, Volume, Power, Network
            "win_device_info": self.win_device_info,
            "win_camera_capture": self.win_camera_capture,
            "win_record_audio": self.win_record_audio,
            "win_tts": self.win_tts,
            "win_clipboard_get": self.win_clipboard_get,
            "win_clipboard_set": self.win_clipboard_set,
            "win_notify": self.win_notify,
            "win_volume": self.win_volume,
            "win_network_info": self.win_network_info,
            "win_wifi_list": self.win_wifi_list,
            "win_power_action": self.win_power_action,
            # Site & Hosting API
            "web_search": self.web_search,
            "web_fetch": self.web_fetch,
            "site_health_check": self.site_health_check,
            "site_list_dir": self.site_list_dir,
            "site_read_file": self.site_read_file,
            "site_write_file": self.site_write_file,
            # Swarm collaboration
            "list_peers": self.list_peers,
            "get_task_bundle": self.get_task_bundle,
            "blackboard_read": self.blackboard_read,
            "blackboard_write": self.blackboard_write,
            "send_message": self.send_message,
            "create_subtask": self.create_subtask,
            # Self-evolution, GitHub & Playbooks
            "list_skills": self.list_skills,
            "reload_skills": self.reload_skills,
            "run_skill": self.run_skill,
            "github_search_repos": self.github_search_repos,
            "github_get_readme": self.github_get_readme,
            "github_get_file": self.github_get_file,
            "github_latest_release": self.github_latest_release,
            "propose_skill_upgrade": self.propose_skill_upgrade,
            "propose_core_patch": self.propose_core_patch,
            "rollback_last_evolution": self.rollback_last_evolution,
            "playbook_search": self.playbook_search,
            "playbook_save": self.playbook_save,
            "inspect_observation_log": self.inspect_observation_log,
        }

    def add_extra_description(self, block: str) -> None:
        if block and block not in self._extra_descriptions:
            self._extra_descriptions.append(block)

    def tool_descriptions(self) -> str:
        base = """ابزارهای دسترسی کامل روی کامپیوتر ویندوز (Swarm Agent Windows v4.0):
[سیستم، شل، پایتون، فایل و ارسال فایل به تلگرام]
1. run_shell: {"command": "دستور PowerShell یا CMD", "shell": "powershell|cmd", "cwd": "اختیاری", "timeout": 120}
2. run_python: {"code": "کد پایتون", "cwd": "اختیاری", "timeout": 120} (حتی بدون نصب پایتون روی ویندوز کار می‌کند)
3. read_file: {"path": "مسیر", "max_chars": 16000} | write_file: {"path": "مسیر", "content": "محتوا"}
4. list_dir: {"path": "مسیر"} | search_files: {"root": "مسیر", "pattern": "*.pdf", "limit": 40}
5. send_file_to_telegram: {"path": "مسیر کامل فایل یا نام در output", "caption": "توضیح"}

[کنترل کامل صفحه نمایش، ماوس، کیبورد و پنجره‌ها (GUI Automation)]
6. win_screenshot: {"path": "مسیر اختیاری", "monitor": 0} (اسکرین‌شات کامل صفحه)
7. win_mouse_click: {"x": 500, "y": 400, "button": "left|right|middle", "clicks": 1} | win_mouse_move: {"x": 500, "y": 400}
8. win_mouse_drag: {"x1": 100, "y1": 100, "x2": 500, "y2": 500, "duration": 0.4} | win_mouse_scroll: {"clicks": -500}
9. win_type_text: {"text": "متن فارسی یا انگلیسی", "press_enter": false} | win_hotkey: {"keys": ["ctrl", "c"]}
10. win_list_windows: {"filter": ""} | win_focus_window: {"title": "بخشی از عنوان پنجره"} | win_window_action: {"title": "...", "action": "maximize|minimize|restore|close"}
11. win_ui_tree: {"max_items": 80} (خواندن دکمه‌ها و فیلدهای پنجره فعال با Windows UI Automation)

[برنامه‌ها، نصب نرم‌افزار، پردازش‌ها، سرویس‌ها و رجیستری]
12. win_list_installed_apps: {"query": ""} | win_open_app: {"app": "chrome|edge|telegram|excel|word|notepad|explorer|مسیر", "args": ""} | win_open_url: {"url": "https://..."}
13. win_install_software: {"package_or_path": "شناسه winget مثل Telegram.TelegramDesktop یا مسیر exe/msi", "silent": true} | win_uninstall_software: {"package": "..."}
14. win_list_processes: {"query": "", "limit": 25} | win_kill_process: {"pid_or_name": "notepad.exe یا PID"}
15. win_services: {"action": "list|start|stop|restart", "name": ""} | win_scheduled_tasks: {"query": ""} | win_registry_read: {"key_path": "HKCU:\\Software\\..."}

[سخت‌افزار و سیستم: وب‌کم، میکروفون، صدا، کلیپ‌بورد، شبکه و برق]
16. win_device_info: {} | win_camera_capture: {"path": "اختیاری", "camera_index": 0} | win_record_audio: {"seconds": 6, "path": "اختیاری"}
17. win_tts: {"text": "متن فارسی"} | win_clipboard_get: {} | win_clipboard_set: {"text": "متن"} | win_notify: {"title": "عنوان", "message": "متن"}
18. win_volume: {"action": "up|down|mute", "steps": 5} | win_network_info: {} | win_wifi_list: {} | win_power_action: {"action": "lock|sleep|restart|shutdown", "confirm": true}

[جستجوی زنده وب، خواندن سایت، مدیریت سایت، Swarm، خودارتقایی و GitHub]
19a. web_search: {"query": "عبارت جستجو فارسی یا انگلیسی", "limit": 8} (جستجوی واقعی در اینترنت)
19b. web_fetch: {"url": "https://example.com", "max_chars": 14000, "extract_links": true} (خواندن کامل متن، ساختار و لینک‌های هر سایت)
19c. site_health_check: {"url": "https://aia.zpir.ir/"} | site_list_dir: {"path": ""} | site_read_file: {"path": "..."} | site_write_file: {"path": "...", "content": "..."}
20. list_peers: {} | create_subtask (واگذاری کار واقعی به دستگاه همتا مثل Arian) | get_task_bundle: {"task_id": 1} | blackboard_read / blackboard_write | send_message (فقط اعلان پیام)
21. list_skills: {} | reload_skills: {} | run_skill: {"name": "skill_...", "args": {...}}
22. github_search_repos / github_get_readme / github_get_file / github_latest_release
23. propose_skill_upgrade | propose_core_patch | rollback_last_evolution | playbook_search | playbook_save | inspect_observation_log
"""
        extra = ("\n" + "\n\n".join(self._extra_descriptions) + "\n") if self._extra_descriptions else ""
        return base + extra + "\n[پلاگین‌های پویای فعال در skills/]\n" + self.skill_loader.describe_for_prompt() + "\n"

    def execute(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(args, dict):
            return {"ok": False, "error": "Tool args must be a JSON object."}
        fn = self._tools.get(name)
        if not fn:
            if self.skill_loader.has_skill(name):
                return self.run_skill(name=name, args=args)
            return {"ok": False, "error": f"Unknown tool: {name}"}
        try:
            return fn(**args)
        except TypeError as exc:
            return {"ok": False, "error": f"Invalid arguments for {name}: {exc}"}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def _resolve_path(self, path_str: str) -> Path:
        raw = (path_str or "").strip()
        if not raw:
            return self.workspace_dir
        p = Path(os.path.expandvars(raw)).expanduser()
        return p.resolve() if p.is_absolute() else (self.workspace_dir / p).resolve()

    # ------------------------------------------------------------------
    # Core Execution & Filesystem
    # ------------------------------------------------------------------
    def run_shell(self, command: str, shell: str = "powershell", cwd: str = "", timeout: int = 0) -> Dict[str, Any]:
        if not command.strip():
            return {"ok": False, "error": "دستور خالی است."}
        work_dir = str(self._resolve_path(cwd)) if cwd else str(self.workspace_dir)
        t_out = max(5, min(600, int(timeout or self.command_timeout_sec)))
        if os.name == "nt":
            if shell.strip().lower() == "cmd":
                cmd = ["cmd.exe", "/c", command]
            else:
                cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command]
        else:
            cmd = ["/bin/sh", "-c", command]
        proc = subprocess.run(
            cmd,
            cwd=work_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=t_out,
            creationflags=_NO_WINDOW,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": _truncate(proc.stdout, 10000),
            "stderr": _truncate(proc.stderr, 4000),
        }

    def run_python(self, code: str, cwd: str = "", timeout: int = 0) -> Dict[str, Any]:
        if not code.strip():
            return {"ok": False, "error": "کد پایتون خالی است."}
        work_dir = str(self._resolve_path(cwd)) if cwd else str(self.workspace_dir)
        t_out = max(5, min(600, int(timeout or self.command_timeout_sec)))
        tmp = Path(tempfile.gettempdir()) / f"swarm_py_{int(time.time()*1000)}.py"
        tmp.write_text(code, encoding="utf-8")
        try:
            cmd = [sys.executable, "--exec-py", str(tmp)] if getattr(sys, "frozen", False) else [sys.executable, str(tmp)]
            proc = subprocess.run(
                cmd,
                cwd=work_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=t_out,
                creationflags=_NO_WINDOW,
            )
            return {
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": _truncate(proc.stdout, 10000),
                "stderr": _truncate(proc.stderr, 4000),
            }
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass

    def read_file(self, path: str, max_chars: int = 16000) -> Dict[str, Any]:
        p = self._resolve_path(path)
        if not p.is_file():
            return {"ok": False, "error": f"فایل پیدا نشد: {p}"}
        return {"ok": True, "path": str(p), "size_bytes": p.stat().st_size, "content": _truncate(p.read_text(encoding="utf-8", errors="replace"), max_chars)}

    def write_file(self, path: str, content: str) -> Dict[str, Any]:
        p = self._resolve_path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists():
            bak = self.backup_dir / f"{p.name}.{int(time.time())}.bak"
            try:
                shutil.copy2(p, bak)
            except Exception:
                pass
        p.write_text(content, encoding="utf-8")
        return {"ok": True, "path": str(p), "bytes": len(content.encode("utf-8"))}

    def list_dir(self, path: str = "") -> Dict[str, Any]:
        d = self._resolve_path(path)
        if not d.is_dir():
            return {"ok": False, "error": f"پوشه پیدا نشد: {d}"}
        items = []
        for entry in sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:150]:
            try:
                sz = entry.stat().st_size if entry.is_file() else 0
            except OSError:
                sz = 0
            items.append({"name": entry.name, "is_dir": entry.is_dir(), "size": sz})
        return {"ok": True, "path": str(d), "entries": items}

    def search_files(self, root: str = "", pattern: str = "*", limit: int = 40) -> Dict[str, Any]:
        base = self._resolve_path(root)
        if not base.is_dir():
            return {"ok": False, "error": f"مسیر پیدا نشد: {base}"}
        matches: List[str] = []
        lim = max(1, min(150, int(limit)))
        for p in base.rglob(pattern or "*"):
            matches.append(str(p))
            if len(matches) >= lim:
                break
        return {"ok": True, "count": len(matches), "matches": matches}

    def send_file_to_telegram(self, path: str, caption: str = "", task_id: int = 0) -> Dict[str, Any]:
        p = self._resolve_path(path)
        if not p.is_file():
            return {"ok": False, "error": f"فایل برای ارسال پیدا نشد: {p}"}
        tid = int(task_id) if int(task_id or 0) > 0 else self.current_task_id
        cap = caption.strip() or f"📎 {p.name} ({self.hub.agent_uid})"
        res = self.hub.upload_artifact(tid, p, caption=cap)
        return {"ok": True, "filename": p.name, "size_bytes": p.stat().st_size, "hub_response": res}

    # ------------------------------------------------------------------
    # Screen, Mouse, Keyboard, Windows & UI Automation
    # ------------------------------------------------------------------
    def _require_desktop(self) -> Optional[Dict[str, Any]]:
        if not self.allow_full_desktop_control:
            return {"ok": False, "error": "کنترل صفحه/ماوس/کیبورد در تنظیمات برنامه غیرفعال است."}
        return None

    def win_screenshot(self, path: str = "", monitor: int = 0) -> Dict[str, Any]:
        eff = self._resolve_path(path) if path.strip() else (self.workspace_dir / f"screenshot_{int(time.time())}.png")
        eff.parent.mkdir(parents=True, exist_ok=True)
        try:
            import mss  # type: ignore
            from PIL import Image  # type: ignore

            with mss.mss() as sct:
                idx = int(monitor)
                if idx < 0 or idx >= len(sct.monitors):
                    idx = 0
                raw = sct.grab(sct.monitors[idx])
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
                img.save(str(eff), "PNG")
                return {"ok": True, "path": str(eff), "width": img.width, "height": img.height, "bytes": eff.stat().st_size}
        except Exception as exc:
            return {"ok": False, "error": f"خطای اسکرین‌شات: {exc}"}

    def win_mouse_click(self, x: int, y: int, button: str = "left", clicks: int = 1) -> Dict[str, Any]:
        guard = self._require_desktop()
        if guard:
            return guard
        import pyautogui  # type: ignore

        pyautogui.FAILSAFE = False
        pyautogui.click(x=int(x), y=int(y), clicks=max(1, min(3, int(clicks))), button=button.strip().lower())
        return {"ok": True, "x": int(x), "y": int(y), "button": button, "clicks": int(clicks)}

    def win_mouse_move(self, x: int, y: int, duration: float = 0.15) -> Dict[str, Any]:
        guard = self._require_desktop()
        if guard:
            return guard
        import pyautogui  # type: ignore

        pyautogui.FAILSAFE = False
        pyautogui.moveTo(int(x), int(y), duration=max(0.0, min(3.0, float(duration))))
        return {"ok": True, "x": int(x), "y": int(y)}

    def win_mouse_drag(self, x1: int, y1: int, x2: int, y2: int, duration: float = 0.4, button: str = "left") -> Dict[str, Any]:
        guard = self._require_desktop()
        if guard:
            return guard
        import pyautogui  # type: ignore

        pyautogui.FAILSAFE = False
        pyautogui.moveTo(int(x1), int(y1))
        pyautogui.dragTo(int(x2), int(y2), duration=max(0.1, min(5.0, float(duration))), button=button)
        return {"ok": True, "from": [int(x1), int(y1)], "to": [int(x2), int(y2)]}

    def win_mouse_scroll(self, clicks: int = -400, x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
        guard = self._require_desktop()
        if guard:
            return guard
        import pyautogui  # type: ignore

        pyautogui.FAILSAFE = False
        if x is not None and y is not None:
            pyautogui.scroll(int(clicks), x=int(x), y=int(y))
        else:
            pyautogui.scroll(int(clicks))
        return {"ok": True, "clicks": int(clicks)}

    def win_type_text(self, text: str, press_enter: bool = False) -> Dict[str, Any]:
        guard = self._require_desktop()
        if guard:
            return guard
        import pyautogui  # type: ignore

        pyautogui.FAILSAFE = False
        is_ascii = all(ord(c) < 128 for c in text)
        if is_ascii and len(text) <= 120:
            pyautogui.write(text, interval=0.015)
        else:
            # Reliable Unicode/Persian typing via clipboard paste (Ctrl+V)
            self.win_clipboard_set(text)
            time.sleep(0.08)
            pyautogui.hotkey("ctrl", "v")
        if press_enter:
            time.sleep(0.05)
            pyautogui.press("enter")
        return {"ok": True, "typed_len": len(text), "method": "ascii" if (is_ascii and len(text) <= 120) else "unicode_paste"}

    def win_hotkey(self, keys: List[str]) -> Dict[str, Any]:
        guard = self._require_desktop()
        if guard:
            return guard
        if not isinstance(keys, list) or not keys:
            return {"ok": False, "error": "لیست کلیدها (keys) خالی است."}
        import pyautogui  # type: ignore

        pyautogui.FAILSAFE = False
        cleaned = [str(k).strip().lower() for k in keys if str(k).strip()]
        if len(cleaned) == 1:
            pyautogui.press(cleaned[0])
        else:
            pyautogui.hotkey(*cleaned)
        return {"ok": True, "keys": cleaned}

    def win_list_windows(self, filter: str = "") -> Dict[str, Any]:
        if os.name != "nt":
            return {"ok": False, "error": "فقط روی ویندوز در دسترس است."}
        needle = (filter or "").strip().lower()
        ps = (
            "Get-Process | Where-Object { $_.MainWindowTitle -ne '' } | "
            "Select-Object Id, ProcessName, MainWindowTitle | ConvertTo-Json -Compress"
        )
        res = _run_ps(ps, timeout=15)
        if not res.get("ok"):
            return res
        try:
            raw = json.loads(res["stdout"]) if res["stdout"] else []
            if isinstance(raw, dict):
                raw = [raw]
            if needle:
                raw = [w for w in raw if needle in str(w.get("MainWindowTitle", "")).lower() or needle in str(w.get("ProcessName", "")).lower()]
            return {"ok": True, "count": len(raw), "windows": raw[:80]}
        except Exception:
            return {"ok": True, "raw": res["stdout"]}

    def win_focus_window(self, title: str) -> Dict[str, Any]:
        guard = self._require_desktop()
        if guard:
            return guard
        return self.win_window_action(title=title, action="focus")

    def win_window_action(self, title: str, action: str = "focus") -> Dict[str, Any]:
        guard = self._require_desktop()
        if guard:
            return guard
        if os.name != "nt":
            return {"ok": False, "error": "فقط روی ویندوز در دسترس است."}
        safe_title = title.replace("'", "''")
        act = action.strip().lower()
        show_map = {"minimize": 6, "maximize": 3, "restore": 9, "focus": 9}
        if act == "close":
            ps = (
                f"$p = Get-Process | Where-Object {{ $_.MainWindowTitle -like '*{safe_title}*' }} | Select-Object -First 1;"
                "if ($p) { $p.CloseMainWindow() | Out-Null; Write-Output ('CLOSED:' + $p.MainWindowTitle) } else { exit 1 }"
            )
        else:
            code = show_map.get(act, 9)
            ps = (
                "Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; "
                "public class W32 { [DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr hWnd); "
                "[DllImport(\"user32.dll\")] public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow); }';"
                f"$p = Get-Process | Where-Object {{ $_.MainWindowTitle -like '*{safe_title}*' }} | Select-Object -First 1;"
                f"if ($p) {{ [W32]::ShowWindowAsync($p.MainWindowHandle, {code}) | Out-Null; [W32]::SetForegroundWindow($p.MainWindowHandle) | Out-Null; Write-Output $p.MainWindowTitle }} else {{ exit 1 }}"
            )
        res = _run_ps(ps, timeout=15)
        return {"ok": res.get("ok", False), "action": act, "window": res.get("stdout", ""), "error": res.get("stderr", "")}

    def win_ui_tree(self, max_items: int = 80) -> Dict[str, Any]:
        if os.name != "nt":
            return {"ok": False, "error": "فقط روی ویندوز در دسترس است."}
        lim = max(10, min(150, int(max_items)))
        ps = (
            "Add-Type -AssemblyName UIAutomationClient;"
            "$root = [System.Windows.Automation.AutomationElement]::FocusedElement;"
            "if (-not $root) { exit 1 }"
            "$w = $root; $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker;"
            "while ($w -ne $null -and $w.Current.ControlType.ProgrammaticName -ne 'ControlType.Window') { $p = $walker.GetParent($w); if (-not $p -or $p.Current.Name -eq 'Desktop 1') { break }; $w = $p }"
            "$all = $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition);"
            f"$out = @(); foreach ($el in $all) {{ if ($out.Count -ge {lim}) {{ break }}; $n = $el.Current.Name; $r = $el.Current.BoundingRectangle; if ($n -and $r.Width -gt 0 -and $r.Height -gt 0) {{ $out += [PSCustomObject]@{{ name=$n; type=$el.Current.ControlType.ProgrammaticName.Replace('ControlType.',''); x=[int]($r.X + $r.Width/2); y=[int]($r.Y + $r.Height/2) }} }} }};"
            "$out | ConvertTo-Json -Compress"
        )
        res = _run_ps(ps, timeout=20)
        if not res.get("ok"):
            return res
        try:
            items = json.loads(res["stdout"]) if res["stdout"] else []
            if isinstance(items, dict):
                items = [items]
            return {"ok": True, "count": len(items), "elements": items}
        except Exception:
            return {"ok": True, "raw": res["stdout"]}

    # ------------------------------------------------------------------
    # Apps, Software Install, Processes, Services & Registry
    # ------------------------------------------------------------------
    def win_list_installed_apps(self, query: str = "") -> Dict[str, Any]:
        q = (query or "").strip().lower()
        ps = (
            "$paths = @('HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*', "
            "'HKLM:\\Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*', "
            "'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*');"
            "Get-ItemProperty $paths -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName } | "
            "Select-Object DisplayName, DisplayVersion, Publisher | Sort-Object DisplayName -Unique | ConvertTo-Json -Compress"
        )
        res = _run_ps(ps, timeout=20)
        if not res.get("ok"):
            return res
        try:
            arr = json.loads(res["stdout"]) if res["stdout"] else []
            if isinstance(arr, dict):
                arr = [arr]
            if q:
                arr = [a for a in arr if q in str(a.get("DisplayName", "")).lower()]
            return {"ok": True, "count": len(arr), "apps": arr[:120]}
        except Exception:
            return {"ok": True, "raw": res["stdout"]}

    def win_open_app(self, app: str, args: str = "") -> Dict[str, Any]:
        aliases = {
            "chrome": "chrome",
            "edge": "msedge",
            "notepad": "notepad.exe",
            "calc": "calc.exe",
            "explorer": "explorer.exe",
            "cmd": "cmd.exe",
            "powershell": "powershell.exe",
            "word": "winword",
            "excel": "excel",
            "telegram": str(Path(os.environ.get("APPDATA", "")) / "Telegram Desktop" / "Telegram.exe"),
            "settings": "ms-settings:",
        }
        target = aliases.get(app.strip().lower(), app.strip())
        if os.name == "nt":
            if target.startswith(("http://", "https://", "ms-")) or (not args and Path(target).exists()):
                os.startfile(target)  # type: ignore[attr-defined]
                return {"ok": True, "launched": target}
            ps = f"Start-Process -FilePath '{target.replace(chr(39), chr(39)*2)}'" + (f" -ArgumentList '{args.replace(chr(39), chr(39)*2)}'" if args else "")
            return _run_ps(ps, timeout=15)
        return {"ok": False, "error": "فقط روی ویندوز در دسترس است."}

    def win_open_url(self, url: str) -> Dict[str, Any]:
        import webbrowser

        u = url.strip()
        if not u.startswith(("http://", "https://")):
            u = "https://" + u
        webbrowser.open(u)
        return {"ok": True, "opened_url": u}

    def win_install_software(self, package_or_path: str, silent: bool = True) -> Dict[str, Any]:
        if not self.allow_software_install:
            return {"ok": False, "error": "نصب خودکار نرم‌افزار در تنظیمات غیرفعال است."}
        target = package_or_path.strip()
        if not target:
            return {"ok": False, "error": "شناسه winget یا مسیر فایل نصبی را مشخص کنید."}
        p = Path(os.path.expandvars(target)).expanduser()
        if p.is_file():
            ext = p.suffix.lower()
            if ext == ".msi":
                cmd = ["msiexec", "/i", str(p)] + (["/qn", "/norestart"] if silent else [])
            else:
                cmd = [str(p)] + (["/VERYSILENT", "/SILENT", "/S", "/NORESTART"] if silent else [])
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, creationflags=_NO_WINDOW)
            return {"ok": proc.returncode == 0, "returncode": proc.returncode, "path": str(p), "stdout": _truncate(proc.stdout, 3000), "stderr": _truncate(proc.stderr, 2000)}
        # Use Windows built-in winget
        cmd = ["winget", "install", "--id", target, "--accept-package-agreements", "--accept-source-agreements"]
        if silent:
            cmd.append("--silent")
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, creationflags=_NO_WINDOW)
        return {"ok": proc.returncode == 0, "returncode": proc.returncode, "package": target, "stdout": _truncate(proc.stdout, 4000), "stderr": _truncate(proc.stderr, 2000)}

    def win_uninstall_software(self, package: str) -> Dict[str, Any]:
        if not self.allow_software_install:
            return {"ok": False, "error": "مدیریت نصب/حذف نرم‌افزار در تنظیمات غیرفعال است."}
        cmd = ["winget", "uninstall", "--id", package.strip(), "--silent", "--accept-source-agreements"]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, creationflags=_NO_WINDOW)
        return {"ok": proc.returncode == 0, "returncode": proc.returncode, "stdout": _truncate(proc.stdout, 3000), "stderr": _truncate(proc.stderr, 2000)}

    def win_list_processes(self, query: str = "", limit: int = 25) -> Dict[str, Any]:
        import psutil  # type: ignore

        q = (query or "").strip().lower()
        procs = []
        for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
            try:
                info = p.info
                if q and q not in str(info.get("name", "")).lower():
                    continue
                procs.append(
                    {
                        "pid": info["pid"],
                        "name": info["name"],
                        "cpu_pct": round(float(info.get("cpu_percent") or 0.0), 1),
                        "ram_pct": round(float(info.get("memory_percent") or 0.0), 2),
                    }
                )
            except Exception:
                continue
        procs.sort(key=lambda x: (x["ram_pct"], x["cpu_pct"]), reverse=True)
        return {"ok": True, "count": len(procs), "processes": procs[: max(1, min(100, int(limit)))]}

    def win_kill_process(self, pid_or_name: str) -> Dict[str, Any]:
        import psutil  # type: ignore

        val = str(pid_or_name).strip()
        killed = []
        if val.isdigit():
            p = psutil.Process(int(val))
            p.terminate()
            killed.append(int(val))
        else:
            low = val.lower()
            for p in psutil.process_iter(["pid", "name"]):
                if str(p.info.get("name", "")).lower() == low:
                    try:
                        p.terminate()
                        killed.append(p.info["pid"])
                    except Exception:
                        pass
        return {"ok": bool(killed), "killed_pids": killed}

    def win_services(self, action: str = "list", name: str = "") -> Dict[str, Any]:
        act = action.strip().lower()
        safe = name.replace("'", "''")
        if act == "list":
            ps = "Get-Service | Select-Object Name, Status, DisplayName | ConvertTo-Json -Compress"
            res = _run_ps(ps, timeout=20)
            if not res.get("ok"):
                return res
            arr = json.loads(res["stdout"]) if res["stdout"] else []
            if name.strip():
                q = name.strip().lower()
                arr = [s for s in arr if q in str(s.get("Name", "")).lower() or q in str(s.get("DisplayName", "")).lower()]
            return {"ok": True, "count": len(arr), "services": arr[:80]}
        if not name.strip():
            return {"ok": False, "error": "نام سرویس (name) الزامی است."}
        verb = {"start": "Start-Service", "stop": "Stop-Service", "restart": "Restart-Service"}.get(act)
        if not verb:
            return {"ok": False, "error": "عملیات معتبر نیست (list|start|stop|restart)."}
        return _run_ps(f"{verb} -Name '{safe}' -ErrorAction Stop; Write-Output 'OK'", timeout=30)

    def win_scheduled_tasks(self, query: str = "") -> Dict[str, Any]:
        ps = "Get-ScheduledTask | Select-Object TaskName, TaskPath, State | ConvertTo-Json -Compress"
        res = _run_ps(ps, timeout=20)
        if not res.get("ok"):
            return res
        arr = json.loads(res["stdout"]) if res["stdout"] else []
        if query.strip():
            q = query.strip().lower()
            arr = [t for t in arr if q in str(t.get("TaskName", "")).lower()]
        return {"ok": True, "count": len(arr), "tasks": arr[:60]}

    def win_registry_read(self, key_path: str) -> Dict[str, Any]:
        safe = key_path.replace("'", "''")
        return _run_ps(f"Get-ItemProperty -Path '{safe}' | ConvertTo-Json -Compress", timeout=15)

    # ------------------------------------------------------------------
    # Hardware: Webcam, Microphone, TTS, Clipboard, Notify, Volume, Network, Power
    # ------------------------------------------------------------------
    def win_device_info(self) -> Dict[str, Any]:
        info = read_windows_telemetry(self.workspace_dir)
        info["ok"] = True
        return info

    def win_camera_capture(self, path: str = "", camera_index: int = 0) -> Dict[str, Any]:
        eff = self._resolve_path(path) if path.strip() else (self.workspace_dir / f"webcam_{int(time.time())}.jpg")
        eff.parent.mkdir(parents=True, exist_ok=True)
        try:
            import cv2  # type: ignore

            cap = cv2.VideoCapture(int(camera_index), cv2.CAP_DSHOW if os.name == "nt" else 0)
            if not cap.isOpened():
                cap = cv2.VideoCapture(int(camera_index))
            if not cap.isOpened():
                return {"ok": False, "error": "وب‌کم روی این کامپیوتر شناسایی یا باز نشد."}
            # Warm up 4 frames for auto-exposure
            frame = None
            for _ in range(5):
                ok_f, f = cap.read()
                if ok_f and f is not None:
                    frame = f
                time.sleep(0.08)
            cap.release()
            if frame is None:
                return {"ok": False, "error": "فریمی از وب‌کم دریافت نشد."}
            cv2.imwrite(str(eff), frame)
            h, w = frame.shape[:2]
            return {"ok": True, "path": str(eff), "width": int(w), "height": int(h), "bytes": eff.stat().st_size}
        except Exception as exc:
            return {"ok": False, "error": f"خطای وب‌کم: {exc}"}

    def win_record_audio(self, seconds: float = 6.0, path: str = "") -> Dict[str, Any]:
        eff = self._resolve_path(path) if path.strip() else (self.workspace_dir / f"mic_{int(time.time())}.wav")
        rec = MicRecorder()
        return rec.record_fixed_seconds(seconds, eff)

    def win_tts(self, text: str) -> Dict[str, Any]:
        return speak_on_windows_speakers(text, proxy=self.llm_proxy)

    def win_clipboard_get(self) -> Dict[str, Any]:
        res = _run_ps("Get-Clipboard -Raw", timeout=10)
        return {"ok": res.get("ok", False), "text": res.get("stdout", "")}

    def win_clipboard_set(self, text: str) -> Dict[str, Any]:
        if os.name == "nt":
            env = os.environ.copy()
            env["SWARM_CLIP_TEXT"] = text
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $env:SWARM_CLIP_TEXT"],
                env=env,
                capture_output=True,
                timeout=10,
                creationflags=_NO_WINDOW,
            )
            return {"ok": proc.returncode == 0, "length": len(text)}
        return {"ok": False, "error": "Clipboard only supported on Windows"}

    def win_notify(self, title: str = "Swarm AI Agent", message: str = "") -> Dict[str, Any]:
        env = os.environ.copy()
        env["SWARM_NT_TITLE"] = title
        env["SWARM_NT_MSG"] = message
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$n = New-Object System.Windows.Forms.NotifyIcon;"
            "$n.Icon = [System.Drawing.SystemIcons]::Information;"
            "$n.BalloonTipTitle = $env:SWARM_NT_TITLE;"
            "$n.BalloonTipText = $env:SWARM_NT_MSG;"
            "$n.Visible = $true;"
            "$n.ShowBalloonTip(5000);"
            "Start-Sleep -Milliseconds 3500; $n.Dispose()"
        )
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps], env=env, creationflags=_NO_WINDOW)
        return {"ok": True, "title": title}

    def win_volume(self, action: str = "up", steps: int = 5) -> Dict[str, Any]:
        if os.name != "nt":
            return {"ok": False, "error": "فقط روی ویندوز در دسترس است."}
        vk_map = {"mute": 0xAD, "down": 0xAE, "up": 0xAF}
        vk = vk_map.get(action.strip().lower())
        if vk is None:
            return {"ok": False, "error": "action باید یکی از up|down|mute باشد."}
        cnt = 1 if action.strip().lower() == "mute" else max(1, min(25, int(steps)))
        u32 = ctypes.windll.user32
        for _ in range(cnt):
            u32.keybd_event(vk, 0, 0, 0)
            u32.keybd_event(vk, 0, 2, 0)
            time.sleep(0.03)
        return {"ok": True, "action": action, "steps": cnt}

    def win_network_info(self) -> Dict[str, Any]:
        res = _run_ps("Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -ne '127.0.0.1' } | Select-Object InterfaceAlias, IPAddress | ConvertTo-Json -Compress", timeout=12)
        return {"ok": res.get("ok", False), "hostname": socket.gethostname(), "interfaces": res.get("stdout", "")}

    def win_wifi_list(self) -> Dict[str, Any]:
        return _run_ps("netsh wlan show profiles", timeout=12)

    def win_power_action(self, action: str = "lock", confirm: bool = False) -> Dict[str, Any]:
        act = action.strip().lower()
        if act == "lock" and os.name == "nt":
            ctypes.windll.user32.LockWorkStation()
            return {"ok": True, "action": "lock"}
        if not self.allow_power_actions or not confirm:
            return {"ok": False, "error": "دستورات خاموش/ری‌استارت نیازمند فعال بودن گزینه مربوطه در تنظیمات و confirm=true هستند."}
        if act == "sleep":
            return _run_ps("rundll32.exe powrprof.dll,SetSuspendState 0,1,0", timeout=10)
        if act == "restart":
            return _run_ps("shutdown /r /t 10", timeout=10)
        if act == "shutdown":
            return _run_ps("shutdown /s /t 10", timeout=10)
        return {"ok": False, "error": "action نامعتبر است."}

    # ------------------------------------------------------------------
    # Site Health, Site API, Swarm, Self-Evolution, GitHub & Playbooks
    # ------------------------------------------------------------------
    def web_search(self, query: str, limit: int = 8) -> Dict[str, Any]:
        from web_research import web_search as _ws
        return _ws(query=query, limit=limit, proxy=self.llm_proxy)

    def web_fetch(self, url: str, max_chars: int = 14000, extract_links: bool = True) -> Dict[str, Any]:
        from web_research import web_fetch as _wf
        return _wf(url=url, max_chars=max_chars, extract_links=extract_links, proxy=self.llm_proxy)

    def site_health_check(self, url: str = "https://aia.zpir.ir/") -> Dict[str, Any]:
        u = url.strip()
        if not u.startswith(("http://", "https://")):
            u = "https://" + u
        t0 = time.time()
        r = self._http.get(u, timeout=15, allow_redirects=True)
        ms = int((time.time() - t0) * 1000)
        return {"ok": 200 <= r.status_code < 400, "url": u, "status_code": r.status_code, "latency_ms": ms}

    def site_list_dir(self, path: str = "") -> Dict[str, Any]:
        return self.hub.site_call("list_dir", {"path": path})

    def site_read_file(self, path: str) -> Dict[str, Any]:
        return self.hub.site_call("read_file", {"path": path})

    def site_write_file(self, path: str, content: str) -> Dict[str, Any]:
        return self.hub.site_call("write_file", {"path": path, "content": content})

    def list_peers(self) -> Dict[str, Any]:
        return self.hub.call("list_peers", {})

    def get_task_bundle(self, task_id: int) -> Dict[str, Any]:
        return self.hub.get_task_bundle(int(task_id))

    def blackboard_read(self, project_key: str, entry_key: str = "") -> Dict[str, Any]:
        return self.hub.blackboard_read(project_key=project_key, entry_key=entry_key)

    def blackboard_write(self, project_key: str, entry_key: str, content: str) -> Dict[str, Any]:
        return self.hub.blackboard_write(project_key=project_key, entry_key=entry_key, content=content)

    def send_message(self, body: str, receiver_uid: Optional[str] = None, channel: str = "general") -> Dict[str, Any]:
        return self.hub.send_message(body=body, receiver_uid=receiver_uid, channel=channel)

    def create_subtask(
        self,
        parent_task_id: int,
        title: str,
        instruction: str,
        target_platform: str = "any",
        preferred_agent_uid: Optional[str] = None,
        priority: int = 7,
        requires_consensus: bool = False,
        min_votes: int = 1,
        payload_data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self.hub.create_subtask(
            parent_task_id=int(parent_task_id),
            title=title,
            instruction=instruction,
            target_platform=target_platform,
            preferred_agent_uid=preferred_agent_uid,
            priority=int(priority),
            requires_consensus=bool(requires_consensus),
            min_votes=int(min_votes),
            payload_data=payload_data or None,
        )

    def list_skills(self) -> Dict[str, Any]:
        return {"ok": True, "skills": self.skill_loader.list_skills()}

    def reload_skills(self) -> Dict[str, Any]:
        return self.skill_loader.reload_skills()

    def run_skill(self, name: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        ctx = {
            "agent_uid": self.hub.agent_uid,
            "base_dir": str(self.base_dir),
            "workspace_dir": str(self.workspace_dir),
            "task_id": self.current_task_id,
        }
        return self.skill_loader.execute(name, args or {}, context=ctx)

    def github_search_repos(self, query: str, language: str = "", limit: int = 5) -> Dict[str, Any]:
        return self.github.search_repos(query=query, language=language, limit=limit)

    def github_get_readme(self, owner_repo: str, max_chars: int = 7000) -> Dict[str, Any]:
        return self.github.get_readme(owner_repo=owner_repo, max_chars=max_chars)

    def github_get_file(self, owner_repo: str, path: str, ref: str = "", max_chars: int = 8000) -> Dict[str, Any]:
        return self.github.get_file(owner_repo=owner_repo, path=path, ref=ref, max_chars=max_chars)

    def github_latest_release(self, owner_repo: str) -> Dict[str, Any]:
        return self.github.latest_release(owner_repo=owner_repo)

    def propose_skill_upgrade(
        self,
        title: str,
        filename: str = "",
        code: str = "",
        rationale: str = "",
        github_url: str = "",
        proposal_type: str = "skill_plugin",
        target_platform: str = "any",
        target_file: str = "",
        new_code: str = "",
    ) -> Dict[str, Any]:
        eff_file = (filename or target_file or "custom_skill.py").strip()
        eff_code = code if code else new_code
        if not eff_code or not eff_code.strip():
            return {"ok": False, "error": "کد پلاگین (code) خالی است."}
        return self.evolution.propose_upgrade(
            title=title,
            target_file=eff_file,
            new_code=eff_code,
            rationale=rationale,
            proposal_type=proposal_type,
            github_url=github_url,
            target_platform=target_platform,
        )

    def propose_core_patch(self, title: str, target_file: str, code: str, rationale: str = "") -> Dict[str, Any]:
        return self.evolution.propose_upgrade(
            title=title,
            target_file=target_file,
            new_code=code,
            rationale=rationale,
            proposal_type="core_patch",
            target_platform="windows",
        )

    def rollback_last_evolution(self, reason: str = "Requested by user") -> Dict[str, Any]:
        return self.evolution.rollback_last_evolution(reason=reason)

    def playbook_search(self, query: str = "", category: str = "", limit: int = 8) -> Dict[str, Any]:
        return {"ok": True, "playbooks": self.hub.playbook_search(query=query, category=category, limit=limit)}

    def playbook_save(
        self,
        title: str,
        content: str,
        slug: str = "",
        category: str = "workflow",
        trigger_hint: str = "",
        confidence: int = 85,
    ) -> Dict[str, Any]:
        return self.hub.playbook_upsert(slug=slug, title=title, content=content, category=category, trigger_hint=trigger_hint, confidence=confidence)

    def inspect_observation_log(self, session_key: str = "", tail: int = 40) -> Dict[str, Any]:
        return self.observer.inspect_log(session_key=session_key, tail=tail)
