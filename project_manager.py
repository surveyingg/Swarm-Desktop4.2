"""Windows Isolated Project Manager (%USERPROFILE%\Downloads\agent\<project_name>\) — Swarm Agent v4.0.

© 2026 Mostafa Abbasi | +989125123036 | surveyigngg@gmail.com
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

COPYRIGHT_FOOTER = "\n---\n© 2026 Mostafa Abbasi | Phone: +989125123036 | Email: surveyigngg@gmail.com\n"


def sanitize_folder_name(raw: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (raw or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(". ")
    if not cleaned:
        cleaned = f"project_{int(datetime.datetime.now().timestamp())}"
    return cleaned[:64]


class WindowsProjectManager:
    def __init__(self, runtime_dir: Path) -> None:
        self.runtime_dir = runtime_dir.resolve()
        self.meta_dir = self.runtime_dir / "projects"
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.meta_dir / "projects_index.json"

    @staticmethod
    def downloads_agent_root() -> Path:
        root = Path.home() / "Downloads" / "agent"
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _load_index(self) -> Dict[str, Any]:
        if not self.index_path.is_file():
            return {"active_id": "", "projects": []}
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("projects"), list):
                return data
        except Exception:
            pass
        return {"active_id": "", "projects": []}

    def _save_index(self, idx: Dict[str, Any]) -> None:
        self.index_path.write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def _enrich(p: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(p)
        pdir = Path(str(p.get("folder_path", "")))
        in_d = pdir / "input"
        out_d = pdir / "output"
        out["input_count"] = sum(1 for f in in_d.iterdir() if f.is_file()) if in_d.is_dir() else 0
        out["output_count"] = sum(1 for f in out_d.iterdir() if f.is_file()) if out_d.is_dir() else 0
        out["exists"] = pdir.is_dir()
        try:
            from smart_exec import get_checkpoint_info
            out["checkpoint"] = get_checkpoint_info(pdir) if pdir.is_dir() else {"can_resume": False, "status": "idle", "step": 0}
        except Exception:
            out["checkpoint"] = {"can_resume": False, "status": "idle", "step": 0}
        return out

    def list_projects(self) -> List[Dict[str, Any]]:
        idx = self._load_index()
        return [self._enrich(p) for p in idx.get("projects", []) if isinstance(p, dict)]

    def get_active_id(self) -> str:
        return str(self._load_index().get("active_id", "")).strip()

    def set_active(self, proj_id: str) -> None:
        idx = self._load_index()
        idx["active_id"] = str(proj_id or "").strip()
        self._save_index(idx)

    def get_active_project(self) -> Optional[Dict[str, Any]]:
        aid = self.get_active_id()
        if not aid:
            return None
        for p in self.list_projects():
            if str(p.get("id", "")) == aid:
                return p
        return None

    def get_by_id(self, proj_id: str) -> Optional[Dict[str, Any]]:
        for p in self.list_projects():
            if str(p.get("id", "")) == proj_id:
                return p
        return None

    def create_project(self, raw_name: str, description: str = "") -> Tuple[Dict[str, Any], str]:
        display = (raw_name or "").strip() or "پروژه جدید"
        safe = sanitize_folder_name(display)
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        try:
            base_dir = self.downloads_agent_root() / safe
            (base_dir / "input").mkdir(parents=True, exist_ok=True)
            (base_dir / "output").mkdir(parents=True, exist_ok=True)
            storage_type = "downloads"
        except OSError:
            base_dir = self.meta_dir / safe
            (base_dir / "input").mkdir(parents=True, exist_ok=True)
            (base_dir / "output").mkdir(parents=True, exist_ok=True)
            storage_type = "appdata"

        mem_file = base_dir / "PROJECT_MEMORY.md"
        if not mem_file.exists():
            desc_txt = description.strip() or "توضیح اولیه ثبت نشده است."
            mem_file.write_text(
                f"# فایل یادآوری کامل پروژه: {display}\n\n"
                f"- **نام پوشه:** `{safe}`\n"
                f"- **مسیر اصلی:** `{base_dir}`\n"
                f"- **تاریخ شروع:** {now}\n"
                f"- **هدف / شرح پروژه:** {desc_txt}\n\n"
                "## ساختار پوشه‌ها\n"
                "- `input/` — داده‌ها، تصاویر و فایل‌های ورودی این پروژه\n"
                "- `output/` — نتایج، گزارش‌ها و فایل‌های خروجی ایجنت برای این پروژه\n\n"
                "## دستورالعمل ایزوله‌سازی برای ایجنت\n"
                "1. پیش از هر اقدام، محتوای همین فایل و فایل‌های پوشه `input/` را بررسی کن.\n"
                "2. تمام خروجی‌ها را فقط در پوشه `output/` همین پروژه ذخیره کن.\n"
                "3. اطلاعات این پروژه را با هیچ پروژه دیگری ترکیب نکن.\n\n"
                "## تاریخچه و گزارش‌های پروژه\n"
                f"- **[{now}] شروع پروژه:** پوشه‌های پروژه، `input` و `output` ایجاد شدند.\n"
                + COPYRIGHT_FOOTER,
                encoding="utf-8",
            )

        idx = self._load_index()
        # Reuse if same folder_path already registered
        for p in idx.get("projects", []):
            if isinstance(p, dict) and str(p.get("folder_path", "")).lower() == str(base_dir).lower():
                idx["active_id"] = p["id"]
                self._save_index(idx)
                return self._enrich(p), f"✅ پروژه «{p['name']}» فعال شد ({base_dir})."

        pid = f"prj_{int(datetime.datetime.now().timestamp() * 1000)}"
        entry = {
            "id": pid,
            "name": display,
            "description": description.strip(),
            "folder_path": str(base_dir),
            "storage_type": storage_type,
            "created_at": now,
            "updated_at": now,
        }
        idx.setdefault("projects", []).append(entry)
        idx["active_id"] = pid
        self._save_index(idx)
        return self._enrich(entry), f"✅ پروژه در مسیر {base_dir} ساخته شد (همراه با PROJECT_MEMORY.md، input و output)."

    def scan_downloads_folder(self) -> int:
        root = self.downloads_agent_root()
        idx = self._load_index()
        projs = idx.setdefault("projects", [])
        seen = {str(p.get("folder_path", "")).lower() for p in projs if isinstance(p, dict)}
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        added = 0
        for d in sorted(root.iterdir()):
            if not d.is_dir() or d.name.startswith("."):
                continue
            (d / "input").mkdir(exist_ok=True)
            (d / "output").mkdir(exist_ok=True)
            mem = d / "PROJECT_MEMORY.md"
            if not mem.exists():
                mem.write_text(f"# فایل یادآوری پروژه: {d.name}\n\n- **مسیر:** `{d}`\n- **واردشده در:** {now}\n{COPYRIGHT_FOOTER}", encoding="utf-8")
            if str(d).lower() not in seen:
                projs.append(
                    {
                        "id": f"prj_{int(datetime.datetime.now().timestamp() * 1000)}_{added}",
                        "name": d.name,
                        "description": "وارد شده از Downloads\\agent",
                        "folder_path": str(d),
                        "storage_type": "downloads",
                        "created_at": now,
                        "updated_at": now,
                    }
                )
                seen.add(str(d).lower())
                added += 1
        self._save_index(idx)
        return added

    def remove_from_list(self, proj_id: str) -> None:
        idx = self._load_index()
        idx["projects"] = [p for p in idx.get("projects", []) if isinstance(p, dict) and str(p.get("id", "")) != proj_id]
        if str(idx.get("active_id", "")) == proj_id:
            idx["active_id"] = ""
        self._save_index(idx)

    def read_memory(self, proj: Dict[str, Any]) -> str:
        f = Path(str(proj.get("folder_path", ""))) / "PROJECT_MEMORY.md"
        return f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""

    def save_memory(self, proj: Dict[str, Any], content: str) -> None:
        f = Path(str(proj.get("folder_path", ""))) / "PROJECT_MEMORY.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content, encoding="utf-8")

    def resolve_input_dir(self, proj: Optional[Dict[str, Any]] = None) -> Path:
        p = proj or self.get_active_project()
        if p:
            d = Path(str(p.get("folder_path", ""))) / "input"
        else:
            d = self.downloads_agent_root() / "عمومی" / "input"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save_bytes_to_input(self, filename: str, data: bytes, proj: Optional[Dict[str, Any]] = None) -> Path:
        in_dir = self.resolve_input_dir(proj)
        safe = sanitize_folder_name(Path(filename).name)
        dest = in_dir / safe
        if dest.exists():
            stamp = datetime.datetime.now().strftime("%H%M%S")
            dest = in_dir / f"{dest.stem}_{stamp}{dest.suffix}"
        dest.write_bytes(data)
        return dest

    def build_prompt_block(self, proj: Optional[Dict[str, Any]]) -> str:
        if not proj:
            return ""
        pdir = Path(str(proj.get("folder_path", "")))
        in_dir = pdir / "input"
        out_dir = pdir / "output"
        in_files = sorted(f.name for f in in_dir.iterdir() if f.is_file())[:30] if in_dir.is_dir() else []
        out_files = sorted(f.name for f in out_dir.iterdir() if f.is_file())[:30] if out_dir.is_dir() else []
        has_state = (pdir / "STATE.json").is_file()
        # If compact STATE.json exists, avoid dumping 3000 chars of Persian markdown to save ~75% tokens!
        mem_tail = "" if has_state else f"خلاصه PROJECT_MEMORY.md:\n{self.read_memory(proj)[-1200:]}\n"
        return (
            f"\n\n[Project: {proj.get('name', '')}]\n"
            f"dir={pdir} | input_files={in_files[:20]} | output_files={out_files[:25]}\n"
            "Rule: Save all generated files strictly inside output/.\n"
            + mem_tail
        )

    def record_activity(self, proj: Optional[Dict[str, Any]], label: str, summary: str, save_filename: str = "") -> None:
        if not proj:
            return
        try:
            pdir = Path(str(proj.get("folder_path", "")))
            out_dir = pdir / "output"
            out_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            old_mem = self.read_memory(proj)
            entry = f"\n- **[{ts}] {label}:** {summary.strip()[:800]}\n"
            self.save_memory(proj, (old_mem or f"# یادآوری پروژه: {proj.get('name', '')}\n") + entry)
            if save_filename:
                (out_dir / save_filename).write_text(f"# {label}\nتاریخ: {ts}\n\n{summary}\n", encoding="utf-8")
        except Exception:
            pass

    @staticmethod
    def open_in_explorer(folder_path: str) -> bool:
        p = Path(folder_path)
        if not p.exists():
            return False
        try:
            if os.name == "nt":
                os.startfile(str(p))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(p)])
            return True
        except Exception:
            return False
