"""Smart Task Classifier & Capability-Aware Model Dispatcher (v4.1 / v3.7)."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List

from llm_router import LLMRouter

logger = logging.getLogger("swarm.task_router")

DEFAULT_CLASSIFIER_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemma-4-26b-a4b-it",
    "gemini-2.5-flash",
    "gemini-4-neon",
]

DEFAULT_TASK_PROFILES: Dict[str, Dict[str, Any]] = {
    "simple": {
        "label": "ساده و سریع (کمترین مصرف توکن)",
        "max_output_tokens": 1400,
        "temperature": 0.15,
        "models": [
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemma-4-26b-a4b-it",
            "gemini-2.5-flash",
            "gemini-4-neon",
            "gemini-3.7-flash",
        ],
    },
    "general": {
        "label": "عمومی و روزمره (متعادل)",
        "max_output_tokens": 3200,
        "temperature": 0.25,
        "models": [
            "gemini-3.7-flash",
            "gemini-3.8-flash",
            "gemini-2.5-flash",
            "gemini-4-neon",
            "gemini-3.6-flash",
            "gemini-3.5-flash-lite",
            "gemma-4-31b-it",
        ],
    },
    "coding": {
        "label": "کدنویسی، ساخت سایت، دیباگ و اسکریپت",
        "max_output_tokens": 6144,
        "temperature": 0.15,
        "models": [
            "gemini-3.1-pro-customtools",
            "gemini-3.1-pro",
            "gemini-pro-latest",
            "gemini-3.8-flash",
            "gemini-3.7-flash",
            "gemini-2.5-flash",
            "gemini-4-neon",
            "gemini-3.6-flash",
            "gemma-4-31b-it",
        ],
    },
    "complex": {
        "label": "تحلیل عمیق، معماری، پژوهش وب و پروژه چندمرحله‌ای",
        "max_output_tokens": 6144,
        "temperature": 0.2,
        "models": [
            "gemini-3.1-pro",
            "gemini-3.1-pro-customtools",
            "gemini-pro-latest",
            "gemini-3.8-flash",
            "gemini-3.7-flash",
            "gemini-2.5-flash",
            "gemini-4-neon",
            "gemma-4-31b-it",
        ],
    },
}


@dataclass
class RoutePlan:
    category: str
    label: str
    classifier_used: str
    reason: str
    provider_chain: List[str]
    max_output_tokens: int
    temperature: float


class SmartTaskRouter:
    def __init__(self, llm: LLMRouter, routing_config: Dict[str, Any] | None = None) -> None:
        self.llm = llm
        cfg = routing_config or {}
        self.use_ai_classifier: bool = bool(cfg.get("use_ai_classifier", False))
        self.classifier_models: List[str] = list(cfg.get("classifier_models") or DEFAULT_CLASSIFIER_MODELS)
        self.profiles: Dict[str, Dict[str, Any]] = cfg.get("task_profiles") or DEFAULT_TASK_PROFILES

    def _heuristic_classify(self, title: str, instruction: str) -> tuple[str, str]:
        text = f"{title}\n{instruction}".lower()
        complex_kw = (
            "معماری", "طراحی سیستم", "اجماع", "تحلیل کامل", "چند ایجنت",
            "سایت کامل", "پنل مدیریتی", "فروشگاه", "پژوهش", "تحقیق", "وب را بگرد",
            "درآمد", "نسخه کامل", "نصب روی هاست", "بررسی کن", "مشابه",
            "architecture", "consensus", "multi-agent", "review", "research", "full website",
        )
        coding_kw = (
            "python", "php", "sql", "html", "css", "javascript", "api", "script",
            "code", "debug", "bash", "cpanel", "zip",
            "کد", "اسکریپت", "خطا", "سایت", "پنل", "دیتابیس", "ربات", "برنامه", "فایل نصبی",
        )
        simple_kw = (
            "battery", "notify", "notification", "vibrate", "torch", "clipboard",
            "باتری", "اعلان", "نوتیفیکیشن", "چراغ", "ویبره", "مشخصات گوشی", "کلیپ‌بورد", "سلام",
        )

        if any(k in text for k in complex_kw) or len(text) > 900:
            return "complex", "تشخیص هوشمند: پروژه تحلیلی/ساخت کامل"
        if any(k in text for k in coding_kw):
            return "coding", "تشخیص هوشمند: کدنویسی/ساخت سایت/اسکریپت"
        if any(k in text for k in simple_kw) and len(text) < 280:
            return "simple", "تشخیص هوشمند: دستور سریع"
        return "general", "تشخیص هوشمند: وظیفه عمومی"

    def _ai_classify(self, title: str, instruction: str) -> tuple[str, str, str]:
        compact_desc = f"Title: {title[:120]}\nTask: {instruction[:450]}"
        messages = [
            {
                "role": "system",
                "content": (
                    "Classify the task into ONE category for optimal LLM routing:\n"
                    "- simple: battery/notification/clipboard/torch/greeting\n"
                    "- general: normal Q&A, summary, translation\n"
                    "- coding: writing/fixing code, scripts, SQL, website building\n"
                    "- complex: full project, architecture, deep web research, multi-agent planning\n"
                    'Reply ONLY JSON: {"c":"simple|general|coding|complex","r":"5-word Persian reason"}'
                ),
            },
            {"role": "user", "content": compact_desc},
        ]
        reply, used_model = self.llm.chat(
            messages=messages,
            temperature=0.0,
            provider_order=self.classifier_models,
            max_tokens=80,
            strict_order_only=True,
        )
        match = re.search(r"\{.*\}", reply, flags=re.DOTALL)
        if not match:
            raise ValueError(f"Non-JSON classifier response: {reply[:80]}")
        obj = json.loads(match.group(0))
        cat = str(obj.get("c", "general")).strip().lower()
        if cat not in self.profiles:
            cat = "general"
        return cat, str(obj.get("r", "طبقه‌بندی هوشمند")).strip(), used_model

    def plan_for_task(self, title: str, instruction: str, force_category: str = "") -> RoutePlan:
        if force_category in self.profiles:
            category = force_category
            reason = "دسته تعیین‌شده توسط سیستم"
            classifier_used = "forced"
        elif self.use_ai_classifier:
            try:
                category, reason, classifier_used = self._ai_classify(title, instruction)
            except Exception as exc:
                logger.warning("AI classifier failed (%s); falling back to heuristic.", exc)
                category, reason = self._heuristic_classify(title, instruction)
                classifier_used = "heuristic-fallback"
        else:
            category, reason = self._heuristic_classify(title, instruction)
            classifier_used = "heuristic-zero-token"

        profile = self.profiles.get(category) or self.profiles.get("general") or DEFAULT_TASK_PROFILES["general"]
        configured = self.llm.get_configured_names()
        configured_set = set(configured)
        # Prioritize profile models first, then append all remaining configured models (e.g. Claude, GPT-4o, DeepSeek, Ollama)
        chain = [m for m in profile.get("models", []) if m in configured_set]
        for m in configured:
            if m not in chain:
                chain.append(m)

        return RoutePlan(
            category=category,
            label=str(profile.get("label", category)),
            classifier_used=classifier_used,
            reason=reason,
            provider_chain=chain,
            max_output_tokens=int(profile.get("max_output_tokens", 4096)),
            temperature=float(profile.get("temperature", 0.2)),
        )
