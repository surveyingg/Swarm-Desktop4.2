"""Fail-Safe Self-Evolution Engine (Staging -> Compile/Contract Test -> Unified Diff -> Approve -> Backup -> Apply/Rollback).

Security Guardrails:
- Immutable files (config.json, watchdog.py, hub_client.py) can NEVER be modified by self-update.
- New plugins go strictly into skills/<name>.py and hot-reload with ZERO downtime.
- Core patches are limited to an explicit allowlist of non-bootstrap modules, backed up before write,
  and verified by watchdog.py after restart (auto-rollback if heartbeat is not confirmed in 35s).
"""

from __future__ import annotations

import ast
import datetime
import difflib
import json
import logging
import py_compile
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from hub_client import HubClient
from skill_loader import SkillLoader

logger = logging.getLogger("swarm.evolution")

# فایل‌هایی که هرگز اجازه دست‌کاری خودکار ندارند (محافظت ضدخرابی کامل)
IMMUTABLE_FILES = {
    "config.json",
    "config.example.json",
    "watchdog.py",
    "hub_client.py",
}

# فایل‌های هسته‌ای مجاز برای core_patch (فقط پس از تأیید صریح مدیر در داشبورد یا تلگرام/بله)
ALLOWED_CORE_PATCH_FILES = {
    "tools.py",
    "android_tools.py",
    "agent_core.py",
    "task_router.py",
    "llm_router.py",
    "skill_loader.py",
    "github_researcher.py",
    "workflow_observer.py",
    "evolution_engine.py",
}

RESTART_FOR_UPGRADE_EXIT_CODE = 42


