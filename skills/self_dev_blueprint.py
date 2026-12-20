"""Built-in Phase 9 Skill: Inspects Agent Architecture & Generates Safe Self-Development Context."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

SKILL_META = {
    "name": "skill_self_dev_blueprint",
    "version": "1.0.0",
    "description": "بازبینی ساختار فعلی فایل‌ها، پلاگین‌های نصب‌شده و فایل‌های مجاز/قفل‌شده برای خودتوسعه‌دهی ایمن ایجنت",
    "args_schema": "{}",
}

IMMUTABLE = {"config.json", "config.example.json", "watchdog.py", "hub_client.py"}


def run(args: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    base = Path(str(context.get("base_dir") or ".")).resolve()
    py_files: List[Dict[str, Any]] = []
    for p in sorted(base.glob("*.py")):
        py_files.append(
            {
                "file": p.name,
                "size_kb": round(p.stat().st_size / 1024, 1),
                "locked": p.name in IMMUTABLE,
            }
        )
    skills_dir = base / "skills"
    skills = sorted(p.name for p in skills_dir.glob("*.py") if not p.name.startswith("_")) if skills_dir.exists() else []
    return {
        "ok": True,
        "agent_uid": context.get("agent_uid"),
        "base_dir": str(base),
        "core_modules": py_files,
        "installed_skills": skills,
        "rules": [
            "برای قابلیت‌های جدید همیشه پلاگین مستقل در skills/<name>.py با SKILL_META و run(args, context) بساز.",
            "فقط از کتابخانه استاندارد پایتون و requests استفاده کن (بدون psutil یا کتابخانه‌های نصبی).",
            "برای ارسال تغییرات به صف تأیید مدیر از propose_skill_upgrade (یا برای پچ کوچک هسته از propose_core_patch) استفاده کن.",
        ],
    }
