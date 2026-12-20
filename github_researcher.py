"""GitHub API Researcher for Agent Self-Evolution (Phase 8).

Supports repository search, README extraction, source file reading, and release checks.
Automatically uses live Windows system proxy (if VPN is on) or direct connection,
and optional github_token from config.json for higher API rate limits.
"""

from __future__ import annotations

import base64
import urllib.request
from typing import Any, Dict, List, Optional

import requests


def _truncate(text: str, limit: int = 8000) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [TRUNCATED {len(text) - limit} chars]"


class GitHubResearcher:
    API_BASE = "https://api.github.com"

    def __init__(self, token: str = "", proxy: str = "", timeout_sec: int = 25) -> None:
        self.token = token.strip()
        self.proxy = proxy.strip()
        self.timeout_sec = timeout_sec
        self.session = requests.Session()
        self.session.trust_env = False

    def _headers(self) -> Dict[str, str]:
        h = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "Personal-AI-Swarm-Agent/2.8",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token and not self.token.startswith("PASTE_"):
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def _proxies(self) -> Optional[Dict[str, str]]:
        if self.proxy.lower() == "direct":
            return None
        if self.proxy:
            return {"http": self.proxy, "https": self.proxy}
        sys_proxies = urllib.request.getproxies()
        http_p = sys_proxies.get("https") or sys_proxies.get("http")
        if http_p:
            return {"http": http_p, "https": http_p}
        return None

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{self.API_BASE}/{path.lstrip('/')}"
        resp = self.session.get(
            url,
            headers=self._headers(),
            params=params or {},
            proxies=self._proxies(),
            timeout=self.timeout_sec,
        )
        if not resp.ok:
            raise RuntimeError(f"GitHub API HTTP {resp.status_code}: {resp.text[:250]}")
        return resp.json()

    def search_repos(self, query: str, language: str = "", limit: int = 5) -> Dict[str, Any]:
        q = query.strip()
        if not q:
            return {"ok": False, "error": "query is required."}
        if language.strip():
            q = f"{q} language:{language.strip()}"
        per_page = max(1, min(10, int(limit)))
        data = self._get(
            "search/repositories",
            {"q": q, "sort": "stars", "order": "desc", "per_page": per_page},
        )
        items: List[Dict[str, Any]] = []
        for r in data.get("items", []):
            items.append(
                {
                    "full_name": r.get("full_name"),
                    "html_url": r.get("html_url"),
                    "stars": r.get("stargazers_count"),
                    "language": r.get("language"),
                    "description": (r.get("description") or "")[:240],
                    "topics": (r.get("topics") or [])[:6],
                    "license": (r.get("license") or {}).get("spdx_id"),
                    "updated_at": r.get("updated_at"),
                }
            )
        return {"ok": True, "total_count": data.get("total_count", 0), "repos": items}

    def get_readme(self, owner_repo: str, max_chars: int = 7000) -> Dict[str, Any]:
        repo = owner_repo.strip().strip("/")
        if "/" not in repo:
            return {"ok": False, "error": "owner_repo must be in format 'owner/repo'."}
        data = self._get(f"repos/{repo}/readme")
        raw_b64 = str(data.get("content") or "")
        text = base64.b64decode(raw_b64).decode("utf-8", errors="replace") if raw_b64 else ""
        return {
            "ok": True,
            "repo": repo,
            "name": data.get("name"),
            "html_url": data.get("html_url"),
            "content": _truncate(text, int(max_chars)),
        }

    def get_file(self, owner_repo: str, path: str, ref: str = "", max_chars: int = 8000) -> Dict[str, Any]:
        repo = owner_repo.strip().strip("/")
        rel = path.strip().lstrip("/")
        if "/" not in repo or not rel:
            return {"ok": False, "error": "Valid owner_repo and path are required."}
        params = {"ref": ref.strip()} if ref.strip() else None
        data = self._get(f"repos/{repo}/contents/{rel}", params=params)
        if isinstance(data, list):
            return {
                "ok": True,
                "repo": repo,
                "type": "dir",
                "entries": [{"name": x.get("name"), "type": x.get("type"), "path": x.get("path")} for x in data[:60]],
            }
        raw_b64 = str(data.get("content") or "")
        text = base64.b64decode(raw_b64).decode("utf-8", errors="replace") if raw_b64 else ""
        return {
            "ok": True,
            "repo": repo,
            "path": rel,
            "size": data.get("size"),
            "html_url": data.get("html_url"),
            "content": _truncate(text, int(max_chars)),
        }

    def latest_release(self, owner_repo: str) -> Dict[str, Any]:
        repo = owner_repo.strip().strip("/")
        if "/" not in repo:
            return {"ok": False, "error": "owner_repo must be in format 'owner/repo'."}
        data = self._get(f"repos/{repo}/releases/latest")
        return {
            "ok": True,
            "repo": repo,
            "tag_name": data.get("tag_name"),
            "name": data.get("name"),
            "published_at": data.get("published_at"),
            "html_url": data.get("html_url"),
            "body": _truncate(str(data.get("body") or ""), 2500),
        }
