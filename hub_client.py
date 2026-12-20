"""HMAC-SHA256 authenticated client for the PHP Agent Hub, Site API, Swarm, and Artifact Relay."""

from __future__ import annotations

import base64
from email.utils import parsedate_to_datetime
import logging
import hashlib
import hmac
import json
import math
from pathlib import Path
import secrets
import time
from typing import Any, Dict, List, Optional

import requests


class HubError(Exception):
    """General communication or API error with the Hub or Site API."""


class KillSwitchError(HubError):
    """Raised when the Hub reports that the global kill switch is active."""


class HubClient:
    def __init__(
        self,
        hub_url: str,
        agent_uid: str,
        secret_key: str,
        site_api_url: str = "",
        proxy: str = "",
        timeout_sec: int = 30,
    ) -> None:
        self.hub_url = hub_url.rstrip("/")
        self.site_api_url = site_api_url.rstrip("/") if site_api_url else self._derive_site_api_url(self.hub_url)
        self.agent_uid = agent_uid
        self.secret_key = secret_key.strip()
        self.timeout_sec = timeout_sec
        self._clock_offset_sec: int = 0
        self._logger = logging.getLogger('swarm.hub_client')
        self.session = requests.Session()
        if proxy and proxy.lower() != "direct":
            self.session.trust_env = False
            self.session.proxies = {"http": proxy, "https": proxy}
        else:
            self.session.trust_env = False

    @staticmethod
    def _derive_site_api_url(hub_url: str) -> str:
        if hub_url.endswith("/api.php"):
            return hub_url[: -len("/api.php")] + "/site_api.php"
        return hub_url.rsplit("/", 1)[0] + "/site_api.php"

    def _sign(self, timestamp: str, raw_body: bytes) -> str:
        message = timestamp.encode("utf-8") + b"." + raw_body
        return hmac.new(
            self.secret_key.encode("utf-8"),
            message,
            hashlib.sha256,
        ).hexdigest()

    def _sync_clock_from_response(self, resp: requests.Response) -> bool:
        """Adjusts HMAC clock offset using the server HTTP Date header."""
        date_hdr = resp.headers.get("Date") or resp.headers.get("date")
        if not date_hdr:
            return False
        try:
            srv_dt = parsedate_to_datetime(date_hdr)
            if srv_dt.tzinfo is None:
                return False
            new_offset = int(round(srv_dt.timestamp() - time.time()))
            if abs(new_offset - self._clock_offset_sec) > 5:
                self._clock_offset_sec = new_offset
                self._logger.info("Clock offset synced with Hub: %+ds", new_offset)
                return True
        except Exception:
            pass
        return False

    def _post_signed(
        self,
        endpoint_url: str,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout_override: Optional[int] = None,
        _retried_skew: bool = False,
    ) -> Dict[str, Any]:
        body_dict = payload if payload is not None else {}
        raw_body = json.dumps(body_dict, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        timestamp = str(int(time.time()) + self._clock_offset_sec)
        signature = self._sign(timestamp, raw_body)

        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "X-Agent-UID": self.agent_uid,
            "X-Timestamp": timestamp,
            "X-Signature": signature,
        }

        url = f"{endpoint_url}?action={action}"
        try:
            resp = self.session.post(
                url,
                data=raw_body,
                headers=headers,
                timeout=timeout_override or self.timeout_sec,
            )
        except requests.RequestException as exc:
            raise HubError(f"Network error calling {action}: {exc}") from exc

        offset_changed = self._sync_clock_from_response(resp)

        try:
            data = resp.json()
        except ValueError as exc:
            snippet = resp.text[:300].replace("\n", " ")
            raise HubError(f"Non-JSON response (HTTP {resp.status_code}) on {action}: {snippet}") from exc

        if resp.status_code == 401 and not _retried_skew and "clock skew" in str(data.get("error", "")).lower():
            if offset_changed or self._clock_offset_sec != 0:
                return self._post_signed(
                    endpoint_url,
                    action,
                    payload,
                    timeout_override=timeout_override,
                    _retried_skew=True,
                )

        if resp.status_code == 503 and data.get("kill_switch"):
            raise KillSwitchError(data.get("error", "Kill switch is active."))

        if not resp.ok or not data.get("ok"):
            raise HubError(
                f"Server rejected {action} (HTTP {resp.status_code}): {data.get('error', data)}"
            )

        return data

    def call(
        self,
        action: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout_override: Optional[int] = None,
    ) -> Dict[str, Any]:
        return self._post_signed(self.hub_url, action, payload, timeout_override=timeout_override)

    def site_call(self, action: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self._post_signed(self.site_api_url, action, payload)

    def upload_artifact(
        self,
        task_id: int,
        file_path: Path,
        caption: str = "",
        chunk_bytes: int = 1_500_000,
    ) -> Dict[str, Any]:
        """Uploads a local file to the Hub in safe base64 chunks so Telegram Bot can deliver it via sendDocument."""
        if task_id <= 0:
            raise HubError("upload_artifact requires an active task_id.")
        if not file_path.exists() or not file_path.is_file():
            raise HubError(f"File not found: {file_path}")

        raw = file_path.read_bytes()
        max_bytes = 20 * 1024 * 1024
        if len(raw) > max_bytes:
            raise HubError(f"File exceeds 20 MB Telegram relay limit ({len(raw)} bytes).")

        upload_id = secrets.token_hex(8)
        total_chunks = max(1, math.ceil(len(raw) / chunk_bytes))
        last_resp: Dict[str, Any] = {}

        for idx in range(total_chunks):
            part = raw[idx * chunk_bytes : (idx + 1) * chunk_bytes]
            b64 = base64.b64encode(part).decode("ascii")
            last_resp = self.call(
                "upload_artifact_chunk",
                {
                    "task_id": int(task_id),
                    "upload_id": upload_id,
                    "filename": file_path.name,
                    "caption": caption[:1000],
                    "chunk_index": idx,
                    "total_chunks": total_chunks,
                    "data_b64": b64,
                },
                timeout_override=60,
            )

        return last_resp

    def heartbeat(self, status: str = "online", meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"status": status}
        if meta is not None:
            payload["meta"] = meta
        return self.call("heartbeat", payload)

    def list_peers(self) -> List[Dict[str, Any]]:
        data = self.call("list_peers", {})
        return data.get("peers", [])

    def claim_task(self, lock_minutes: int = 15) -> Optional[Dict[str, Any]]:
        data = self.call("claim_task", {"lock_minutes": lock_minutes})
        return data.get("task")

    def park_for_synthesis(
        self,
        task_id: int,
        project_key: str,
        plan_summary: str = "",
        synthesizer_uid: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "task_id": int(task_id),
            "project_key": project_key,
            "plan_summary": plan_summary,
        }
        if synthesizer_uid:
            payload["synthesizer_uid"] = synthesizer_uid
        return self.call("park_for_synthesis", payload)

    def get_task_bundle(self, task_id: int) -> Dict[str, Any]:
        return self.call("get_task_bundle", {"task_id": int(task_id)})

    def update_task(
        self,
        task_id: int,
        status: str,
        result: Optional[str] = None,
        error_log: Optional[str] = None,
        extend_minutes: int = 15,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "task_id": int(task_id),
            "status": status,
            "extend_minutes": extend_minutes,
        }
        if result is not None:
            payload["result"] = result
        if error_log is not None:
            payload["error_log"] = error_log
        return self.call("update_task", payload)

    def create_subtask(
        self,
        parent_task_id: int,
        title: str,
        instruction: str,
        target_platform: str = "any",
        preferred_agent_uid: Optional[str] = None,
        priority: int = 5,
        requires_consensus: bool = False,
        min_votes: int = 1,
        payload_data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "parent_task_id": int(parent_task_id),
            "title": title,
            "instruction": instruction,
            "target_platform": target_platform,
            "priority": int(priority),
            "requires_consensus": bool(requires_consensus),
            "min_votes": int(min_votes),
        }
        if preferred_agent_uid:
            body["preferred_agent_uid"] = preferred_agent_uid
        if payload_data is not None:
            body["payload"] = payload_data
        return self.call("create_subtask", body)

    def blackboard_write(self, project_key: str, entry_key: str, content: str) -> Dict[str, Any]:
        return self.call(
            "blackboard_write",
            {"project_key": project_key, "entry_key": entry_key, "content": content},
        )

    def blackboard_read(self, project_key: str, entry_key: str = "") -> Dict[str, Any]:
        payload: Dict[str, Any] = {"project_key": project_key}
        if entry_key:
            payload["entry_key"] = entry_key
        return self.call("blackboard_read", payload)

    def send_message(
        self,
        body: str,
        receiver_uid: Optional[str] = None,
        channel: str = "general",
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"channel": channel, "body": body}
        if receiver_uid:
            payload["receiver_uid"] = receiver_uid
        return self.call("send_message", payload)

    def fetch_messages(self, limit: int = 20) -> list[Dict[str, Any]]:
        data = self.call("fetch_messages", {"limit": limit})
        return data.get("messages", [])

    def fetch_reviews(self) -> list[Dict[str, Any]]:
        data = self.call("fetch_reviews", {})
        return data.get("reviews", [])

    def vote_task(self, task_id: int, vote: str, comment: str = "") -> Dict[str, Any]:
        return self.call(
            "vote_task",
            {"task_id": int(task_id), "vote": vote, "comment": comment},
        )

    # ------------------------------------------------------------------
    # Phase 8: Self-Evolution, Playbooks Memory & Opt-In Observation API
    # ------------------------------------------------------------------
    def submit_evolution_proposal(
        self,
        title: str,
        proposal_type: str = "skill_plugin",
        target_platform: str = "any",
        target_file: Optional[str] = None,
        github_url: Optional[str] = None,
        rationale: str = "",
        diff_content: str = "",
        new_code: Optional[str] = None,
        test_report: str = "",
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "title": title,
            "proposal_type": proposal_type,
            "target_platform": target_platform,
            "rationale": rationale,
            "diff_content": diff_content,
            "test_report": test_report,
        }
        if target_file:
            payload["target_file"] = target_file
        if github_url:
            payload["github_url"] = github_url
        if new_code is not None:
            payload["new_code"] = new_code
        return self.call("submit_evolution_proposal", payload)

    def fetch_approved_proposals(self) -> List[Dict[str, Any]]:
        data = self.call("fetch_approved_proposals", {})
        return data.get("proposals", [])

    def update_proposal_status(
        self,
        proposal_id: int,
        status: str,
        review_note: str = "",
    ) -> Dict[str, Any]:
        return self.call(
            "update_proposal_status",
            {
                "proposal_id": int(proposal_id),
                "status": status,
                "review_note": review_note,
            },
        )

    def playbook_upsert(
        self,
        slug: str,
        title: str,
        content: str,
        category: str = "workflow",
        trigger_hint: str = "",
        confidence: int = 85,
    ) -> Dict[str, Any]:
        return self.call(
            "playbook_upsert",
            {
                "slug": slug,
                "title": title,
                "category": category,
                "trigger_hint": trigger_hint,
                "content": content,
                "confidence": int(confidence),
            },
        )

    def playbook_search(
        self,
        query: str = "",
        category: str = "",
        limit: int = 8,
    ) -> List[Dict[str, Any]]:
        data = self.call(
            "playbook_search",
            {"query": query, "category": category, "limit": int(limit)},
        )
        return data.get("playbooks", [])

    def fetch_active_observations(self) -> List[Dict[str, Any]]:
        data = self.call("fetch_active_observations", {})
        return data.get("observations", [])

    def update_observation_notes(
        self,
        session_id: int,
        notes: str,
        mark_completed: bool = False,
    ) -> Dict[str, Any]:
        return self.call(
            "update_observation_notes",
            {
                "session_id": int(session_id),
                "notes": notes,
                "mark_completed": bool(mark_completed),
            },
        )
