"""Opt-In User Workflow Observer (Phase 8).

Privacy & Control Guarantees:
- Strictly dormant unless an active row exists in Hub `observation_sessions` for this agent_uid.
- Monitors ONLY the authorized scope (e.g., a folder path specified by the user).
- Zero keylogging, zero screen capture — tracks file creation/modification patterns and summarizes workflows.
"""

from __future__ import annotations

import datetime
import json
import logging
from pathlib import Path
from typing import Any, Dict, List

from hub_client import HubClient

logger = logging.getLogger("swarm.observer")


class WorkflowObserver:
    def __init__(self, base_dir: Path, hub: HubClient, workspace_dir: str = "workspace") -> None:
        self.base_dir = base_dir.resolve()
        self.hub = hub
        self.obs_dir = (self.base_dir / workspace_dir / "observations").resolve()
        self.obs_dir.mkdir(parents=True, exist_ok=True)
        self._snapshots: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def _scan_folder(self, folder: Path, max_files: int = 400) -> Dict[str, Dict[str, Any]]:
        snap: Dict[str, Dict[str, Any]] = {}
        count = 0
        for p in sorted(folder.rglob("*")):
            if count >= max_files:
                break
            try:
                if p.is_file():
                    rel = str(p.relative_to(folder))
                    st = p.stat()
                    snap[rel] = {
                        "size": st.st_size,
                        "mtime": int(st.st_mtime),
                        "ext": p.suffix.lower(),
                    }
                    count += 1
            except OSError:
                continue
        return snap

    def tick(self) -> Dict[str, Any]:
        """Checks active observation sessions on Hub and records non-invasive file-change deltas."""
        sessions = self.hub.fetch_active_observations()
        if not sessions:
            self._snapshots.clear()
            return {"ok": True, "active_sessions": 0, "events_logged": 0}

        total_events = 0
        now_utc = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")

        for sess in sessions:
            sid = int(sess["id"])
            skey = str(sess["session_key"])
            scope = str(sess.get("scope") or "").strip()
            log_file = self.obs_dir / f"{skey}.jsonl"

            target_path = Path(scope).expanduser()
            if not target_path.exists() or not target_path.is_dir():
                # اگر محدوده یک مسیر پوشه نیست (مثلاً توصیف متنی یک فرآیند)، فقط وضعیت را ثبت می‌کنیم
                continue

            current_snap = self._scan_folder(target_path)
            if skey not in self._snapshots:
                self._snapshots[skey] = current_snap
                init_ev = {
                    "time_utc": now_utc,
                    "event": "baseline_captured",
                    "scope": str(target_path),
                    "file_count": len(current_snap),
                }
                with log_file.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(init_ev, ensure_ascii=False) + "\n")
                try:
                    existing_notes = str(sess.get("notes") or "").strip()
                    note_line = f"[{now_utc}] پایش پوشه شروع شد ({len(current_snap)} فایل اولیه)."
                    if note_line not in existing_notes:
                        merged = (existing_notes + "\n" + note_line).strip()
                        self.hub.update_observation_notes(sid, merged)
                except Exception:
                    pass
                continue

            prev_snap = self._snapshots[skey]
            created = sorted(set(current_snap.keys()) - set(prev_snap.keys()))
            deleted = sorted(set(prev_snap.keys()) - set(current_snap.keys()))
            modified = sorted(
                k for k in (set(current_snap.keys()) & set(prev_snap.keys()))
                if current_snap[k]["mtime"] != prev_snap[k]["mtime"] or current_snap[k]["size"] != prev_snap[k]["size"]
            )

            self._snapshots[skey] = current_snap
            if created or modified or deleted:
                ev = {
                    "time_utc": now_utc,
                    "created": created[:30],
                    "modified": modified[:30],
                    "deleted": deleted[:30],
                }
                with log_file.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(ev, ensure_ascii=False) + "\n")
                total_events += len(created) + len(modified) + len(deleted)

                summary_bits: List[str] = []
                if created:
                    summary_bits.append(f"+جدید({len(created)}): {', '.join(created[:5])}")
                if modified:
                    summary_bits.append(f"~ویرایش({len(modified)}): {', '.join(modified[:5])}")
                if deleted:
                    summary_bits.append(f"-حذف({len(deleted)}): {', '.join(deleted[:5])}")

                try:
                    existing_notes = str(sess.get("notes") or "").strip()
                    new_line = f"[{now_utc}] " + " | ".join(summary_bits)
                    merged = (existing_notes + "\n" + new_line).strip()[-8000:]
                    self.hub.update_observation_notes(sid, merged)
                except Exception as exc:
                    logger.debug("Could not sync observation notes #%d: %s", sid, exc)

        return {"ok": True, "active_sessions": len(sessions), "events_logged": total_events}

    def inspect_log(self, session_key: str = "", tail: int = 40) -> Dict[str, Any]:
        if not session_key.strip():
            files_list = sorted(self.obs_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
            return {
                "ok": True,
                "sessions": [
                    {"session_key": p.stem, "size_bytes": p.stat().st_size}
                    for p in files_list[:20]
                ],
            }
        safe_key = Path(session_key.strip()).name.replace(".jsonl", "")
        log_file = self.obs_dir / f"{safe_key}.jsonl"
        if not log_file.exists():
            return {"ok": False, "error": f"Observation log not found: {safe_key}"}
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        return {
            "ok": True,
            "session_key": safe_key,
            "total_records": len(lines),
            "recent_records": [json.loads(x) for x in lines[-max(1, min(100, int(tail))):] if x.strip()],
        }