class EvolutionEngine:
    def __init__(
        self,
        base_dir: Path,
        hub: HubClient,
        skill_loader: SkillLoader,
        platform_name: str = "windows",
        backup_dir: str = "backups",
    ) -> None:
        self.base_dir = base_dir.resolve()
        self.hub = hub
        self.skill_loader = skill_loader
        self.platform_name = platform_name
        self.staging_dir = (self.base_dir / "staging").resolve()
        self.evo_backup_dir = (self.base_dir / backup_dir / "evolution").resolve()
        self.state_dir = (self.base_dir / "logs").resolve()

        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.evo_backup_dir.mkdir(parents=True, exist_ok=True)
        self.state_dir.mkdir(parents=True, exist_ok=True)

        self.pending_upgrade_file = self.state_dir / "pending_core_upgrade.json"
        self.last_backup_file = self.state_dir / "last_evolution_backup.json"

    def _normalize_target(self, target_file: str, proposal_type: str) -> Tuple[str, Path]:
        clean = target_file.replace("\\", "/").strip().lstrip("/")
        if ".." in clean.split("/"):
            raise ValueError("Path traversal ('..') is forbidden in target_file.")

        if proposal_type in ("skill_plugin", "github_import", "playbook_automation"):
            fname = Path(clean).name
            if not fname.endswith(".py"):
                fname += ".py"
            stem = re.sub(r"[^a-zA-Z0-9_]+", "_", fname[:-3]).strip("_").lower()
            if not stem or not stem[0].isalpha():
                stem = "skill_" + (stem or "plugin")
            stem = stem[:58]
            fname = f"{stem}.py"
            clean = f"skills/{fname}"
            return clean, (self.base_dir / clean).resolve()

        if proposal_type == "core_patch":
            if "/" in clean or clean in IMMUTABLE_FILES or clean not in ALLOWED_CORE_PATCH_FILES:
                raise ValueError(
                    f"File '{clean}' is not in ALLOWED_CORE_PATCH_FILES. Allowed: {sorted(ALLOWED_CORE_PATCH_FILES)}"
                )
            return clean, (self.base_dir / clean).resolve()

        raise ValueError(f"Unsupported proposal_type for code modification: {proposal_type}")

    def _stage_and_test(self, rel_target: str, code: str, is_skill: bool) -> Tuple[bool, str]:
        """Writes code to staging/, validates AST + py_compile + plugin contract in isolated subprocess."""
        report_lines: List[str] = []
        if not code or not code.strip():
            return False, "کد جدید خالی است."

        # 1. AST parse check
        try:
            ast.parse(code)
            report_lines.append("1. AST syntax check: PASSED")
        except SyntaxError as exc:
            return False, f"SyntaxError at line {exc.lineno}: {exc.msg}"

        # 2. Write to staging & py_compile
        stage_file = self.staging_dir / (Path(rel_target).name + ".stage.py")
        stage_file.write_text(code, encoding="utf-8")
        try:
            py_compile.compile(str(stage_file), doraise=True)
            report_lines.append("2. py_compile bytecode check: PASSED")
        except py_compile.PyCompileError as exc:
            return False, f"py_compile failed: {exc}"

        # 3. For skill plugins, verify SKILL_META and callable run() inside an isolated subprocess
        if is_skill:
            probe_code = (
                "import importlib.util, sys;"
                f"spec = importlib.util.spec_from_file_location('stage_skill', {str(stage_file)!r});"
                "mod = importlib.util.module_from_spec(spec);"
                "spec.loader.exec_module(mod);"
                "meta = getattr(mod, 'SKILL_META', None);"
                "fn = getattr(mod, 'run', None);"
                "assert isinstance(meta, dict) and meta.get('name'), 'Missing SKILL_META.name';"
                "assert callable(fn), 'Missing callable run(args, context)';"
                "print('SKILL_CONTRACT_OK:', meta.get('name'), meta.get('version', '1.0'))"
            )
            py_cmd = [sys.executable, "--exec-code", probe_code] if getattr(sys, "frozen", False) else [sys.executable, "-c", probe_code]
            proc = subprocess.run(
                py_cmd,
                cwd=str(self.base_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            if proc.returncode != 0 or "SKILL_CONTRACT_OK" not in proc.stdout:
                err = (proc.stderr or proc.stdout).strip()[:500]
                hint = ""
                if "ModuleNotFoundError" in err:
                    hint = " | راهنما: کتابخانه خارجی نصب نیست؛ پلاگین را فقط با کتابخانه استاندارد پایتون (مثل shutil، os، pathlib، socket، ssl، json، subprocess) و requests بازنویسی کن."
                return False, f"Skill contract test FAILED: {err}{hint}"
            report_lines.append(f"3. Isolated skill contract test: {proc.stdout.strip()}")
        else:
            report_lines.append("3. Core module allowlist & safety check: PASSED")

        try:
            stage_file.unlink()
        except OSError:
            pass
        return True, "\n".join(report_lines)

    def _make_unified_diff(self, rel_target: str, target_path: Path, new_code: str) -> str:
        old_lines = target_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if target_path.exists() else []
        new_lines = new_code.splitlines(keepends=True)
        diff = difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{rel_target}" if old_lines else "/dev/null",
            tofile=f"b/{rel_target}",
            n=3,
        )
        return "".join(diff)

    def propose_upgrade(
        self,
        title: str,
        target_file: str,
        new_code: str,
        rationale: str = "",
        proposal_type: str = "skill_plugin",
        github_url: str = "",
        target_platform: str = "",
    ) -> Dict[str, Any]:
        """Stages, tests, generates unified diff, and submits proposal to Hub for owner approval."""
        rel_target, abs_target = self._normalize_target(target_file, proposal_type)
        is_skill = proposal_type in ("skill_plugin", "github_import", "playbook_automation")

        ok_test, test_report = self._stage_and_test(rel_target, new_code, is_skill=is_skill)
        if not ok_test:
            return {
                "ok": False,
                "error": "کد پیشنهادی در تست خودکار Staging رد شد و به هاب ارسال نشد.",
                "test_report": test_report,
            }

        diff_text = self._make_unified_diff(rel_target, abs_target, new_code)
        plat = target_platform.strip().lower() or ("any" if is_skill else self.platform_name)

        res = self.hub.submit_evolution_proposal(
            title=title,
            proposal_type=proposal_type,
            target_platform=plat,
            target_file=rel_target,
            github_url=github_url or None,
            rationale=rationale,
            diff_content=diff_text,
            new_code=new_code,
            test_report=test_report,
        )
        return {
            "ok": True,
            "proposal_id": res.get("proposal_id"),
            "status": res.get("status", "pending_approval"),
            "target_file": rel_target,
            "test_report": test_report,
            "note": "پیشنهاد ارتقا همراه با Diff و گزارش تست در صف تأیید داشبورد وب و تلگرام/بله ثبت شد.",
        }

    def apply_approved_proposals(self) -> Dict[str, Any]:
        """Fetches approved proposals from Hub, re-tests in staging, backs up, applies, and hot-reloads or schedules restart."""
        proposals = self.hub.fetch_approved_proposals()
        if not proposals:
            return {"ok": True, "applied_count": 0, "restart_required": False}

        applied_ids: List[int] = []
        failed_ids: List[int] = []
        restart_required = False

        for prop in proposals:
            pid = int(prop["id"])
            ptype = str(prop.get("proposal_type", "skill_plugin"))
            tfile = str(prop.get("target_file") or "")
            new_code = prop.get("new_code")

            if not tfile or not isinstance(new_code, str) or not new_code.strip():
                self.hub.update_proposal_status(pid, "rejected", "فیلد target_file یا new_code برای اعمال خودکار خالی بود.")
                failed_ids.append(pid)
                continue

            try:
                rel_target, abs_target = self._normalize_target(tfile, ptype)
                is_skill = ptype in ("skill_plugin", "github_import", "playbook_automation")

                ok_test, test_report = self._stage_and_test(rel_target, new_code, is_skill=is_skill)
                if not ok_test:
                    self.hub.update_proposal_status(pid, "rejected", f"رد در تست پیش از اعمال: {test_report}")
                    failed_ids.append(pid)
                    continue

                # بکاپ کامل قبل از اعمال
                stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                bak_folder = self.evo_backup_dir / f"prop_{pid}_{stamp}"
                bak_folder.mkdir(parents=True, exist_ok=True)
                existed = abs_target.exists()
                bak_copy: Optional[str] = None
                if existed:
                    bak_copy = str(bak_folder / abs_target.name)
                    shutil.copy2(abs_target, bak_copy)

                manifest = {
                    "proposal_id": pid,
                    "proposal_type": ptype,
                    "rel_target": rel_target,
                    "abs_target": str(abs_target),
                    "existed_before": existed,
                    "backup_file": bak_copy,
                    "applied_at_utc": datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
                }
                (bak_folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
                self.last_backup_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

                # نوشتن اتمیک فایل جدید
                abs_target.parent.mkdir(parents=True, exist_ok=True)
                tmp_write = abs_target.with_suffix(abs_target.suffix + ".evo_tmp")
                tmp_write.write_text(new_code, encoding="utf-8")
                tmp_write.replace(abs_target)

                if is_skill:
                    reload_res = self.skill_loader.reload_skills()
                    self.hub.update_proposal_status(
                        pid,
                        "applied",
                        f"پلاگین {rel_target} با موفقیت نصب و بدون ری‌استارت فعال شد (تعداد کل مهارت‌ها: {reload_res['loaded_count']}).",
                    )
                    applied_ids.append(pid)
                    logger.info("Applied approved skill proposal #%d -> %s (hot-reloaded)", pid, rel_target)
                else:
                    # برای اصلاح هسته، نشانگر بررسی سلامت Watchdog را می‌نویسیم و ری‌استارت امن می‌خواهیم
                    self.pending_upgrade_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
                    self.hub.update_proposal_status(
                        pid,
                        "applied",
                        f"اصلاح هسته {rel_target} اعمال شد؛ در حال ری‌استارت امن تحت نظارت Watchdog.",
                    )
                    applied_ids.append(pid)
                    restart_required = True
                    logger.info("Applied approved core patch #%d -> %s; requesting Watchdog restart (exit 42)", pid, rel_target)
                    break  # یک اصلاح هسته در هر نوبت برای تضمین بازگشت تمیز

            except Exception as exc:
                logger.exception("Failed applying proposal #%d: %s", pid, exc)
                self.hub.update_proposal_status(pid, "rejected", f"خطا هنگام اعمال: {type(exc).__name__}: {exc}")
                failed_ids.append(pid)

        return {
            "ok": True,
            "applied_ids": applied_ids,
            "failed_ids": failed_ids,
            "applied_count": len(applied_ids),
            "restart_required": restart_required,
        }

    def rollback_last_evolution(self, reason: str = "Manual rollback requested") -> Dict[str, Any]:
        """Restores the last backed-up evolution change immediately."""
        src_manifest = self.pending_upgrade_file if self.pending_upgrade_file.exists() else self.last_backup_file
        if not src_manifest.exists():
            return {"ok": False, "error": "هیچ بکاپ ارتقایی برای بازگردانی یافت نشد."}

        manifest = json.loads(src_manifest.read_text(encoding="utf-8"))
        abs_target = Path(manifest["abs_target"])
        existed = bool(manifest.get("existed_before"))
        bak_file = manifest.get("backup_file")
        pid = int(manifest.get("proposal_id", 0))

        if existed and bak_file and Path(bak_file).exists():
            shutil.copy2(bak_file, abs_target)
        elif not existed and abs_target.exists():
            abs_target.unlink()

        if self.pending_upgrade_file.exists():
            try:
                self.pending_upgrade_file.unlink()
            except OSError:
                pass

        self.skill_loader.reload_skills()
        if pid > 0:
            try:
                self.hub.update_proposal_status(pid, "rolled_back", reason)
            except Exception as exc:
                logger.warning("Could not report rollback of #%d to Hub: %s", pid, exc)

        return {
            "ok": True,
            "rolled_back_proposal_id": pid,
            "restored_file": manifest.get("rel_target"),
            "reason": reason,
        }
