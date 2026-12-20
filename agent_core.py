"""Autonomous Windows Swarm Agent Core v4.1 (30-Step Engine, Self-Healing JSON, Web Research & Subtask Delegation)."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from hub_client import HubClient
from llm_router import LLMRouter
from smart_exec import (
    _action_signature,
    compact_messages,
    looks_like_broken_tool_json,
    parse_agent_json,
    strip_thinking_tags,
)
from task_router import SmartTaskRouter
from win_tools import WindowsToolbox

logger = logging.getLogger("win_agent.core")


def extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    return parse_agent_json(text)


class WindowsAgentCore:
    def __init__(
        self,
        agent_uid: str,
        hub: HubClient,
        llm: LLMRouter,
        toolbox: WindowsToolbox,
        task_router: SmartTaskRouter,
        roles: Optional[List[str]] = None,
        max_steps: int = 30,
    ) -> None:
        self.agent_uid = agent_uid
        self.hub = hub
        self.llm = llm
        self.toolbox = toolbox
        self.task_router = task_router
        self.roles = [str(r).lower() for r in (roles or ["planner", "executor", "reviewer"])]
        self.max_steps = max(5, min(40, int(max_steps)))

    def has_role(self, role: str) -> bool:
        return role.lower() in self.roles

    def _build_system_prompt(self) -> str:
        return (
            f"تو ایجنت هوشمند دسترسی کامل ویندوز با شناسه `{self.agent_uid}` در شبکه Swarm هستی (حداکثر {self.max_steps} گام در هر وظیفه).\n"
            f"{self.toolbox.tool_descriptions()}\n"
            "قوانین حیاتی اجرا:\n"
            "- در هر نوبت فقط یک آبجکت JSON معتبر برگردان (بدون متن اضافه بیرون JSON).\n"
            '- اجرای ابزار: {"thought":"دلیل کوتاه","action":"نام_ابزار","args":{...}}\n'
            '- اتمام کار پس از ساخت و بررسی کامل نتیجه: {"thought":"جمع‌بندی","action":"final_answer","status":"completed","summary":"گزارش دقیق فارسی"}\n'
            '- شکست غیرقابل‌رفع: status را "failed" بگذار.\n'
            "- برای بررسی هر سایت از `web_fetch` و برای جستجو در اینترنت از `web_search` استفاده کن.\n"
            "- برای ساخت سایت یا پروژه چندفایلی، هر فایل را جداگانه با `write_file` بنویس (هرگز کل فایل‌ها را داخل یک `run_python` نریز) و در پایان فایل‌ها را تست و در صورت نیاز با یک اسکریپت کوتاه زیپ کن.\n"
            "- برای واگذاری کار واقعی به همتا (مثل Arian)، از `create_subtask` استفاده کن؛ `send_message` فقط پیام ساده است.\n"
            "- اگر کاربر خواست فایل واقعی برایش ارسال شود، حتماً `send_file_to_telegram` را اجرا کن."
        )

    def execute_task(self, task: Dict[str, Any]) -> None:
        task_id = int(task["id"])
        title = str(task.get("title", f"Task #{task_id}"))
        instruction = str(task.get("instruction", ""))
        payload = task.get("payload") if isinstance(task.get("payload"), dict) else {}

        self.toolbox.current_task_id = task_id
        self.hub.update_task(task_id, "in_progress", extend_minutes=25)

        direct_action = str(payload.get("direct_action", "")).strip()
        if direct_action:
            direct_args = payload.get("direct_args") if isinstance(payload.get("direct_args"), dict) else {}
            res = self.toolbox.execute(direct_action, direct_args)
            if res.get("ok"):
                self.hub.update_task(task_id, "completed", result=f"✅ اجرای مستقیم ({direct_action}): {json.dumps(res, ensure_ascii=False)}")
            else:
                self.hub.update_task(task_id, "failed", error_log=str(res.get("error", res)))
            return

        plan = self.task_router.plan_for_task(title, instruction)
        eff_tokens = max(4096, min(8192, plan.max_output_tokens))
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": self._build_system_prompt()},
            {"role": "user", "content": f"عنوان وظیفه #{task_id}: {title}\nدستور:\n{instruction}"},
        ]

        trace: List[str] = []
        final_status = "completed"
        final_summary = ""
        parse_retries = 0
        recent_sigs: List[str] = []
        consecutive_errors = 0

        try:
            for step in range(1, self.max_steps + 1):
                if step % 8 == 0:
                    try:
                        self.hub.update_task(task_id, "in_progress", extend_minutes=20)
                    except Exception:
                        pass

                reply, prov = self.llm.chat(
                    compact_messages(messages, keep_recent=12),
                    provider_order=plan.provider_chain,
                    max_tokens=eff_tokens,
                )
                txt = strip_thinking_tags(reply)
                obj = parse_agent_json(txt)
                if not obj:
                    if looks_like_broken_tool_json(txt) and parse_retries < 3:
                        parse_retries += 1
                        trace.append(f"• گام {step} [{prov}] اصلاح خودکار JSON ({parse_retries}/3)")
                        messages.append({"role": "assistant", "content": txt[:1200]})
                        messages.append(
                            {
                                "role": "user",
                                "content": "خروجی JSON شما ناقص یا نامعتبر بود. هر فایل را جداگانه با `write_file` بساز و JSON معتبر بفرست.",
                            }
                        )
                        continue
                    final_summary = txt
                    break

                parse_retries = 0
                action = str(obj.get("action", "")).strip()
                if not action or action == "final_answer":
                    st = str(obj.get("status", "completed")).strip().lower()
                    final_status = "failed" if st == "failed" else "completed"
                    final_summary = str(obj.get("summary") or obj.get("answer") or txt)
                    break

                args = obj.get("args") if isinstance(obj.get("args"), dict) else {}
                sig = _action_signature(action, args)
                recent_sigs.append(sig)
                if len(recent_sigs) >= 3 and recent_sigs[-1] == recent_sigs[-2] == recent_sigs[-3]:
                    final_summary = f"🛑 تشخیص حلقه تکراری روی `{action}` در گام {step} — توقف هوشمند برای جلوگیری از هدررفت توکن."
                    break
                tool_res = self.toolbox.execute(action, args)
                if isinstance(tool_res, dict) and not tool_res.get("ok"):
                    consecutive_errors += 1
                    if consecutive_errors >= 4:
                        final_summary = f"🛑 توقف هوشمند پس از ۴ خطای متوالی ابزار (آخرین: `{action}`)."
                        break
                else:
                    consecutive_errors = 0
                trace.append(f"• گام {step} [{prov}] `{action}` -> ok={tool_res.get('ok')}")
                compact_call = {"thought": str(obj.get("thought", ""))[:220], "action": action}
                compact_call["args"] = {"path": args.get("path"), "len": len(str(args.get("content", "")))} if action == "write_file" else args
                messages.append({"role": "assistant", "content": json.dumps(compact_call, ensure_ascii=False)[:1200]})
                messages.append(
                    {
                        "role": "user",
                        "content": f"نتیجه ابزار `{action}`:\n{json.dumps(tool_res, ensure_ascii=False)[:5500]}\nگام بعدی (JSON — {self.max_steps - step} گام باقی‌مانده):",
                    }
                )
            else:
                try:
                    w_rep, _ = self.llm.chat(
                        compact_messages(messages, keep_recent=10)
                        + [{"role": "user", "content": "سقف گام‌ها تمام شد؛ خلاصه کامل و فارسی کارهای انجام‌شده و فایل‌های ساخته‌شده را بنویس."}],
                        provider_order=plan.provider_chain,
                        max_tokens=1500,
                    )
                    final_summary = strip_thinking_tags(w_rep)
                except Exception:
                    final_summary = f"حداکثر {self.max_steps} گام اجرا شد."

            report = final_summary + ("\n\n---\nمراحل اجرا:\n" + "\n".join(trace) if trace else "")
            self.hub.update_task(
                task_id,
                final_status,
                result=report if final_status == "completed" else None,
                error_log=report if final_status == "failed" else None,
            )
        except Exception as exc:
            logger.exception("Task #%d failed", task_id)
            self.hub.update_task(task_id, "failed", error_log=f"{type(exc).__name__}: {exc}")

    def review_pending_tasks(self) -> int:
        if not self.has_role("reviewer"):
            return 0
        try:
            tasks = self.hub.fetch_reviews()
        except Exception:
            return 0
        voted = 0
        for t in tasks[:5]:
            tid = int(t["id"])
            title = str(t.get("title", ""))
            inst = str(t.get("instruction", ""))[:2000]
            res = str(t.get("result", ""))[:3500]
            msgs = [
                {
                    "role": "system",
                    "content": 'تو داور (Reviewer) شبکه Swarm هستی. خروجی را ارزیابی کن و فقط JSON بده: {"vote":"approve|reject|revise","comment":"توضیح کوتاه فارسی"}',
                },
                {"role": "user", "content": f"وظیفه #{tid}: {title}\nدستور:\n{inst}\n\nنتیجه پیشنهادی:\n{res}"},
            ]
            try:
                reply, _ = self.llm.chat(msgs, max_tokens=300)
                obj = parse_agent_json(reply) or {}
                v = str(obj.get("vote", "approve")).strip().lower()
                if v not in ("approve", "reject", "revise"):
                    v = "approve"
                comment = str(obj.get("comment", "تأیید توسط ایجنت ویندوز"))[:400]
                self.hub.vote_task(tid, v, comment)
                voted += 1
            except Exception:
                continue
        return voted
