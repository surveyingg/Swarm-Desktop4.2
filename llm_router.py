"""Multi-provider LLM Router for Swarm Agent v3.5 (Gemini, OpenAI, Anthropic, OpenRouter, DeepSeek, Groq, Mistral, xAI, Ollama/Jan)."""

from __future__ import annotations

import base64
import logging
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests

logger = logging.getLogger("android_agent.llm")

PROVIDER_PRESETS: Dict[str, Dict[str, Any]] = {
    "gemini": {"label": "Google Gemini", "type": "gemini", "base_url": "", "default_model": "gemini-3.5-flash-lite", "needs_key": True},
    "openai": {"label": "OpenAI (ChatGPT)", "type": "openai_compatible", "base_url": "https://api.openai.com/v1", "default_model": "gpt-4o-mini", "needs_key": True},
    "anthropic": {"label": "Anthropic (Claude)", "type": "anthropic", "base_url": "https://api.anthropic.com/v1", "default_model": "claude-3-5-haiku-latest", "needs_key": True},
    "openrouter": {"label": "OpenRouter", "type": "openai_compatible", "base_url": "https://openrouter.ai/api/v1", "default_model": "google/gemini-2.0-flash-001", "needs_key": True},
    "deepseek": {"label": "DeepSeek", "type": "openai_compatible", "base_url": "https://api.deepseek.com/v1", "default_model": "deepseek-chat", "needs_key": True},
    "groq": {"label": "Groq", "type": "openai_compatible", "base_url": "https://api.groq.com/openai/v1", "default_model": "llama-3.3-70b-versatile", "needs_key": True},
    "mistral": {"label": "Mistral AI", "type": "openai_compatible", "base_url": "https://api.mistral.ai/v1", "default_model": "mistral-small-latest", "needs_key": True},
    "xai": {"label": "xAI (Grok)", "type": "openai_compatible", "base_url": "https://api.x.ai/v1", "default_model": "grok-2-latest", "needs_key": True},
    "ollama": {"label": "Ollama (محلی)", "type": "openai_compatible", "base_url": "http://127.0.0.1:11434/v1", "default_model": "qwen2.5:7b", "needs_key": False},
    "jan": {"label": "Jan (محلی)", "type": "openai_compatible", "base_url": "http://127.0.0.1:1337/v1", "default_model": "Qwen3_8-2B-Q4_K_M", "needs_key": False},
    "custom": {"label": "سفارشی (OpenAI-Compatible)", "type": "openai_compatible", "base_url": "https://api.example.com/v1", "default_model": "model-name", "needs_key": True},
}


class LLMRouterError(Exception):
    """Raised when all configured LLM providers fail."""


