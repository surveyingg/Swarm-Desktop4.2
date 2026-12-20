"""Built-in Phase 8 Sample Skill Plugin: Checks SSL Certificate Expiry & HTTP Latency."""

from __future__ import annotations

import datetime
import socket
import ssl
import time
from typing import Any, Dict
from urllib.parse import urlparse

import requests

SKILL_META = {
    "name": "skill_ssl_http_probe",
    "version": "1.0.0",
    "description": "بررسی همزمان زمان پاسخ HTTP و تعداد روزهای باقی‌مانده گواهی SSL یک دامنه یا سایت",
    "args_schema": '{"url": "https://aia.zpir.ir/"}',
}


def run(args: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    url = str(args.get("url") or "https://aia.zpir.ir/").strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    parsed = urlparse(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    ssl_info: Dict[str, Any] = {"checked": False}
    if parsed.scheme == "https" and host:
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((host, port), timeout=10) as sock:
                with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                    cert = ssock.getpeercert()
                    not_after = cert.get("notAfter", "")
                    exp_dt = datetime.datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z")
                    days_left = (exp_dt - datetime.datetime.utcnow()).days
                    ssl_info = {
                        "checked": True,
                        "valid": days_left > 0,
                        "days_remaining": days_left,
                        "expires_utc": exp_dt.strftime("%Y-%m-%d %H:%M UTC"),
                    }
        except Exception as exc:
            ssl_info = {"checked": True, "valid": False, "error": str(exc)}

    session = requests.Session()
    session.trust_env = False
    t0 = time.perf_counter()
    try:
        resp = session.get(url, timeout=15, allow_redirects=True)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": 200 <= resp.status_code < 400,
            "url": url,
            "status_code": resp.status_code,
            "latency_ms": latency_ms,
            "ssl": ssl_info,
        }
    except Exception as exc:
        return {
            "ok": False,
            "url": url,
            "error": f"{type(exc).__name__}: {exc}",
            "ssl": ssl_info,
        }
