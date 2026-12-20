"""Zero-Dependency Web Search & Webpage Reader for Swarm Agent (Android v3.7 & Windows v4.1).

Uses only `requests` + Python stdlib (`re`, `html`, `urllib.parse`), fully proxy/VPN-aware.
© 2026 Mostafa Abbasi | +989125123036 | surveyigngg@gmail.com
"""

from __future__ import annotations

import html
import re
import urllib.parse
from typing import Any, Dict, List

import requests

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _make_session(proxy: str = "") -> requests.Session:
    sess = requests.Session()
    p = (proxy or "").strip()
    if p.lower() == "direct":
        sess.trust_env = False
    elif p:
        sess.trust_env = False
        sess.proxies = {"http": p, "https": p}
    else:
        sess.trust_env = True
    sess.headers.update(
        {
            "User-Agent": _USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
        }
    )
    return sess


def _unwrap_ddg_url(href: str) -> str:
    raw = html.unescape(href or "").strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urllib.parse.urlparse(raw)
    qs = urllib.parse.parse_qs(parsed.query)
    if "uddg" in qs and qs["uddg"]:
        return urllib.parse.unquote(qs["uddg"][0])
    return raw


def _strip_tags(fragment: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(txt)).strip()


def web_search(query: str, limit: int = 8, proxy: str = "") -> Dict[str, Any]:
    """Searches the live web (DuckDuckGo HTML -> Lite -> Wikipedia fallback) and returns clean results."""
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "عبارت جستجو (query) خالی است."}
    lim = max(1, min(15, int(limit)))
    sess = _make_session(proxy)
    results: List[Dict[str, str]] = []
    source_used = ""
    errors: List[str] = []

    # 1. DuckDuckGo HTML endpoint
    try:
        r = sess.post("https://html.duckduckgo.com/html/", data={"q": q, "kl": "wt-wt"}, timeout=18)
        if r.ok and r.text:
            links = re.findall(
                r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>',
                r.text,
                flags=re.IGNORECASE,
            )
            snippets = re.findall(
                r'class="result__snippet"[^>]*>([\s\S]*?)</(?:a|div|span)>',
                r.text,
                flags=re.IGNORECASE,
            )
            for idx, (href, title_html) in enumerate(links[:lim]):
                url = _unwrap_ddg_url(href)
                title = _strip_tags(title_html)
                snip = _strip_tags(snippets[idx]) if idx < len(snippets) else ""
                if title and url.startswith(("http://", "https://")):
                    results.append({"title": title[:180], "url": url, "snippet": snip[:320]})
            if results:
                source_used = "duckduckgo_html"
    except Exception as exc:
        errors.append(f"ddg_html: {exc}")

    # 2. DuckDuckGo Lite fallback
    if not results:
        try:
            r = sess.post("https://lite.duckduckgo.com/lite/", data={"q": q}, timeout=18)
            if r.ok and r.text:
                links = re.findall(
                    r'<a[^>]*class=[\'"]result-link[\'"][^>]*href=[\'"]([^\'"]+)[\'"][^>]*>([\s\S]*?)</a>',
                    r.text,
                    flags=re.IGNORECASE,
                )
                snippets = re.findall(
                    r'<td[^>]*class=[\'"]result-snippet[\'"][^>]*>([\s\S]*?)</td>',
                    r.text,
                    flags=re.IGNORECASE,
                )
                for idx, (href, title_html) in enumerate(links[:lim]):
                    url = _unwrap_ddg_url(href)
                    title = _strip_tags(title_html)
                    snip = _strip_tags(snippets[idx]) if idx < len(snippets) else ""
                    if title and url.startswith(("http://", "https://")):
                        results.append({"title": title[:180], "url": url, "snippet": snip[:320]})
                if results:
                    source_used = "duckduckgo_lite"
        except Exception as exc:
            errors.append(f"ddg_lite: {exc}")

    # 3. Wikipedia API fallback (especially useful for factual/Persian research)
    if not results:
        lang = "fa" if any("\u0600" <= ch <= "\u06FF" for ch in q) else "en"
        try:
            r = sess.get(
                f"https://{lang}.wikipedia.org/w/api.php",
                params={"action": "query", "list": "search", "srsearch": q, "utf8": 1, "format": "json", "srlimit": lim},
                timeout=15,
            )
            if r.ok:
                data = r.json()
                for item in (data.get("query") or {}).get("search", [])[:lim]:
                    t = str(item.get("title", ""))
                    if t:
                        results.append(
                            {
                                "title": t,
                                "url": f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(t.replace(' ', '_'))}",
                                "snippet": _strip_tags(str(item.get("snippet", "")))[:320],
                            }
                        )
                if results:
                    source_used = f"wikipedia_{lang}"
        except Exception as exc:
            errors.append(f"wiki: {exc}")

    if not results:
        return {
            "ok": False,
            "query": q,
            "error": "نتیجه‌ای از موتور جستجو دریافت نشد (اتصال اینترنت یا VPN را بررسی کنید). " + " | ".join(errors),
        }

    return {"ok": True, "query": q, "source": source_used, "count": len(results), "results": results}


