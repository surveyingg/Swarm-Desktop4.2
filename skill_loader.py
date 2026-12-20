"""Dynamic Hot-Reloadable Plugin Manager for Agent Skills (Phase 8).

Plugin Contract (any .py file inside skills/ not starting with '_'):
    SKILL_META = {
        "name": "skill_my_tool",
        "version": "1.0.0",
        "description": "Short Persian/English description",
        "args_schema": '{"url": "https://..."}',
    }
    def run(args: dict, context: dict) -> dict:
        return {"ok": True, ...}
"""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("swarm.skills")


class SkillLoader:
    def __init__(self, skills_dir: Path) -> None:
        self.skills_dir = skills_dir.resolve()
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        self._skills: Dict[str, Dict[str, Any]] = {}
        self.reload_skills()

    def reload_skills(self) -> Dict[str, Any]:
        loaded: Dict[str, Dict[str, Any]] = {}
        errors: List[Dict[str, str]] = []

        for py_file in sorted(self.skills_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            mod_name = f"swarm_dyn_skill_{py_file.stem}"
            try:
                spec = importlib.util.spec_from_file_location(mod_name, str(py_file))
                if not spec or not spec.loader:
                    raise ImportError(f"Could not create module spec for {py_file.name}")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                meta = getattr(module, "SKILL_META", None)
                run_fn = getattr(module, "run", None)
                if not isinstance(meta, dict) or not callable(run_fn):
                    raise ValueError("Missing SKILL_META dict or callable run(args, context).")

                skill_name = str(meta.get("name") or f"skill_{py_file.stem}").strip()
                if not skill_name.startswith("skill_"):
                    skill_name = f"skill_{skill_name}"

                loaded[skill_name] = {
                    "name": skill_name,
                    "file": py_file.name,
                    "path": str(py_file),
                    "version": str(meta.get("version", "1.0")),
                    "description": str(meta.get("description", "")),
                    "args_schema": str(meta.get("args_schema", "{}")),
                    "run": run_fn,
                }
            except Exception as exc:
                logger.warning("Failed loading skill %s: %s", py_file.name, exc)
                errors.append({"file": py_file.name, "error": f"{type(exc).__name__}: {exc}"})

        self._skills = loaded
        logger.info("Loaded %d dynamic skill plugin(s) from %s", len(loaded), self.skills_dir)
        return {
            "ok": True,
            "loaded_count": len(loaded),
            "skills": self.list_skills(),
            "errors": errors,
        }

    def list_skills(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": s["name"],
                "file": s["file"],
                "version": s["version"],
                "description": s["description"],
                "args_schema": s["args_schema"],
            }
            for s in self._skills.values()
        ]

    def has_skill(self, name: str) -> bool:
        return name in self._skills

    def describe_for_prompt(self) -> str:
        if not self._skills:
            return "(فعلاً هیچ پلاگین پویایی در پوشه skills/ فعال نیست)"
        lines = []
        for s in self._skills.values():
            lines.append(f"- {s['name']}: {s['args_schema']} — {s['description']} (v{s['version']})")
        return "\n".join(lines)

    def execute(self, name: str, args: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        skill = self._skills.get(name)
        if not skill:
            return {"ok": False, "error": f"Skill plugin '{name}' not found. Available: {list(self._skills.keys())}"}
        try:
            res = skill["run"](args or {}, context or {})
            if not isinstance(res, dict):
                return {"ok": True, "result": res}
            return res
        except Exception as exc:
            logger.exception("Skill %s crashed: %s", name, exc)
            return {"ok": False, "error": f"Skill '{name}' failed: {type(exc).__name__}: {exc}"}
