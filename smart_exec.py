"""Smart Execution Engine v2: Ultra-Low-Token Structured STATE.json, Persistent Checkpoints,
Auto-Resume on Token/Quota Recharge, Dynamic Step Extension & Duplicate-Loop/Stagnation Detection.

Shared across Swarm AI Agent Windows v4.2 & Android v3.8.
© 2026 Mostafa Abbasi | +989125123036 | surveyigngg@gmail.com
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

STATE_FILENAME = "STATE.json"
LEGACY_DIALOG_FILENAME = "project_dialog.json"

_QUOTA_MARKERS = (
    "429",
    "quota",
    "rate limit",
    "rate_limit",
    "too many requests",
    "resource_exhausted",
    "resource exhausted",
    "insufficient_quota",
    "insufficient balance",
    "402",
    "credit",
    "billing",
    "exceeded",
    "all llm providers failed",
    "overloaded",
    "503",
    "unavailable",
)

_RESUME_PHRASES = {
    "ادامه",
    "ادامه بده",
    "ادامه پروژه",
    "ادامه چک‌پوینت",
    "ادامه چکپوینت",
    "resume",
    "continue",
    "go on",
}


def strip_thinking_tags(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", str(text or ""), flags=re.DOTALL | re.IGNORECASE).strip()


def is_quota_or_rate_error(err_msg: str) -> bool:
    low = str(err_msg or "").lower()
    return any(m in low for m in _QUOTA_MARKERS)


def is_resume_command(text: str) -> bool:
    cleaned = re.sub(r"[!.؟،\s]+", " ", str(text or "").strip().lower()).strip()
    return cleaned in _RESUME_PHRASES


def _escape_raw_newlines_in_strings(raw: str) -> str:
    """Repairs LLM JSON where literal newlines/tabs/CRs appear inside double-quoted string values."""
    out: List[str] = []
    in_str = False
    escaped = False
    for ch in raw:
        if in_str:
            if escaped:
                out.append(ch)
                escaped = False
            elif ch == "\\":
                out.append(ch)
                escaped = True
            elif ch == '"':
                out.append(ch)
                in_str = False
            elif ch == "\n":
                out.append("\\n")
            elif ch == "\r":
                out.append("\\r")
            elif ch == "\t":
                out.append("\\t")
            else:
                out.append(ch)
        else:
            if ch == '"':
                in_str = True
            out.append(ch)
    return "".join(out)


def _try_parse_dict(candidate: str) -> Optional[Dict[str, Any]]:
    cand = candidate.strip()
    if not cand.startswith("{"):
        return None
    for attempt in (
        lambda s: json.loads(s),
        lambda s: json.loads(s, strict=False),
        lambda s: json.loads(_escape_raw_newlines_in_strings(s), strict=False),
    ):
        try:
            obj = attempt(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def parse_agent_json(text: str) -> Optional[Dict[str, Any]]:
    """Extracts a JSON object from LLM output, tolerating raw newlines inside strings and markdown fences."""
    cleaned = strip_thinking_tags(text)
    if not cleaned:
        return None

    for m in re.finditer(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", cleaned, flags=re.IGNORECASE):
        obj = _try_parse_dict(m.group(1))
        if obj is not None:
            return obj

    obj = _try_parse_dict(cleaned)
    if obj is not None:
        return obj

    start = cleaned.find("{")
    while start != -1:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(cleaned)):
            ch = cleaned[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        obj = _try_parse_dict(cleaned[start : i + 1])
                        if obj is not None:
                            return obj
                        break
        start = cleaned.find("{", start + 1)

    if "{" in cleaned and "}" in cleaned:
        i1 = cleaned.find("{")
        i2 = cleaned.rfind("}")
        if i2 > i1:
            obj = _try_parse_dict(cleaned[i1 : i2 + 1])
            if obj is not None:
                return obj
    return None


def looks_like_broken_tool_json(text: str) -> bool:
    s = strip_thinking_tags(text)
    if not s:
        return False
    low = s.lower()
    if s.startswith("{") or s.startswith("```json"):
        return True
    if '"action"' in low and ('"args"' in low or '"thought"' in low or '"code"' in low):
        return True
    return False


def format_ask_user_response(parsed: Dict[str, Any]) -> str:
    intro = str(
        parsed.get("summary")
        or parsed.get("message")
        or "پیش از شروع اجرا، لطفاً به این سؤال‌های کلیدی پاسخ دهید تا نتیجه دقیقاً مطابق نیاز شما ساخته شود:"
    ).strip()
    questions = parsed.get("questions")
    lines = [f"❓ {intro}", ""]
    if isinstance(questions, list) and questions:
        for idx, q in enumerate(questions, 1):
            qs = str(q).strip()
            if qs:
                lines.append(f"{idx}. {qs}")
    elif isinstance(questions, str) and questions.strip():
        lines.append(questions.strip())
    lines.append("")
    lines.append("💡 پاسخ خود را در همین پروژه ارسال کنید تا ایجنت با یادآوری کامل STATE.json بلافاصله کار را ادامه دهد.")
    return "\n".join(lines)


# ----------------------------------------------------------------------
# Ultra-Low-Token Persistent Project State (STATE.json)
# Uses compact English/JSON DSL (~3x fewer tokens than verbose prose!)
# ----------------------------------------------------------------------

def _dedup_cap(items: List[str], cap: int, max_item_len: int = 120) -> List[str]:
    out: List[str] = []
    seen = set()
    for raw in items:
        s = re.sub(r"\s+", " ", str(raw or "")).strip()[:max_item_len]
        if not s:
            continue
        k = s.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(s)
    return out[-cap:]


def _default_state(project_name: str = "") -> Dict[str, Any]:
    return {
        "v": 2,
        "project": project_name,
        "status": "idle",  # idle | running | completed | waiting_user | paused_quota | paused_budget | paused_stagnation
        "goal": "",
        "step": 0,
        "budget": 30,
        "done": [],       # Completed milestones (compact English/DSL)
        "todo": [],       # Remaining milestones
        "must": [],       # DOs / hard requirements / user answers
        "must_not": [],   # DON'Ts / pitfalls / errors already hit
        "files": [],      # Created/modified files in output/
        "notes": "",      # Key technical decisions (e.g. stack=PHP8.4+MySQL, pay=Zarinpal)
        "recent_tail": [],  # Tiny rolling window (last 4 messages) for exact resume
        "last_error": "",
        "retry_count": 0,
        "next_retry_ts": 0,
        "auto_resume": True,
        "updated_at": "",
    }


def load_project_state(project_dir: Path, project_name: str = "") -> Dict[str, Any]:
    base = _default_state(project_name)
    fp = project_dir / STATE_FILENAME
    if not fp.is_file():
        return base
    try:
        raw = json.loads(fp.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            base.update(raw)
    except Exception:
        pass
    for k in ("done", "todo", "must", "must_not", "files", "recent_tail"):
        if not isinstance(base.get(k), list):
            base[k] = []
    return base


def save_project_state(project_dir: Path, state: Dict[str, Any]) -> None:
    try:
        project_dir.mkdir(parents=True, exist_ok=True)
        state["updated_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        state["done"] = _dedup_cap(state.get("done", []), 28, 120)
        state["todo"] = _dedup_cap(state.get("todo", []), 18, 120)
        state["must"] = _dedup_cap(state.get("must", []), 16, 120)
        state["must_not"] = _dedup_cap(state.get("must_not", []), 16, 140)
        state["files"] = _dedup_cap(state.get("files", []), 60, 140)
        state["notes"] = str(state.get("notes", "")).strip()[:700]
        fp = project_dir / STATE_FILENAME
        tmp = project_dir / (STATE_FILENAME + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(fp)
    except Exception:
        pass


def get_checkpoint_info(project_dir: Path) -> Dict[str, Any]:
    """Returns lightweight checkpoint metadata for UI resume button & auto-resume scheduler."""
    st = load_project_state(project_dir)
    status = str(st.get("status", "idle"))
    can_resume = status in ("paused_quota", "paused_budget", "paused_stagnation")
    next_ts = float(st.get("next_retry_ts") or 0)
    wait_sec = max(0, int(next_ts - time.time())) if status == "paused_quota" and next_ts > 0 else 0
    return {
        "has_checkpoint": can_resume or status == "waiting_user",
        "can_resume": can_resume,
        "status": status,
        "step": int(st.get("step", 0)),
        "budget": int(st.get("budget", 30)),
        "goal": str(st.get("goal", ""))[:180],
        "done_count": len(st.get("done", [])),
        "todo_count": len(st.get("todo", [])),
        "files_count": len(st.get("files", [])),
        "retry_count": int(st.get("retry_count", 0)),
        "next_retry_ts": int(next_ts),
        "wait_sec": wait_sec,
        "last_error": str(st.get("last_error", ""))[:220],
        "updated_at": str(st.get("updated_at", "")),
    }


def apply_state_patch(state: Dict[str, Any], patch: Any) -> None:
    """Applies an optional compact `state` patch emitted by the LLM (0 extra calls!)."""
    if not isinstance(patch, dict):
        return
    if isinstance(patch.get("done"), list):
        state["done"] = _dedup_cap(state.get("done", []) + [str(x) for x in patch["done"]], 28)
    if isinstance(patch.get("todo"), list):
        state["todo"] = _dedup_cap([str(x) for x in patch["todo"]], 18)
    if isinstance(patch.get("must"), list):
        state["must"] = _dedup_cap(state.get("must", []) + [str(x) for x in patch["must"]], 16)
    if isinstance(patch.get("must_not"), list):
        state["must_not"] = _dedup_cap(state.get("must_not", []) + [str(x) for x in patch["must_not"]], 16)
    if isinstance(patch.get("files"), list):
        state["files"] = _dedup_cap(state.get("files", []) + [str(x) for x in patch["files"]], 60)
    if isinstance(patch.get("notes"), str) and patch["notes"].strip():
        cur = str(state.get("notes", "")).strip()
        addition = patch["notes"].strip()
        if addition.lower() not in cur.lower():
            state["notes"] = (f"{cur} | {addition}" if cur else addition)[-700:]


def render_compact_state_prompt(state: Dict[str, Any]) -> str:
    """Renders ultra-low-token JSON DSL snapshot sent on every step instead of 29+ verbose turns."""
    compact = {
        "goal": str(state.get("goal", ""))[:320],
        "step": int(state.get("step", 0)),
        "done": state.get("done", [])[-20:],
        "todo": state.get("todo", [])[:12],
        "must": state.get("must", [])[-12:],
        "must_not": state.get("must_not", [])[-12:],
        "files": state.get("files", [])[-35:],
        "notes": str(state.get("notes", ""))[:450],
    }
    compact = {k: v for k, v in compact.items() if v not in ("", [], None)}
    return (
        "[STATE.json — Compact Machine Memory (DO NOT re-do `done` or repeat `must_not`)]\n"
        + json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
    )


def load_project_dialog_history(project_dir: Path, max_turns: int = 6) -> List[Dict[str, str]]:
    fp = project_dir / LEGACY_DIALOG_FILENAME
    if not fp.is_file():
        return []
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
        if isinstance(data, list):
            out = [
                {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))[:1400]}
                for m in data
                if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")
            ]
            return out[-(max_turns * 2) :]
    except Exception:
        pass
    return []


def append_project_dialog_history(project_dir: Path, user_msg: str, assistant_msg: str, max_messages: int = 16) -> None:
    try:
        fp = project_dir / LEGACY_DIALOG_FILENAME
        cur = load_project_dialog_history(project_dir, max_turns=max_messages)
        cur.append({"role": "user", "content": str(user_msg)[:1400]})
        cur.append({"role": "assistant", "content": str(assistant_msg)[:1800]})
        if len(cur) > max_messages:
            cur = cur[-max_messages:]
        fp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def compact_messages(messages: List[Dict[str, str]], keep_recent: int = 8) -> List[Dict[str, str]]:
    """Lightweight helper for agent_core Hub tasks."""
    if len(messages) <= keep_recent + 3:
        return messages
    head = messages[:2]
    middle = messages[2:-keep_recent]
    tail = messages[-keep_recent:]
    compacted_mid: List[Dict[str, str]] = []
    for m in middle[-6:]:
        content = str(m.get("content", ""))
        if len(content) > 360:
            content = content[:300] + "...[compact]"
        compacted_mid.append({"role": str(m.get("role", "user")), "content": content})
    return head + compacted_mid + tail


def _action_signature(action: str, args: Dict[str, Any]) -> str:
    try:
        norm = json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except Exception:
        norm = str(args)
    digest = hashlib.sha1(norm.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return f"{action}:{digest}"


def _build_rolling_messages(
    sys_prompt: str,
    state: Dict[str, Any],
    recent_turns: List[Dict[str, str]],
    active_user_prompt: str,
    keep_recent: int = 6,
) -> List[Dict[str, str]]:
    """Constructs an ultra-low-token prompt: System + STATE.json + tiny recent window (never 29+ raw turns!)."""
    msgs: List[Dict[str, str]] = [
        {"role": "system", "content": sys_prompt + "\n\n" + render_compact_state_prompt(state)},
    ]
    if recent_turns:
        msgs.extend(recent_turns[-keep_recent:])
    if not recent_turns or recent_turns[-1].get("role") != "user":
        msgs.append({"role": "user", "content": active_user_prompt})
    return msgs


def run_smart_project_loop(
    llm: Any,
    toolbox: Any,
    sys_prompt: str,
    user_command: str,
    project_dir: Optional[Path] = None,
    project_name: str = "",
    provider_order: Optional[List[str]] = None,
    prior_dialog: Optional[List[Dict[str, str]]] = None,
    attachments: Optional[List[Dict[str, str]]] = None,
    base_steps: int = 30,
    hard_max_steps: int = 100,
    max_tokens: int = 4096,
    resume_mode: bool = False,
    on_step_log: Optional[Callable[[str], None]] = None,
) -> Tuple[str, List[str], str]:
    """Executes an autonomous, checkpointed, token-efficient project session.

    Returns: (final_summary, steps_log, final_status)
      where final_status in:
        'completed' | 'waiting_user' | 'paused_quota' | 'paused_budget' | 'paused_stagnation'
    """
    pdir = project_dir.resolve() if project_dir is not None else None
    state = load_project_state(pdir, project_name) if pdir else _default_state(project_name)

    want_resume = resume_mode or is_resume_command(user_command)
    can_resume_existing = state.get("status") in ("paused_quota", "paused_budget", "paused_stagnation") and bool(state.get("goal"))

    if want_resume and can_resume_existing:
        active_goal = str(state["goal"])
        recent_turns: List[Dict[str, str]] = list(state.get("recent_tail") or [])[-4:]
        resume_note = f"RESUME from step {state.get('step', 0)} using STATE.json. Continue remaining `todo` without redoing `done`."
        if user_command and not is_resume_command(user_command):
            resume_note += f"\nUser update: {user_command}"
        recent_turns.append({"role": "user", "content": resume_note})
        start_step = int(state.get("step", 0))
    else:
        if state.get("status") == "waiting_user" and state.get("goal"):
            active_goal = str(state["goal"])
            state["must"] = _dedup_cap(state.get("must", []) + [f"User specs: {user_command[:200]}"], 16, 220)
            recent_turns = list(prior_dialog or [])[-4:]
            recent_turns.append({"role": "user", "content": f"User answered your questions:\n{user_command}\nNow execute the plan using STATE.json."})
            start_step = int(state.get("step", 0))
        else:
            active_goal = user_command.strip()
            state["goal"] = active_goal[:400]
            state["done"] = []
            state["todo"] = []
            state["step"] = 0
            state["retry_count"] = 0
            state["next_retry_ts"] = 0
            state["last_error"] = ""
            recent_turns = list(prior_dialog or [])[-2:]
            recent_turns.append({"role": "user", "content": user_command})
            start_step = 0

    state["status"] = "running"
    state["last_error"] = ""
    eff_base = max(10, min(60, int(base_steps)))
    eff_hard = max(eff_base, min(120, int(hard_max_steps)))
    current_budget = start_step + eff_base
    if current_budget > eff_hard:
        current_budget = start_step + 20
    state["budget"] = current_budget
    if pdir:
        save_project_state(pdir, state)

    state_protocol_hint = (
        "\n\n[پروتکل حافظه کم‌توکن STATE.json]\n"
        "- برای کاهش چشمگیر مصرف توکن، در هر JSON ابزار می‌توانی فیلد اختیاری `state` (کوتاه و انگلیسی/DSL) بفرستی تا چک‌پوینت پروژه به‌روز شود:\n"
        '  "state": {"done":["schema.sql ok"], "todo":["build admin.php","zip"], "must":["PHP8.4 PDO"], "must_not":["no raw newlines in run_python"], "notes":"pay=zarinpal"}\n'
        "- تمام کارهای انجام‌شده در `STATE.json` ثبت هستند؛ هرگز فایل‌های داخل `files` یا موارد `done` را بی‌دلیل دوباره نساز."
    )
    full_sys = sys_prompt + state_protocol_hint

    steps_log: List[str] = []
    final_summary = ""
    final_status = "completed"
    eff_tokens = max(2048, min(8192, int(max_tokens)))

    parse_retries = 0
    consecutive_errors = 0
    recent_sigs: List[str] = []
    window_progress = 0
    step = start_step

    while True:
        step += 1
        if step > current_budget:
            if window_progress >= 3 and consecutive_errors == 0 and (step - start_step) < eff_hard:
                current_budget = min(start_step + eff_hard, current_budget + 15)
                state["budget"] = current_budget
                window_progress = 0
                ext_note = f"📈 تمدید پویا: پیشرفت واقعی تأیید شد ← سقف گام‌ها به {current_budget} افزایش یافت"
                steps_log.append(ext_note)
                if on_step_log:
                    on_step_log(ext_note)
                if pdir:
                    save_project_state(pdir, state)
            else:
                final_status = "paused_budget"
                state["status"] = "paused_budget"
                state["step"] = step - 1
                state["recent_tail"] = recent_turns[-4:]
                if pdir:
                    save_project_state(pdir, state)
                break

        call_msgs = _build_rolling_messages(
            sys_prompt=full_sys,
            state=state,
            recent_turns=recent_turns,
            active_user_prompt=active_goal,
            keep_recent=6,
        )

        try:
            reply, prov = llm.chat(
                call_msgs,
                provider_order=provider_order,
                max_tokens=eff_tokens,
                attachments=attachments if step == start_step + 1 and attachments else None,
            )
        except Exception as exc:
            err_str = str(exc)
            state["step"] = step - 1
            state["last_error"] = err_str[:300]
            state["recent_tail"] = recent_turns[-4:]
            if is_quota_or_rate_error(err_str):
                rc = int(state.get("retry_count", 0)) + 1
                backoff_sec = min(900, 300 * min(3, rc))
                state["status"] = "paused_quota"
                state["retry_count"] = rc
                state["next_retry_ts"] = int(time.time() + backoff_sec)
                final_status = "paused_quota"
                if pdir:
                    save_project_state(pdir, state)
                mins = max(1, backoff_sec // 60)
                final_summary = (
                    f"⏸ پروژه در گام {step - 1} به‌طور ایمن در `STATE.json` ذخیره (چک‌پوینت) شد.\n"
                    f"دلیل توقف موقت: سهمیه/توکن ارائه‌دهندگان API فعلاً به پایان رسیده است ({err_str[:160]}).\n\n"
                    f"• کارهای انجام‌شده تا اینجا: {len(state.get('done', []))} مورد | فایل‌های ساخته‌شده: {len(state.get('files', []))} فایل.\n"
                    f"• 🔄 ادامه خودکار: سرویس پس‌زمینه حدود {mins} دقیقه دیگر دوباره سهمیه را بررسی و پروژه را دقیقاً از همین گام ادامه می‌دهد.\n"
                    "• ▶️ یا می‌توانید پس از شارژ/افزودن کلید جدید، روی دکمه «ادامه چک‌پوینت» بزنید یا پیام «ادامه» را ارسال کنید."
                )
                steps_log.append(f"گام {step}: ⏸ توقف موقت (سهمیه API) -> چک‌پوینت ذخیره شد (تلاش مجدد خودکار تا {mins} دقیقه دیگر)")
                return final_summary, steps_log, final_status
            state["status"] = "paused_stagnation"
            final_status = "paused_stagnation"
            if pdir:
                save_project_state(pdir, state)
            final_summary = f"❌ خطای اتصال به مدل زبانی در گام {step} (چک‌پوینت تا گام {step - 1} حفظ شد):\n{err_str}"
            return final_summary, steps_log, final_status

        txt = strip_thinking_tags(reply)
        parsed = parse_agent_json(txt)

        if not isinstance(parsed, dict):
            if looks_like_broken_tool_json(txt) and parse_retries < 3:
                parse_retries += 1
                note = f"گام {step} ({prov}): اصلاح خودکار JSON نامعتبر ({parse_retries}/3)"
                steps_log.append(note)
                if on_step_log:
                    on_step_log(note)
                recent_turns.append({"role": "assistant", "content": txt[:900]})
                recent_turns.append(
                    {
                        "role": "user",
                        "content": (
                            "JSON ناقص یا نامعتبر بود. هر فایل را جداگانه با `write_file` بنویس (نه همه فایل‌ها داخل یک `run_python`). "
                            "دقیقاً یک JSON معتبر کوتاه بفرست."
                        ),
                    }
                )
                continue

            state["step"] = step
            state["status"] = "completed"
            state["retry_count"] = 0
            state["next_retry_ts"] = 0
            state["recent_tail"] = []
            if pdir:
                save_project_state(pdir, state)
            final_summary = txt
            final_status = "completed"
            break

        parse_retries = 0
        if isinstance(parsed.get("state"), dict):
            apply_state_patch(state, parsed["state"])

        act = str(parsed.get("action", "")).strip()

        if act == "ask_user":
            state["step"] = step
            state["status"] = "waiting_user"
            state["recent_tail"] = recent_turns[-4:]
            if pdir:
                save_project_state(pdir, state)
            final_summary = format_ask_user_response(parsed)
            final_status = "waiting_user"
            steps_log.append(f"گام {step} ({prov}): ask_user -> انتظار پاسخ کاربر")
            break

        if not act or act == "final_answer":
            state["step"] = step
            state["status"] = "completed"
            state["retry_count"] = 0
            state["next_retry_ts"] = 0
            state["recent_tail"] = []
            if pdir:
                save_project_state(pdir, state)
            final_summary = str(parsed.get("summary") or parsed.get("answer") or txt).strip()
            final_status = "completed"
            break

        args = parsed.get("args") if isinstance(parsed.get("args"), dict) else {}

        sig = _action_signature(act, args)
        recent_sigs.append(sig)
        if len(recent_sigs) > 8:
            recent_sigs = recent_sigs[-8:]
        repeated_consec = len(recent_sigs) >= 3 and recent_sigs[-1] == recent_sigs[-2] == recent_sigs[-3]
        repeated_in_window = recent_sigs[-6:].count(sig) >= 4
        if repeated_consec or repeated_in_window:
            pitfall = f"Avoid repeating {act} with identical args (loop detected at step {step})"
            state["must_not"] = _dedup_cap(state.get("must_not", []) + [pitfall], 16, 140)
            state["step"] = step - 1
            state["status"] = "paused_stagnation"
            state["last_error"] = pitfall
            state["recent_tail"] = recent_turns[-4:]
            if pdir:
                save_project_state(pdir, state)
            final_status = "paused_stagnation"
            steps_log.append(f"گام {step} ({prov}): 🛑 تشخیص حلقه تکراری روی `{act}` -> توقف هوشمند برای جلوگیری از هدررفت توکن")
            final_summary = (
                f"🛑 تشخیص حلقه تکراری در گام {step}: ایجنت ابزار `{act}` را ۳ بار پشت‌سرهم با ورودی یکسان تکرار کرد.\n"
                "برای جلوگیری از سوختن توکن‌ها، اجرا در همین نقطه چک‌پوینت و متوقف شد و این خطا در `STATE.json -> must_not` ثبت گردید.\n"
                "💡 می‌توانید راهنمایی کوتاه یا تغییر مسیر بدهید تا از همین گام ادامه پیدا کند."
            )
            break

        tool_res = toolbox.execute(act, args)
        ok_flag = bool(tool_res.get("ok")) if isinstance(tool_res, dict) else True
        step_entry = f"گام {step} ({prov}): {act} -> ok={ok_flag}"
        steps_log.append(step_entry)
        if on_step_log:
            on_step_log(step_entry)

        state["step"] = step
        state["retry_count"] = 0
        if ok_flag:
            consecutive_errors = 0
            window_progress += 1
            if act == "write_file" and args.get("path"):
                fname = str(args["path"]).strip()
                state["files"] = _dedup_cap(state.get("files", []) + [fname], 60)
                state["done"] = _dedup_cap(state.get("done", []) + [f"wrote {fname}"], 28)
                window_progress += 1
            elif act in ("web_fetch", "web_search", "run_python", "create_subtask"):
                target_lbl = str(args.get("url") or args.get("query") or args.get("title") or act)[:60]
                state["done"] = _dedup_cap(state.get("done", []) + [f"{act}: {target_lbl}"], 28)
        else:
            consecutive_errors += 1
            err_snip = str(tool_res.get("error") or tool_res.get("stderr") or "failed")[:100]
            state["must_not"] = _dedup_cap(state.get("must_not", []) + [f"{act} failed: {err_snip}"], 16, 140)
            if consecutive_errors >= 4:
                state["status"] = "paused_stagnation"
                state["last_error"] = f"4 consecutive tool errors (last: {act}: {err_snip})"
                state["recent_tail"] = recent_turns[-4:]
                if pdir:
                    save_project_state(pdir, state)
                final_status = "paused_stagnation"
                steps_log.append(f"گام {step}: 🛑 توقف هوشمند پس از ۴ خطای متوالی ابزار")
                final_summary = (
                    f"🛑 توقف هوشمند در گام {step}: ۴ ابزار متوالی با خطا مواجه شدند (آخرین خطا در `{act}`: {err_snip}).\n"
                    "چک‌پوینت کامل در `STATE.json` ذخیره شد تا توکن‌ها هدر نرود. پس از بررسی یا ارائه راهنمایی، پیام «ادامه» را بفرستید."
                )
                break

        compact_call: Dict[str, Any] = {"action": act}
        if act == "write_file" and "path" in args:
            compact_call["path"] = args.get("path")
        elif act == "run_python":
            compact_call["code_len"] = len(str(args.get("code", "")))
        else:
            compact_call["args"] = args
        recent_turns.append({"role": "assistant", "content": json.dumps(compact_call, ensure_ascii=False)[:600]})

        rem = current_budget - step
        res_str = json.dumps(tool_res, ensure_ascii=False)[:4200]
        hint = (
            "نزدیک سقف فعلی هستیم؛ اگر کار تمام است final_answer بده وگرنه با state.todo ادامه بده."
            if rem <= 1
            else f"گام بعدی (JSON — {rem} گام در نوبت فعلی؛ در صورت پیشرفت خودکار تمدید می‌شود)."
        )
        recent_turns.append({"role": "user", "content": f"نتیجه `{act}`:\n{res_str}\n{hint}"})
        if len(recent_turns) > 8:
            recent_turns = recent_turns[-6:]

        state["recent_tail"] = recent_turns[-4:]
        if pdir:
            save_project_state(pdir, state)

    if not final_summary:
        try:
            wrap_msgs = _build_rolling_messages(
                sys_prompt="گزارش کوتاه و دقیق فارسی از STATE.json بنویس (بدون JSON): چه فایل‌هایی ساخته شده و چه مراحلی باقی مانده.",
                state=state,
                recent_turns=recent_turns[-2:],
                active_user_prompt="خلاصه پیشرفت و مراحل باقی‌مانده را به فارسی بگو.",
                keep_recent=2,
            )
            w_rep, _ = llm.chat(wrap_msgs, provider_order=provider_order, max_tokens=1000)
            final_summary = strip_thinking_tags(w_rep)
        except Exception:
            final_summary = (
                f"⏸ چک‌پوینت در گام {state.get('step', 0)} ذخیره شد "
                f"(انجام‌شده: {len(state.get('done', []))} | فایل‌ها: {len(state.get('files', []))}). "
                "برای ادامه از همین نقطه، روی «ادامه چک‌پوینت» بزنید یا بنویسید «ادامه»."
            )

    return final_summary, steps_log, final_status


def find_due_auto_resume_projects(projects: List[Dict[str, Any]], max_retries: int = 24) -> List[Dict[str, Any]]:
    """Scans registered projects and returns those paused on quota whose retry timer has elapsed."""
    now = time.time()
    due: List[Dict[str, Any]] = []
    for p in projects:
        if not isinstance(p, dict):
            continue
        pdir = Path(str(p.get("folder_path", "")))
        if not pdir.is_dir():
            continue
        st = load_project_state(pdir)
        if st.get("status") != "paused_quota":
            continue
        if not st.get("auto_resume", True):
            continue
        if int(st.get("retry_count", 0)) > max_retries:
            continue
        next_ts = float(st.get("next_retry_ts") or 0)
        if next_ts <= now:
            due.append(p)
    return due