class LLMRouter:
    def __init__(
        self,
        providers: List[Dict[str, Any]],
        proxy: str = "",
        cooldown_sec: int = 180,
        hard_error_cooldown_sec: int = 3600,
        transient_retries: int = 1,
    ) -> None:
        self.providers = providers
        self.providers_by_name: Dict[str, Dict[str, Any]] = {
            str(p.get("name")): p for p in providers if p.get("name")
        }
        self.proxy = proxy.strip()
        self.cooldown_sec = cooldown_sec
        self.hard_error_cooldown_sec = hard_error_cooldown_sec
        self.transient_retries = transient_retries
        self._cooldown_until: Dict[str, float] = {}

        self.remote_session = requests.Session()
        if self.proxy.lower() == "direct":
            self.remote_session.trust_env = False
        elif self.proxy:
            self.remote_session.trust_env = False
            self.remote_session.proxies = {"http": self.proxy, "https": self.proxy}
        else:
            self.remote_session.trust_env = True

        self.local_session = requests.Session()
        self.local_session.trust_env = False

    def _is_local_provider(self, provider: Dict[str, Any]) -> bool:
        if provider.get("use_proxy") is False:
            return True
        base_url = str(provider.get("base_url", "")).strip()
        if not base_url:
            return False
        host = (urlparse(base_url).hostname or "").lower()
        return (
            host in ("127.0.0.1", "localhost", "::1")
            or host.startswith("192.168.")
            or host.startswith("10.")
            or host.startswith("172.16.")
        )

    def _session_for(self, provider: Dict[str, Any]) -> requests.Session:
        return self.local_session if self._is_local_provider(provider) else self.remote_session

    def proxy_summary(self) -> str:
        if self.proxy.lower() == "direct":
            return "direct (اتصال مستقیم / TUN)"
        if self.proxy:
            return f"explicit ({self.proxy})"
        env_proxies = urllib.request.getproxies()
        if env_proxies:
            return f"env ({env_proxies})"
        return "auto (VPN TUN یا مستقیم)"

    def _is_configured(self, provider: Dict[str, Any]) -> bool:
        if not provider.get("enabled", True):
            return False
        if self._is_local_provider(provider):
            return bool(str(provider.get("base_url", "")).strip() and str(provider.get("model", "")).strip())
        key = str(provider.get("api_key", "")).strip()
        if not key or key.startswith("PASTE_"):
            return False
        return True

    def get_configured_names(self) -> List[str]:
        return [str(p.get("name")) for p in self.providers if p.get("name") and self._is_configured(p)]

    def _ordered_candidates(self, provider_order: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        now = time.time()
        ordered: List[Dict[str, Any]] = []
        seen: set[str] = set()

        if provider_order:
            for name in provider_order:
                p = self.providers_by_name.get(name)
                if p and self._is_configured(p) and name not in seen:
                    ordered.append(p)
                    seen.add(name)

        for p in self.providers:
            name = str(p.get("name", ""))
            if name and name not in seen and self._is_configured(p):
                ordered.append(p)
                seen.add(name)

        ready = [p for p in ordered if self._cooldown_until.get(str(p.get("name")), 0) <= now]
        cooled = [p for p in ordered if self._cooldown_until.get(str(p.get("name")), 0) > now]
        return ready + cooled

    def _is_transient_error(self, msg: str) -> bool:
        low = msg.lower()
        return any(
            k in low
            for k in ("http 503", "http 502", "http 504", "http 500", "unavailable", "overloaded", "timed out")
        )

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        provider_order: Optional[List[str]] = None,
        max_tokens: Optional[int] = None,
        strict_order_only: bool = False,
        attachments: Optional[List[Dict[str, str]]] = None,
    ) -> Tuple[str, str]:
        if strict_order_only and provider_order:
            now = time.time()
            raw = [
                self.providers_by_name[n]
                for n in provider_order
                if n in self.providers_by_name and self._is_configured(self.providers_by_name[n])
            ]
            candidates = (
                [p for p in raw if self._cooldown_until.get(str(p.get("name")), 0) <= now]
                + [p for p in raw if self._cooldown_until.get(str(p.get("name")), 0) > now]
            )
        else:
            candidates = self._ordered_candidates(provider_order=provider_order)

        if not candidates:
            raise LLMRouterError("هیچ کلید API فعالی در تنظیمات مدل‌های زبانی ثبت نشده است.")

        errors: List[str] = []
        for provider in candidates:
            name = str(provider.get("name", "unknown"))
            ptype = str(provider.get("type", "openai_compatible")).strip().lower()
            is_local = self._is_local_provider(provider)
            retries = 0 if is_local else self.transient_retries

            for attempt in range(retries + 1):
                try:
                    if ptype == "gemini":
                        text = self._call_gemini(provider, messages, temperature, max_tokens=max_tokens, attachments=attachments)
                    elif ptype == "anthropic":
                        text = self._call_anthropic(provider, messages, temperature, max_tokens=max_tokens, attachments=attachments)
                    elif ptype in ("openai_compatible", "openai", "openrouter", "deepseek", "groq", "mistral", "xai", "ollama", "jan"):
                        text = self._call_openai_compatible(provider, messages, temperature, max_tokens=max_tokens, attachments=attachments)
                    else:
                        raise ValueError(f"Unsupported provider type: {ptype}")

                    if text and text.strip():
                        return text.strip(), name
                    raise ValueError("Empty response from model.")
                except Exception as exc:
                    err_str = str(exc)
                    if attempt < retries and self._is_transient_error(err_str):
                        time.sleep(2 * (attempt + 1))
                        continue

                    err_msg = f"{name}: {err_str}"
                    logger.warning("LLM provider failed -> %s (switching to next)", err_msg)
                    errors.append(err_msg)
                    low = err_str.lower()

                    if not is_local:
                        if any(k in low for k in ("http 404", "not found", "no longer available", "unexpected model")):
                            self._cooldown_until[name] = time.time() + self.hard_error_cooldown_sec
                        elif any(
                            k in low
                            for k in ("429", "quota", "rate", "limit", "402", "insufficient", "503", "unavailable", "location is not supported")
                        ):
                            self._cooldown_until[name] = time.time() + self.cooldown_sec
                    break

        raise LLMRouterError("All LLM providers failed: " + " | ".join(errors))

    def chat_with_audio(
        self,
        audio_path: str,
        mime_type: str,
        system_prompt: str,
        history: Optional[List[Dict[str, str]]] = None,
        temperature: float = 0.3,
        max_tokens: int = 500,
    ) -> Tuple[str, str]:
        audio_file = Path(audio_path)
        if not audio_file.is_file():
            raise LLMRouterError("فایل صوتی ضبط‌شده پیدا نشد.")
        b64_audio = base64.b64encode(audio_file.read_bytes()).decode("ascii")

        gemini_candidates = [
            p for p in self._ordered_candidates()
            if str(p.get("type", "")).lower() == "gemini" and "gemma" not in str(p.get("model", "")).lower()
        ]
        if not gemini_candidates:
            raise LLMRouterError("برای ارسال مستقیم فایل صوتی، حداقل یک مدل Gemini فعال در تنظیمات لازم است.")

        contents: List[Dict[str, Any]] = []
        for msg in (history or [])[-8:]:
            r = "model" if msg.get("role") == "assistant" else "user"
            contents.append({"role": r, "parts": [{"text": str(msg.get("content", ""))}]})
        contents.append(
            {
                "role": "user",
                "parts": [
                    {"text": "به فایل صوتی کاربر با دقت گوش بده و مستقیم، کوتاه و محاوره‌ای به فارسی پاسخ بده."},
                    {"inline_data": {"mime_type": mime_type, "data": b64_audio}},
                ],
            }
        )

        body: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": temperature, "maxOutputTokens": int(max_tokens)},
        }
        if system_prompt:
            body["systemInstruction"] = {"parts": [{"text": system_prompt}]}

        errors: List[str] = []
        for prov in gemini_candidates:
            name = str(prov.get("name", "gemini"))
            model = str(prov.get("model", "gemini-3.5-flash-lite"))
            api_key = str(prov.get("api_key", "")).strip()
            timeout = int(prov.get("timeout_sec", 60))
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                resp = self.remote_session.post(
                    url,
                    headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                    json=body,
                    timeout=timeout,
                )
                if not resp.ok:
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:250]}")
                data = resp.json()
                cands = data.get("candidates") or []
                if not cands:
                    raise RuntimeError("No candidates returned")
                parts = cands[0].get("content", {}).get("parts", [])
                out = "".join(str(p.get("text", "")) for p in parts).strip()
                if out:
                    return out, name
                raise RuntimeError("Empty audio reply")
            except Exception as exc:
                errors.append(f"{name}: {exc}")
        raise LLMRouterError("Audio chat failed: " + " | ".join(errors))

    def _call_gemini(
        self,
        provider: Dict[str, Any],
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: Optional[int] = None,
        attachments: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        api_key = provider["api_key"].strip()
        model = provider.get("model", "gemini-3.5-flash-lite")
        timeout = int(provider.get("timeout_sec", 60))
        is_gemma = "gemma" in model.lower()

        system_texts: List[str] = []
        contents: List[Dict[str, Any]] = []
        for msg in messages:
            role = msg.get("role", "user")
            text = str(msg.get("content", ""))
            if role == "system":
                system_texts.append(text)
            else:
                gemini_role = "model" if role == "assistant" else "user"
                contents.append({"role": gemini_role, "parts": [{"text": text}]})

        if is_gemma and system_texts:
            merged_sys = "\n\n".join(system_texts)
            if contents and contents[0]["role"] == "user":
                contents[0]["parts"][0]["text"] = f"{merged_sys}\n\n---\n\n{contents[0]['parts'][0]['text']}"
            else:
                contents.insert(0, {"role": "user", "parts": [{"text": merged_sys}]})

        if attachments and contents and not is_gemma:
            last_user = next((c for c in reversed(contents) if c.get("role") == "user"), None)
            if last_user is not None:
                for att in attachments:
                    mt = str(att.get("mime_type", ""))
                    b64 = str(att.get("b64", ""))
                    if b64 and (mt.startswith("image/") or mt == "application/pdf"):
                        last_user["parts"].append({"inline_data": {"mime_type": mt, "data": b64}})

        gen_cfg: Dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None and max_tokens > 0:
            gen_cfg["maxOutputTokens"] = int(max_tokens)

        body: Dict[str, Any] = {"contents": contents, "generationConfig": gen_cfg}
        if not is_gemma and system_texts:
            body["systemInstruction"] = {"parts": [{"text": t} for t in system_texts]}

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
        resp = self.remote_session.post(url, headers=headers, json=body, timeout=timeout)
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")

        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"No candidates returned: {data}")
        parts = candidates[0].get("content", {}).get("parts", [])
        return "".join(str(p.get("text", "")) for p in parts)

    def _call_anthropic(
        self,
        provider: Dict[str, Any],
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: Optional[int] = None,
        attachments: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        api_key = str(provider.get("api_key", "")).strip()
        base_url = str(provider.get("base_url") or "https://api.anthropic.com/v1").rstrip("/")
        model = str(provider.get("model") or "claude-3-5-haiku-latest")
        timeout = int(provider.get("timeout_sec", 75))

        system_texts: List[str] = []
        anth_msgs: List[Dict[str, str]] = []
        for msg in messages:
            role = str(msg.get("role", "user")).lower()
            content = str(msg.get("content", ""))
            if role == "system":
                system_texts.append(content)
            else:
                arole = "assistant" if role == "assistant" else "user"
                if anth_msgs and anth_msgs[-1]["role"] == arole:
                    anth_msgs[-1]["content"] += "\n\n" + content
                else:
                    anth_msgs.append({"role": arole, "content": content})

        if not anth_msgs:
            anth_msgs.append({"role": "user", "content": "Hello"})

        if attachments:
            img_atts = [a for a in attachments if str(a.get("mime_type", "")).startswith("image/") and a.get("b64")]
            if img_atts and anth_msgs and anth_msgs[-1]["role"] == "user":
                blocks: List[Dict[str, Any]] = []
                for a in img_atts:
                    blocks.append({"type": "image", "source": {"type": "base64", "media_type": a["mime_type"], "data": a["b64"]}})
                blocks.append({"type": "text", "text": str(anth_msgs[-1]["content"])})
                anth_msgs[-1]["content"] = blocks  # type: ignore[assignment]

        body: Dict[str, Any] = {
            "model": model,
            "max_tokens": int(max_tokens) if (max_tokens and max_tokens > 0) else 2048,
            "temperature": temperature,
            "messages": anth_msgs,
        }
        if system_texts:
            body["system"] = "\n\n".join(system_texts)

        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        resp = self._session_for(provider).post(f"{base_url}/messages", headers=headers, json=body, timeout=timeout)
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")

        data = resp.json()
        blocks = data.get("content") or []
        return "".join(str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text")

    def _call_openai_compatible(
        self,
        provider: Dict[str, Any],
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: Optional[int] = None,
        attachments: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        api_key = str(provider.get("api_key", "")).strip()
        base_url = str(provider.get("base_url") or "https://api.openai.com/v1").rstrip("/")
        model = str(provider["model"])
        timeout = int(provider.get("timeout_sec", 90))
        session = self._session_for(provider)

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        if "openrouter.ai" in base_url.lower():
            headers["HTTP-Referer"] = "https://aia.zpir.ir"
            headers["X-Title"] = "Swarm AI Agent"

        send_msgs: List[Dict[str, Any]] = [dict(m) for m in messages]
        if attachments:
            img_atts = [a for a in attachments if str(a.get("mime_type", "")).startswith("image/") and a.get("b64")]
            if img_atts and send_msgs and send_msgs[-1].get("role") == "user":
                parts_oai: List[Dict[str, Any]] = [{"type": "text", "text": str(send_msgs[-1].get("content", ""))}]
                for a in img_atts:
                    parts_oai.append({"type": "image_url", "image_url": {"url": f"data:{a['mime_type']};base64,{a['b64']}"}})
                send_msgs[-1]["content"] = parts_oai

        body: Dict[str, Any] = {"model": model, "messages": send_msgs, "temperature": temperature}
        if max_tokens is not None and max_tokens > 0:
            body["max_tokens"] = int(max_tokens)

        url = f"{base_url}/chat/completions"
        resp = session.post(url, headers=headers, json=body, timeout=timeout)
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"No choices returned: {data}")
        msg_obj = choices[0].get("message") or {}
        content = msg_obj.get("content", "")
        if isinstance(content, list):
            return "".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
        return str(content or "")
