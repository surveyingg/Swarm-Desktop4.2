"""Localhost-Only Secure HTTP UI & API Server for Swarm AI Agent Windows Desktop (v4.0).

Binds strictly to 127.0.0.1:<random_free_port> with a per-launch cryptographic token.
© 2026 Mostafa Abbasi | +989125123036 | surveyigngg@gmail.com
"""

from __future__ import annotations

import base64
import json
import mimetypes
import secrets
import socket
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

from runtime_manager import WindowsRuntimeManager
from skill_loader import SkillLoader
from voice_engine import fetch_online_tts_mp3
from win_tools import read_windows_telemetry


class LocalDesktopServer:
    def __init__(self, manager: WindowsRuntimeManager, web_dir: Path) -> None:
        self.manager = manager
        self.web_dir = web_dir.resolve()
        self.token = secrets.token_urlsafe(24)
        self.port = self._pick_free_port()
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @staticmethod
    def _pick_free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?token={self.token}"

    def start(self) -> None:
        mgr = self.manager
        wdir = self.web_dir
        expected_token = self.token

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, obj: Dict[str, Any], status: int = 200) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _send_bytes(self, raw: bytes, ctype: str, status: int = 200) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _auth_ok(self, parsed: urllib.parse.ParseResult) -> bool:
                hdr = (self.headers.get("X-Local-Token") or "").strip()
                qs = urllib.parse.parse_qs(parsed.query)
                qtok = (qs.get("token") or [""])[0].strip()
                return secrets.compare_digest(hdr, expected_token) or secrets.compare_digest(qtok, expected_token)

            def _read_json_body(self) -> Dict[str, Any]:
                clen = int(self.headers.get("Content-Length") or 0)
                if clen <= 0:
                    return {}
                raw = self.rfile.read(min(clen, 25 * 1024 * 1024))
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else {}

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                if path.startswith("/api/"):
                    if not self._auth_ok(parsed):
                        self._send_json({"ok": False, "error": "Unauthorized local request"}, 403)
                        return
                    self._handle_api_get(path, urllib.parse.parse_qs(parsed.query))
                    return

                # Serve static desktop UI files from web_dir
                rel = "index.html" if path in ("/", "") else path.lstrip("/")
                target = (wdir / rel).resolve()
                try:
                    target.relative_to(wdir)
                except ValueError:
                    self.send_error(HTTPStatus.FORBIDDEN)
                    return
                if not target.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                ctype, _ = mimetypes.guess_type(str(target))
                if target.suffix == ".js":
                    ctype = "application/javascript; charset=utf-8"
                elif target.suffix == ".css":
                    ctype = "text/css; charset=utf-8"
                elif target.suffix == ".html":
                    ctype = "text/html; charset=utf-8"
                self._send_bytes(target.read_bytes(), ctype or "application/octet-stream")

            def do_POST(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if not parsed.path.startswith("/api/"):
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                if not self._auth_ok(parsed):
                    self._send_json({"ok": False, "error": "Unauthorized local request"}, 403)
                    return
                try:
                    body = self._read_json_body()
                    self._handle_api_post(parsed.path, body)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, 400)

            def _handle_api_get(self, path: str, qs: Dict[str, Any]) -> None:
                try:
                    if path == "/api/state":
                        summary = mgr.get_masked_summary()
                        tel = read_windows_telemetry(mgr.runtime_dir / "workspace")
                        self._send_json(
                            {
                                "ok": True,
                                "summary": summary,
                                "service": {
                                    "is_running": mgr.is_running,
                                    "status_text": mgr.status_text,
                                    "last_heartbeat_utc": mgr.last_heartbeat_utc,
                                    "skills_count": mgr.skills_count,
                                },
                                "telemetry": tel,
                                "projects": mgr.projects.list_projects(),
                                "active_project_id": mgr.projects.get_active_id(),
                                "logs": mgr.get_logs_text(),
                            }
                        )
                    elif path == "/api/skills":
                        sl = SkillLoader(mgr.runtime_dir / "skills")
                        self._send_json({"ok": True, "count": len(sl.list_skills()), "skills": sl.list_skills()})
                    elif path == "/api/project_state":
                        from smart_exec import load_project_state
                        pid = (qs.get("id") or [""])[0]
                        p = mgr.projects.get_by_id(pid) or mgr.projects.get_active_project()
                        if not p:
                            self._send_json({"ok": False, "error": "پروژه پیدا نشد."}, 404)
                            return
                        st_obj = load_project_state(Path(str(p["folder_path"])), str(p.get("name", "")))
                        self._send_json({"ok": True, "state": st_obj})
                    elif path == "/api/project_memory":
                        pid = (qs.get("id") or [""])[0]
                        p = mgr.projects.get_by_id(pid)
                        if not p:
                            self._send_json({"ok": False, "error": "پروژه پیدا نشد."}, 404)
                            return
                        self._send_json({"ok": True, "memory": mgr.projects.read_memory(p), "project": p})
                    elif path == "/api/tts":
                        text = (qs.get("q") or [""])[0].strip()
                        lang = (qs.get("lang") or ["fa"])[0].strip() or "fa"
                        cfg = mgr._load_or_init_cfg()
                        mp3 = fetch_online_tts_mp3(text, lang=lang, proxy=str(cfg.get("llm_proxy", "")))
                        if not mp3:
                            self.send_error(HTTPStatus.BAD_GATEWAY)
                            return
                        self._send_bytes(mp3, "audio/mpeg")
                    else:
                        self._send_json({"ok": False, "error": "Unknown GET endpoint"}, 404)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, 500)

            def _handle_api_post(self, path: str, body: Dict[str, Any]) -> None:
                if path == "/api/import_config":
                    msg = mgr.import_config_json(str(body.get("raw_json", "")))
                    self._send_json({"ok": True, "message": msg})
                elif path == "/api/save_account":
                    msg = mgr.save_account(
                        hub_url=str(body.get("hub_url", "")),
                        agent_uid=str(body.get("agent_uid", "")),
                        new_secret_key=str(body.get("secret_key", "")),
                        hub_proxy=body.get("hub_proxy"),
                        llm_proxy=body.get("llm_proxy"),
                        allow_desktop=body.get("allow_full_desktop_control"),
                        allow_install=body.get("allow_software_install"),
                        allow_power=body.get("allow_power_actions"),
                        minimize_to_tray=body.get("minimize_to_tray"),
                    )
                    if "initial_provider" in body and (str(body.get("initial_api_key", "")).strip() or str(body.get("initial_provider")) in ("ollama", "jan")):
                        mgr.upsert_llm_provider(
                            str(body.get("initial_provider", "gemini")),
                            str(body.get("initial_model", "")),
                            str(body.get("initial_api_key", "")),
                            str(body.get("initial_base_url", "")),
                        )
                    self._send_json({"ok": True, "message": msg})
                elif path == "/api/llm_upsert":
                    msg = mgr.upsert_llm_provider(
                        str(body.get("preset", "gemini")),
                        str(body.get("model", "")),
                        str(body.get("api_key", "")),
                        str(body.get("base_url", "")),
                    )
                    self._send_json({"ok": True, "message": msg})
                elif path == "/api/llm_toggle":
                    self._send_json({"ok": True, "message": mgr.toggle_llm_provider(str(body.get("name", "")))})
                elif path == "/api/llm_delete":
                    self._send_json({"ok": True, "message": mgr.delete_llm_provider(str(body.get("name", "")))})
                elif path == "/api/connector_save":
                    msg = mgr.save_connector(str(body.get("connector", "")), str(body.get("field1", "")), str(body.get("field2", "")))
                    self._send_json({"ok": True, "message": msg})
                elif path == "/api/startup_toggle":
                    self._send_json(mgr.set_windows_startup(bool(body.get("enabled", False))))
                elif path == "/api/relaunch_admin":
                    res = mgr.relaunch_as_admin()
                    self._send_json(res)
                    if res.get("relaunching"):
                        threading.Timer(0.6, lambda: os._exit(0)).start()
                elif path == "/api/service_start":
                    self._send_json(mgr.start_service())
                elif path == "/api/service_stop":
                    self._send_json(mgr.stop_service())
                elif path == "/api/test_hub":
                    self._send_json({"ok": True, "message": mgr.test_hub_connection()})
                elif path == "/api/reload_skills":
                    sl = SkillLoader(mgr.runtime_dir / "skills")
                    res = sl.reload_skills()
                    mgr.skills_count = len(sl.list_skills())
                    self._send_json({"ok": True, "count": mgr.skills_count, "result": res})
                elif path == "/api/clear_logs":
                    mgr.clear_logs()
                    self._send_json({"ok": True})
                elif path == "/api/project_create":
                    proj, msg = mgr.projects.create_project(str(body.get("name", "")), str(body.get("description", "")))
                    self._send_json({"ok": True, "project": proj, "message": msg})
                elif path == "/api/project_set_active":
                    mgr.projects.set_active(str(body.get("id", "")))
                    self._send_json({"ok": True})
                elif path == "/api/project_scan":
                    added = mgr.projects.scan_downloads_folder()
                    self._send_json({"ok": True, "added": added})
                elif path == "/api/project_remove":
                    mgr.projects.remove_from_list(str(body.get("id", "")))
                    self._send_json({"ok": True})
                elif path == "/api/project_save_memory":
                    p = mgr.projects.get_by_id(str(body.get("id", "")))
                    if not p:
                        raise ValueError("پروژه پیدا نشد.")
                    mgr.projects.save_memory(p, str(body.get("memory", "")))
                    self._send_json({"ok": True})
                elif path == "/api/project_open_folder":
                    p = mgr.projects.get_by_id(str(body.get("id", "")))
                    folder = str(p["folder_path"]) if p else str(mgr.projects.downloads_agent_root())
                    self._send_json({"ok": mgr.projects.open_in_explorer(folder)})
                elif path == "/api/upload_attachment":
                    fname = str(body.get("filename", "file.bin"))
                    raw = base64.b64decode(str(body.get("data_b64", "")))
                    saved = mgr.projects.save_bytes_to_input(fname, raw)
                    self._send_json({"ok": True, "filename": saved.name, "path": str(saved), "bytes": len(raw)})
                elif path == "/api/capture_webcam":
                    self._send_json(mgr.capture_webcam_to_input())
                elif path == "/api/project_resume":
                    res = mgr.resume_project_checkpoint(str(body.get("project_id", "")))
                    self._send_json({"ok": True, "output": res})
                elif path == "/api/project_run_cmd":
                    res = mgr.run_project_command(
                        str(body.get("project_id", "")),
                        str(body.get("command", "")),
                        body.get("attachments") or [],
                    )
                    self._send_json({"ok": True, "output": res})
                elif path == "/api/live_chat":
                    reply, prov = mgr.live_chat(
                        str(body.get("message", "")),
                        voice_mode=bool(body.get("voice_mode", False)),
                        attachment_paths=body.get("attachments") or [],
                    )
                    self._send_json({"ok": True, "reply": reply, "provider": prov})
                elif path == "/api/chat_clear":
                    mgr.clear_chat_history()
                    self._send_json({"ok": True})
                elif path == "/api/mic_start":
                    self._send_json(mgr.mic.start())
                elif path == "/api/mic_stop_and_chat":
                    wav = mgr.runtime_dir / "temp" / f"mic_{int(time.time()*1000)}.wav"
                    st = mgr.mic.stop_to_wav(wav)
                    if not st.get("ok"):
                        self._send_json(st, 400)
                        return
                    try:
                        reply, prov = mgr.voice_chat_audio(wav)
                        self._send_json({"ok": True, "reply": reply, "provider": prov})
                    finally:
                        try:
                            wav.unlink(missing_ok=True)
                        except Exception:
                            pass
                else:
                    self._send_json({"ok": False, "error": "Unknown POST endpoint"}, 404)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="LocalDesktopServer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