def web_fetch(url: str, max_chars: int = 14000, extract_links: bool = True, proxy: str = "") -> Dict[str, Any]:
    """Fetches a webpage and extracts its title, meta description, headings, readable text, and key links."""
    u = (url or "").strip()
    if not u:
        return {"ok": False, "error": "آدرس سایت (url) خالی است."}
    if not u.startswith(("http://", "https://")):
        u = "https://" + u

    sess = _make_session(proxy)
    try:
        resp = sess.get(u, timeout=22, allow_redirects=True)
    except Exception as exc:
        return {"ok": False, "url": u, "error": f"خطا در دریافت صفحه: {exc}"}

    ctype = str(resp.headers.get("Content-Type", "")).lower()
    if resp.encoding is None or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding or "utf-8"
    raw = resp.text or ""

    if "json" in ctype or "text/plain" in ctype:
        return {
            "ok": 200 <= resp.status_code < 400,
            "url": resp.url,
            "status_code": resp.status_code,
            "content_type": ctype,
            "text": raw[: max(1000, min(30000, int(max_chars)))],
        }

    title_m = re.search(r"<title[^>]*>([\s\S]*?)</title>", raw, flags=re.IGNORECASE)
    title = _strip_tags(title_m.group(1)) if title_m else ""

    desc_m = re.search(
        r'<meta[^>]+name=[\'"]description[\'"][^>]+content=[\'"]([^\'"]+)[\'"]',
        raw,
        flags=re.IGNORECASE,
    ) or re.search(
        r'<meta[^>]+content=[\'"]([^\'"]+)[\'"][^>]+name=[\'"]description[\'"]',
        raw,
        flags=re.IGNORECASE,
    )
    meta_desc = html.unescape(desc_m.group(1)).strip() if desc_m else ""

    headings = [
        _strip_tags(h)
        for h in re.findall(r"<h[1-3][^>]*>([\s\S]*?)</h[1-3]>", raw, flags=re.IGNORECASE)
    ]
    headings = [h for h in headings if h][:25]

    links: List[Dict[str, str]] = []
    if extract_links:
        seen_urls = set()
        for href, label_html in re.findall(r'<a[^>]+href=[\'"]([^\'"]+)[\'"][^>]*>([\s\S]*?)</a>', raw, flags=re.IGNORECASE):
            href = href.strip()
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            abs_url = urllib.parse.urljoin(resp.url, href)
            if abs_url in seen_urls:
                continue
            label = _strip_tags(label_html)[:90]
            if label:
                seen_urls.add(abs_url)
                links.append({"text": label, "url": abs_url})
            if len(links) >= 30:
                break

    # Clean readable body text
    cleaned = re.sub(r"<!--[\s\S]*?-->", " ", raw)
    cleaned = re.sub(r"<(script|style|noscript|svg|iframe)[^>]*>[\s\S]*?</\1>", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</?(p|div|br|li|tr|h[1-6]|section|article|header|footer|nav)[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    text_body = "\n".join(ln for ln in lines if ln)
    lim = max(1000, min(30000, int(max_chars)))

    return {
        "ok": 200 <= resp.status_code < 400,
        "url": resp.url,
        "status_code": resp.status_code,
        "title": title,
        "description": meta_desc,
        "headings": headings,
        "text": text_body[:lim],
        "links": links,
    }
