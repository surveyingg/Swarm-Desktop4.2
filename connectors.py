"""Built-in API Connectors for Swarm Agent v3.5: Telegram Bot API, Instagram Graph API, and YouTube Data API v3."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests


class ConnectorError(Exception):
    """Raised on connector configuration or API errors (always token-sanitized)."""


def _redact(text: str, secrets_list: List[str]) -> str:
    out = str(text or "")
    for sec in secrets_list:
        s = str(sec or "").strip()
        if len(s) >= 6:
            out = out.replace(s, "[REDACTED]")
    out = re.sub(r"bot\d+:[A-Za-z0-9_-]{20,}", "bot[REDACTED]", out)
    out = re.sub(r"(access_token|key)=[^&\s]+", r"\1=[REDACTED]", out)
    return out


class TelegramConnector:
    def __init__(self, cfg: Dict[str, Any], session: requests.Session) -> None:
        self.enabled = bool(cfg.get("enabled", True))
        self.bot_token = str(cfg.get("bot_token", "")).strip()
        self.default_chat_id = str(cfg.get("default_chat_id", "")).strip()
        self.base_url = str(cfg.get("base_url") or "https://api.telegram.org").rstrip("/")
        self.session = session

    def is_ready(self) -> bool:
        return self.enabled and bool(self.bot_token) and not self.bot_token.startswith("PASTE_")

    def _call(self, method: str, payload: Optional[Dict[str, Any]] = None, files: Any = None, timeout: int = 30) -> Dict[str, Any]:
        if not self.is_ready():
            raise ConnectorError("کانکتور تلگرام تنظیم یا فعال نشده است.")
        url = f"{self.base_url}/bot{self.bot_token}/{method}"
        try:
            if files is not None:
                resp = self.session.post(url, data=payload or {}, files=files, timeout=timeout)
            else:
                resp = self.session.post(url, json=payload or {}, timeout=timeout)
        except Exception as exc:
            raise ConnectorError(_redact(f"Telegram network error: {exc}", [self.bot_token])) from None

        try:
            data = resp.json()
        except Exception:
            raise ConnectorError(_redact(f"Telegram non-JSON HTTP {resp.status_code}: {resp.text[:200]}", [self.bot_token])) from None

        if not resp.ok or not data.get("ok"):
            desc = data.get("description", resp.text[:200])
            raise ConnectorError(_redact(f"Telegram API error (HTTP {resp.status_code}): {desc}", [self.bot_token]))
        return data

    def send_message(self, text: str, chat_id: str = "", parse_mode: str = "") -> Dict[str, Any]:
        cid = str(chat_id or self.default_chat_id).strip()
        if not cid:
            raise ConnectorError("شناسه چت تلگرام (chat_id) مشخص نیست.")
        payload: Dict[str, Any] = {"chat_id": cid, "text": str(text)[:4096]}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        res = self._call("sendMessage", payload)
        msg = res.get("result") or {}
        return {"ok": True, "message_id": msg.get("message_id"), "chat_id": cid}

    def send_file(self, path: str, chat_id: str = "", caption: str = "", as_photo: bool = False) -> Dict[str, Any]:
        cid = str(chat_id or self.default_chat_id).strip()
        if not cid:
            raise ConnectorError("شناسه چت تلگرام (chat_id) مشخص نیست.")
        p = Path(path)
        if not p.is_file():
            raise ConnectorError(f"فایل پیدا نشد: {path}")
        method = "sendPhoto" if as_photo else "sendDocument"
        field = "photo" if as_photo else "document"
        with p.open("rb") as fh:
            res = self._call(method, payload={"chat_id": cid, "caption": str(caption)[:1000]}, files={field: (p.name, fh)}, timeout=60)
        msg = res.get("result") or {}
        return {"ok": True, "message_id": msg.get("message_id"), "filename": p.name, "chat_id": cid}

    def get_updates(self, limit: int = 10) -> Dict[str, Any]:
        res = self._call("getUpdates", {"limit": max(1, min(50, int(limit)))})
        items = []
        for u in (res.get("result") or [])[-int(limit):]:
            m = u.get("message") or u.get("channel_post") or {}
            items.append(
                {
                    "update_id": u.get("update_id"),
                    "chat_id": (m.get("chat") or {}).get("id"),
                    "from": (m.get("from") or {}).get("username") or (m.get("from") or {}).get("first_name", ""),
                    "text": str(m.get("text") or m.get("caption") or "")[:400],
                }
            )
        return {"ok": True, "count": len(items), "updates": items}


class InstagramConnector:
    def __init__(self, cfg: Dict[str, Any], session: requests.Session) -> None:
        self.enabled = bool(cfg.get("enabled", True))
        self.access_token = str(cfg.get("access_token", "")).strip()
        self.ig_user_id = str(cfg.get("ig_user_id", "")).strip()
        self.graph_base = str(cfg.get("base_url") or "https://graph.facebook.com/v21.0").rstrip("/")
        self.session = session

    def is_ready(self) -> bool:
        return self.enabled and bool(self.access_token) and not self.access_token.startswith("PASTE_")

    def _req(self, method: str, endpoint: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.is_ready():
            raise ConnectorError("کانکتور Instagram Graph API تنظیم یا فعال نشده است.")
        p = dict(params or {})
        p["access_token"] = self.access_token
        url = f"{self.graph_base}/{endpoint.lstrip('/')}"
        try:
            resp = self.session.request(method, url, params=p if method == "GET" else None, data=p if method != "GET" else None, timeout=30)
        except Exception as exc:
            raise ConnectorError(_redact(f"Instagram network error: {exc}", [self.access_token])) from None

        try:
            data = resp.json()
        except Exception:
            raise ConnectorError(_redact(f"Instagram non-JSON HTTP {resp.status_code}", [self.access_token])) from None

        if not resp.ok or "error" in data:
            err = (data.get("error") or {}).get("message", resp.text[:200])
            raise ConnectorError(_redact(f"Instagram Graph API error: {err}", [self.access_token]))
        return data

    def _require_uid(self) -> str:
        if not self.ig_user_id:
            raise ConnectorError("شناسه اکانت بیزینسی اینستاگرام (ig_user_id) در تنظیمات وارد نشده است.")
        return self.ig_user_id

    def get_profile(self) -> Dict[str, Any]:
        uid = self._require_uid()
        data = self._req("GET", uid, {"fields": "id,username,name,followers_count,follows_count,media_count,biography"})
        return {"ok": True, "profile": data}

    def list_media(self, limit: int = 10) -> Dict[str, Any]:
        uid = self._require_uid()
        data = self._req("GET", f"{uid}/media", {"fields": "id,caption,media_type,permalink,timestamp,like_count,comments_count", "limit": max(1, min(25, int(limit)))})
        return {"ok": True, "media": data.get("data", [])}

    def publish_photo(self, image_url: str, caption: str = "") -> Dict[str, Any]:
        uid = self._require_uid()
        if not image_url.startswith(("http://", "https://")):
            raise ConnectorError("برای انتشار پست با Instagram Graph API، آدرس عمومی عکس (image_url) الزامی است.")
        container = self._req("POST", f"{uid}/media", {"image_url": image_url, "caption": caption[:2200]})
        cid = container.get("id")
        if not cid:
            raise ConnectorError("ساخت container رسانه در اینستاگرام ناموفق بود.")
        pub = self._req("POST", f"{uid}/media_publish", {"creation_id": cid})
        return {"ok": True, "media_id": pub.get("id"), "creation_id": cid}

    def get_comments(self, media_id: str, limit: int = 15) -> Dict[str, Any]:
        data = self._req("GET", f"{media_id.strip()}/comments", {"fields": "id,text,username,timestamp", "limit": max(1, min(50, int(limit)))})
        return {"ok": True, "comments": data.get("data", [])}

    def reply_comment(self, comment_id: str, message: str) -> Dict[str, Any]:
        data = self._req("POST", f"{comment_id.strip()}/replies", {"message": message[:1000]})
        return {"ok": True, "reply_id": data.get("id")}


class YouTubeConnector:
    def __init__(self, cfg: Dict[str, Any], session: requests.Session) -> None:
        self.enabled = bool(cfg.get("enabled", True))
        self.api_key = str(cfg.get("api_key", "")).strip()
        self.default_channel_id = str(cfg.get("channel_id", "")).strip()
        self.base_url = "https://www.googleapis.com/youtube/v3"
        self.session = session

    def is_ready(self) -> bool:
        return self.enabled and bool(self.api_key) and not self.api_key.startswith("PASTE_")

    def _get(self, resource: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if not self.is_ready():
            raise ConnectorError("کانکتور YouTube Data API تنظیم یا فعال نشده است.")
        p = dict(params)
        p["key"] = self.api_key
        url = f"{self.base_url}/{resource.lstrip('/')}"
        try:
            resp = self.session.get(url, params=p, timeout=25)
        except Exception as exc:
            raise ConnectorError(_redact(f"YouTube network error: {exc}", [self.api_key])) from None

        try:
            data = resp.json()
        except Exception:
            raise ConnectorError(_redact(f"YouTube non-JSON HTTP {resp.status_code}", [self.api_key])) from None

        if not resp.ok or "error" in data:
            err = (data.get("error") or {}).get("message", resp.text[:200])
            raise ConnectorError(_redact(f"YouTube API error: {err}", [self.api_key]))
        return data

    def search(self, query: str, max_results: int = 8, item_type: str = "video") -> Dict[str, Any]:
        data = self._get("search", {"part": "snippet", "q": str(query), "type": str(item_type or "video"), "maxResults": max(1, min(20, int(max_results)))})
        results = []
        for it in data.get("items", []):
            sn = it.get("snippet") or {}
            id_obj = it.get("id") or {}
            vid = id_obj.get("videoId") or id_obj.get("channelId") or id_obj.get("playlistId") or ""
            url = f"https://youtu.be/{vid}" if id_obj.get("videoId") else ""
            results.append({"id": vid, "title": sn.get("title", ""), "channel": sn.get("channelTitle", ""), "published_at": sn.get("publishedAt", ""), "description": str(sn.get("description", ""))[:220], "url": url})
        return {"ok": True, "count": len(results), "results": results}

    def video_details(self, video_id: str) -> Dict[str, Any]:
        vid = video_id.strip()
        m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", vid)
        if m:
            vid = m.group(1)
        data = self._get("videos", {"part": "snippet,statistics,contentDetails", "id": vid})
        items = data.get("items") or []
        if not items:
            raise ConnectorError(f"ویدیو با شناسه {vid} پیدا نشد.")
        v = items[0]
        sn = v.get("snippet") or {}
        st = v.get("statistics") or {}
        cd = v.get("contentDetails") or {}
        return {"ok": True, "id": vid, "title": sn.get("title", ""), "channel": sn.get("channelTitle", ""), "published_at": sn.get("publishedAt", ""), "duration": cd.get("duration", ""), "views": st.get("viewCount", ""), "likes": st.get("likeCount", ""), "comments": st.get("commentCount", ""), "description": str(sn.get("description", ""))[:800], "url": f"https://youtu.be/{vid}"}

    def channel_info(self, channel_id: str = "") -> Dict[str, Any]:
        cid = str(channel_id or self.default_channel_id).strip()
        if not cid:
            raise ConnectorError("شناسه کانال یوتیوب (channel_id) مشخص نیست.")
        data = self._get("channels", {"part": "snippet,statistics", "id": cid})
        items = data.get("items") or []
        if not items:
            raise ConnectorError(f"کانال {cid} پیدا نشد.")
        c = items[0]
        sn = c.get("snippet") or {}
        st = c.get("statistics") or {}
        return {"ok": True, "id": cid, "title": sn.get("title", ""), "subscribers": st.get("subscriberCount", ""), "views": st.get("viewCount", ""), "videos": st.get("videoCount", ""), "description": str(sn.get("description", ""))[:500]}

    def playlist_items(self, playlist_id: str, max_results: int = 10) -> Dict[str, Any]:
        data = self._get("playlistItems", {"part": "snippet", "playlistId": playlist_id.strip(), "maxResults": max(1, min(25, int(max_results)))})
        items = []
        for it in data.get("items", []):
            sn = it.get("snippet") or {}
            vid = (sn.get("resourceId") or {}).get("videoId", "")
            items.append({"title": sn.get("title", ""), "video_id": vid, "url": f"https://youtu.be/{vid}" if vid else "", "published_at": sn.get("publishedAt", "")})
        return {"ok": True, "count": len(items), "items": items}


def register_connectors_on_toolbox(toolbox: Any, connectors_cfg: Dict[str, Any], proxy: str = "") -> Dict[str, bool]:
    sess = requests.Session()
    if proxy and proxy.lower() != "direct":
        sess.trust_env = False
        sess.proxies = {"http": proxy, "https": proxy}
    else:
        sess.trust_env = True

    tg = TelegramConnector(connectors_cfg.get("telegram") or {}, sess)
    ig = InstagramConnector(connectors_cfg.get("instagram") or {}, sess)
    yt = YouTubeConnector(connectors_cfg.get("youtube") or {}, sess)

    def _safe(fn: Callable[..., Dict[str, Any]]) -> Callable[..., Dict[str, Any]]:
        def wrapper(**kwargs: Any) -> Dict[str, Any]:
            try:
                return fn(**kwargs)
            except ConnectorError as exc:
                return {"ok": False, "error": str(exc)}
            except Exception as exc:
                return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return wrapper

    toolbox._tools["telegram_send_message"] = _safe(tg.send_message)
    toolbox._tools["telegram_send_photo"] = _safe(lambda path, chat_id="", caption="": tg.send_file(path=path, chat_id=chat_id, caption=caption, as_photo=True))
    toolbox._tools["telegram_send_document"] = _safe(lambda path, chat_id="", caption="": tg.send_file(path=path, chat_id=chat_id, caption=caption, as_photo=False))
    toolbox._tools["telegram_get_updates"] = _safe(tg.get_updates)

    toolbox._tools["instagram_get_profile"] = _safe(ig.get_profile)
    toolbox._tools["instagram_list_media"] = _safe(ig.list_media)
    toolbox._tools["instagram_publish_photo"] = _safe(ig.publish_photo)
    toolbox._tools["instagram_get_comments"] = _safe(ig.get_comments)
    toolbox._tools["instagram_reply_comment"] = _safe(ig.reply_comment)

    toolbox._tools["youtube_search"] = _safe(yt.search)
    toolbox._tools["youtube_video_details"] = _safe(yt.video_details)
    toolbox._tools["youtube_channel_info"] = _safe(yt.channel_info)
    toolbox._tools["youtube_playlist_items"] = _safe(yt.playlist_items)

    desc_lines = [
        "[کانکتورهای مستقیم Telegram / Instagram Graph / YouTube Data API v3]",
        f"• Telegram ({'فعال' if tg.is_ready() else 'غیرفعال'}): telegram_send_message({{\"text\":\"...\",\"chat_id\":\"\"}}) | telegram_send_photo | telegram_send_document | telegram_get_updates",
        f"• Instagram Graph ({'فعال' if ig.is_ready() else 'غیرفعال'}): instagram_get_profile | instagram_list_media | instagram_publish_photo({{\"image_url\":\"...\",\"caption\":\"\"}}) | instagram_get_comments | instagram_reply_comment",
        f"• YouTube ({'فعال' if yt.is_ready() else 'غیرفعال'}): youtube_search({{\"query\":\"...\",\"max_results\":8}}) | youtube_video_details({{\"video_id\":\"...\"}}) | youtube_channel_info | youtube_playlist_items",
    ]
    if hasattr(toolbox, "add_extra_description"):
        toolbox.add_extra_description("\n".join(desc_lines))

    return {"telegram": tg.is_ready(), "instagram": ig.is_ready(), "youtube": yt.is_ready()}
