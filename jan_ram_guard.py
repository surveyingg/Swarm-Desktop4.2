"""Zero-Dependency System RAM, Disk & Jan Local Model Memory Guard (Phase 9).

- Uses ctypes GlobalMemoryStatusEx on Windows and /proc/meminfo on Linux/Android (NO psutil required).
- Tracks disk free space on the agent drive via shutil.disk_usage.
- Queries Jan Local API Server (127.0.0.1:1337) and attempts safe idle model unload
  when laptop RAM exceeds the configured threshold (default 86%).
"""

from __future__ import annotations

import ctypes
import logging
import platform
import shutil
from pathlib import Path
from typing import Any, Dict, List

import requests

logger = logging.getLogger("swarm.ram_guard")


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def read_system_memory() -> Dict[str, Any]:
    """Reads total/available RAM and usage percentage without external packages."""
    sys_name = platform.system().lower()
    if sys_name == "windows":
        try:
            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total_gb = round(stat.ullTotalPhys / (1024 ** 3), 2)
                free_gb = round(stat.ullAvailPhys / (1024 ** 3), 2)
                return {
                    "ok": True,
                    "ram_pct": int(stat.dwMemoryLoad),
                    "ram_total_gb": total_gb,
                    "ram_free_gb": free_gb,
                }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
    else:
        try:
            meminfo = Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore")
            kv: Dict[str, int] = {}
            for line in meminfo.splitlines():
                parts = line.split(":")
                if len(parts) == 2:
                    num = parts[1].strip().split()[0]
                    if num.isdigit():
                        kv[parts[0].strip()] = int(num)
            total_kb = kv.get("MemTotal", 0)
            avail_kb = kv.get("MemAvailable", kv.get("MemFree", 0))
            if total_kb > 0:
                used_pct = int(round(((total_kb - avail_kb) / total_kb) * 100))
                return {
                    "ok": True,
                    "ram_pct": used_pct,
                    "ram_total_gb": round(total_kb / (1024 ** 2), 2),
                    "ram_free_gb": round(avail_kb / (1024 ** 2), 2),
                }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
    return {"ok": False, "error": "Unsupported OS for stdlib RAM probe"}


def read_disk_health(path: Path) -> Dict[str, Any]:
    try:
        u = shutil.disk_usage(str(path))
        total_gb = round(u.total / (1024 ** 3), 2)
        free_gb = round(u.free / (1024 ** 3), 2)
        used_pct = round((u.used / u.total) * 100, 1) if u.total else 0.0
        return {
            "ok": True,
            "path": str(path),
            "disk_total_gb": total_gb,
            "disk_free_gb": free_gb,
            "disk_used_pct": used_pct,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


class JanRamGuard:
    def __init__(
        self,
        base_dir: Path,
        jan_base_url: str = "http://127.0.0.1:1337/v1",
        jan_api_key: str = "jan-local",
        ram_unload_threshold_pct: int = 86,
        enabled: bool = True,
    ) -> None:
        self.base_dir = base_dir
        self.jan_base_url = jan_base_url.rstrip("/")
        self.jan_api_key = jan_api_key
        self.ram_unload_threshold_pct = int(ram_unload_threshold_pct)
        self.enabled = bool(enabled)
        self.session = requests.Session()
        self.session.trust_env = False

    def snapshot(self) -> Dict[str, Any]:
        mem = read_system_memory()
        disk = read_disk_health(self.base_dir)
        out: Dict[str, Any] = {"ok": True, "memory": mem, "disk": disk}
        if mem.get("ok"):
            out["ram_pct"] = mem["ram_pct"]
            out["ram_free_gb"] = mem["ram_free_gb"]
        if disk.get("ok"):
            out["disk_free_gb"] = disk["disk_free_gb"]
            out["disk_used_pct"] = disk["disk_used_pct"]
        return out

    def check_jan_status(self) -> Dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.jan_api_key}"} if self.jan_api_key else {}
        try:
            resp = self.session.get(f"{self.jan_base_url}/models", headers=headers, timeout=4)
            if not resp.ok:
                return {"ok": False, "running": True, "status_code": resp.status_code}
            data = resp.json()
            models = [m.get("id") for m in data.get("data", []) if isinstance(m, dict)]
            return {"ok": True, "running": True, "models_count": len(models), "models": models}
        except Exception:
            return {"ok": True, "running": False, "models_count": 0, "models": []}

    def try_unload_jan_models(self) -> Dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.jan_api_key}"} if self.jan_api_key else {}
        status = self.check_jan_status()
        if not status.get("running"):
            return {"ok": True, "unloaded": [], "note": "Jan Local API Server is not running."}

        unloaded: List[str] = []
        root_origin = self.jan_base_url[:-3] if self.jan_base_url.endswith("/v1") else self.jan_base_url
        for model_id in status.get("models", []):
            for endpoint in (
                f"{self.jan_base_url}/models/stop",
                f"{root_origin}/v1/models/stop",
            ):
                try:
                    r = self.session.post(endpoint, headers=headers, json={"model": model_id}, timeout=4)
                    if r.ok:
                        unloaded.append(str(model_id))
                        break
                except Exception:
                    continue
        return {"ok": True, "unloaded": unloaded, "jan_running": True}

    def guard_tick(self, is_busy: bool = False) -> Dict[str, Any]:
        snap = self.snapshot()
        ram_pct = snap.get("ram_pct")
        action_taken = "none"
        if (
            self.enabled
            and not is_busy
            and isinstance(ram_pct, int)
            and ram_pct >= self.ram_unload_threshold_pct
        ):
            res = self.try_unload_jan_models()
            if res.get("unloaded"):
                action_taken = f"unloaded_jan_models:{','.join(res['unloaded'])}"
                logger.warning("High RAM (%d%% >= %d%%) -> %s", ram_pct, self.ram_unload_threshold_pct, action_taken)
        snap["guard_action"] = action_taken
        return snap
