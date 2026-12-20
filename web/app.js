(() => {
    const $ = (s) => document.querySelector(s);
    const $$ = (s) => Array.from(document.querySelectorAll(s));
    const urlTok = new URLSearchParams(location.search).get("token") || "";

    const PRESETS = {
        gemini: ["gemini-3.5-flash-lite", ""],
        openai: ["gpt-4o-mini", "https://api.openai.com/v1"],
        anthropic: ["claude-3-5-haiku-latest", "https://api.anthropic.com/v1"],
        openrouter: ["google/gemini-2.0-flash-001", "https://openrouter.ai/api/v1"],
        deepseek: ["deepseek-chat", "https://api.deepseek.com/v1"],
        groq: ["llama-3.3-70b-versatile", "https://api.groq.com/openai/v1"],
        mistral: ["mistral-small-latest", "https://api.mistral.ai/v1"],
        xai: ["grok-2-latest", "https://api.x.ai/v1"],
        ollama: ["qwen2.5:7b", "http://127.0.0.1:11434/v1"],
        jan: ["Qwen3_8-2B-Q4_K_M", "http://127.0.0.1:1337/v1"],
        custom: ["model-name", "https://api.example.com/v1"],
    };

    const st = {
        activeTab: "projects",
        activeProjectId: "",
        projects: [],
        projAtts: [],
        chatAtts: [],
        modalProjectId: "",
        audioPlayer: null,
        micRecording: false,
        dictating: false,
        speechRec: null,
        speechText: "",
    };

    function toast(msg) {
        const t = $("#toast");
        t.textContent = msg;
        t.classList.remove("hidden");
        clearTimeout(toast._t);
        toast._t = setTimeout(() => t.classList.add("hidden"), 3500);
    }

    function esc(s) {
        return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }

    function applyTheme(th) {
        document.documentElement.setAttribute("data-theme", th);
        localStorage.setItem("win_swarm_theme", th);
    }
    applyTheme(localStorage.getItem("win_swarm_theme") || "dark");
    const toggleTheme = () => applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark");

    async function api(path, opts = {}) {
        const method = opts.method || "GET";
        const headers = { "X-Local-Token": urlTok };
        if (method === "POST") headers["Content-Type"] = "application/json";
        const qp = opts.params ? "?" + new URLSearchParams(opts.params).toString() : "";
        const resp = await fetch(`/api/${path}${qp}`, {
            method,
            headers,
            body: method === "POST" ? JSON.stringify(opts.body || {}) : undefined,
        });
        const data = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
        if (!resp.ok || !data.ok) throw new Error(data.error || `HTTP ${resp.status}`);
        return data;
    }

    function stopAudio() {
        try { if (st.audioPlayer) { st.audioPlayer.pause(); st.audioPlayer = null; } } catch (_) {}
        try { if (window.speechSynthesis) window.speechSynthesis.cancel(); } catch (_) {}
    }

    function cleanSpeech(raw) {
        return String(raw || "").replace(/https?:\/\/\S+/g, " ").replace(/```[\s\S]*?```/g, " ").replace(/[*_`#~>\[\]|]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 650);
    }

    function splitChunks(txt, maxLen = 150) {
        const out = [];
        let rem = txt;
        while (rem.length > maxLen) {
            let cut = Math.max(rem.lastIndexOf(".", maxLen), rem.lastIndexOf("؟", maxLen), rem.lastIndexOf("،", maxLen), rem.lastIndexOf(" ", maxLen));
            if (cut < 35) cut = maxLen;
            out.push(rem.slice(0, cut).trim());
            rem = rem.slice(cut).trim();
        }
        if (rem) out.push(rem);
        return out;
    }

    function speakPersian(raw, onDone = null) {
        const txt = cleanSpeech(raw);
        if (!txt) { if (onDone) onDone(); return; }
        stopAudio();
        const chunks = splitChunks(txt, 150);
        const lang = /[\u0600-\u06FF]/.test(txt) ? "fa" : "en";
        $("#voice-status").textContent = "🔊 در حال پخش پاسخ صوتی فارسی...";
        let idx = 0;
        const next = () => {
            if (idx >= chunks.length) {
                $("#voice-status").textContent = "آماده گفتگو";
                if (onDone) onDone();
                return;
            }
            const u = `/api/tts?token=${encodeURIComponent(urlTok)}&lang=${lang}&q=${encodeURIComponent(chunks[idx++])}`;
            const a = new Audio(u);
            st.audioPlayer = a;
            a.onended = next;
            a.onerror = () => {
                $("#voice-status").textContent = "⚠️ صدای آنلاین دریافت نشد (اینترنت/VPN را بررسی کنید).";
                if (onDone) onDone();
            };
            a.play().catch(() => { $("#voice-status").textContent = "🔊 برای پخش صدا روی پیام پاسخ کلیک کنید."; });
        };
        next();
    }

    const TITLES = {
        projects: "📁 پروژه‌های ایزوله",
        chat: "🎙️ مکالمه زنده (متنی و صوتی)",
        status: "⚡ وضعیت سرویس، خودارتقایی و لاگ",
        settings: "⚙️ تنظیمات، مدل‌های زبانی و دسترسی‌های ویندوز",
    };

    function switchTab(tab) {
        st.activeTab = tab;
        $$(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
        $$(".tab").forEach((t) => t.classList.toggle("active", t.id === `tab-${tab}`));
        $("#top-title").textContent = TITLES[tab] || tab;
        refreshState();
        if (tab === "status") loadSkills();
    }

    async function refreshState() {
        try {
            const data = await api("state");
            const s = data.summary || {};
            const svc = data.service || {};
            const tel = data.telemetry || {};

            if (!s.setup_complete) {
                $("#view-onboarding").classList.remove("hidden");
                $("#view-main").classList.add("hidden");
                return;
            }
            $("#view-onboarding").classList.add("hidden");
            $("#view-main").classList.remove("hidden");

            st.projects = data.projects || [];
            st.activeProjectId = data.active_project_id || "";
            const ap = st.projects.find((p) => p.id === st.activeProjectId) || null;

            const svcLbl = svc.is_running ? `🟢 ${svc.status_text}` : `⚪ ${svc.status_text}`;
            $("#side-svc-pill").textContent = svcLbl;
            $("#side-admin-pill").textContent = s.is_admin ? "🛡️ دسترسی: مدیر سیستم (Admin)" : "👤 دسترسی: کاربر استاندارد";
            $("#top-sub").textContent = `پروژه فعال: ${ap ? ap.name : "عمومی"} | ${svcLbl}`;
            $("#chat-badge").textContent = `🎙️ مکالمه زنده • پروژه: ${ap ? ap.name : "عمومی"}`;

            const telParts = [];
            if (typeof tel.cpu_pct === "number") telParts.push(`CPU: ${tel.cpu_pct}%`);
            if (typeof tel.ram_pct === "number") telParts.push(`RAM: ${tel.ram_pct}%`);
            if (typeof tel.disk_free_gb === "number") telParts.push(`دیسک آزاد: ${tel.disk_free_gb}GB`);
            if (typeof tel.battery_pct === "number") telParts.push(`🔋 ${tel.battery_pct}%`);
            $("#top-telemetry").textContent = telParts.join(" | ");

            $("#st-badge").textContent = svcLbl;
            $("#st-skills-cnt").textContent = `مهارت‌ها: ${svc.skills_count || 0}`;
            $("#st-detail").textContent = `شناسه: ${s.agent_uid} | مسیر امن: ${s.runtime_dir} | آخرین تپش: ${svc.last_heartbeat_utc || "—"}`;
            $("#logs-box").textContent = data.logs || "Ready.";

            renderProjects(ap);
            renderSettings(s);
        } catch (err) {
            toast(err.message);
        }
    }

    function renderProjects(activeProj) {
        $("#proj-banner").textContent = activeProj
            ? `🟢 پروژه فعال: ${activeProj.name} | مسیر: ${activeProj.folder_path} (📥 ${activeProj.input_count} | 📤 ${activeProj.output_count})`
            : "⚪ پروژه فعال: عمومی (بدون پروژه)";

        const ckBar = $("#proj-ckpt-bar");
        const ck = activeProj && activeProj.checkpoint ? activeProj.checkpoint : null;
        if (ck && ck.can_resume) {
            ckBar.classList.remove("hidden");
            const reasonMap = {
                paused_quota: "توقف موقت (سهمیه/توکن API)",
                paused_budget: "توقف در سقف گام نوبت",
                paused_stagnation: "توقف هوشمند (حلقه/خطای تکراری)",
            };
            const waitTxt = ck.wait_sec > 0 ? ` • ادامه خودکار تا ${Math.ceil(ck.wait_sec / 60)} دقیقه دیگر` : "";
            ckBar.innerHTML = `<span>⏸ <strong>${reasonMap[ck.status] || ck.status}</strong> — گام ${ck.step} (فایل‌ها: ${ck.files_count})${waitTxt}</span><div class="row"><button class="btn btn-amber btn-sm" id="btn-resume-ckpt">▶ ادامه از گام ${ck.step}</button><button class="btn-outline btn-sm" id="btn-view-state">STATE.json</button></div>`;
            $("#btn-resume-ckpt").onclick = () => window.__resumeProj(activeProj.id);
            $("#btn-view-state").onclick = () => window.__viewState(activeProj.id);
        } else {
            ckBar.classList.add("hidden");
        }

        const grid = $("#projects-grid");
        grid.innerHTML = st.projects.length ? st.projects.slice().reverse().map((p) => {
            const act = p.id === st.activeProjectId;
            return `<div class="card" style="${act ? "border-color:var(--primary);" : ""}">
                <div style="font-weight:700;font-size:14.5px;margin-bottom:4px;">${act ? "🟢" : "📁"} ${esc(p.name)}</div>
                <div class="muted" style="word-break:break-all;margin-bottom:8px;">${esc(p.folder_path)}<br>ورودی (input): ${p.input_count} | خروجی (output): ${p.output_count}</div>
                <div class="row" style="flex-wrap:wrap;">
                    <button class="btn ${act ? "btn-green" : "btn-primary"} btn-sm" onclick="window.__useProj('${esc(p.id)}')">${act ? "فعال است" : "ادامه پروژه"}</button>
                    ${p.checkpoint && p.checkpoint.can_resume ? `<button class="btn btn-amber btn-sm" onclick="window.__resumeProj('${esc(p.id)}')">▶ ادامه (#${p.checkpoint.step})</button>` : ""}
                    <button class="btn-outline btn-sm" onclick="window.__viewState('${esc(p.id)}')">STATE</button>
                    <button class="btn-outline btn-sm" onclick="window.__editMem('${esc(p.id)}')">یادآوری</button>
                    <button class="btn-outline btn-sm" onclick="window.__openProjDir('${esc(p.id)}')">📂 پوشه</button>
                    <button class="btn btn-red btn-sm" onclick="window.__delProj('${esc(p.id)}')">حذف</button>
                </div>
            </div>`;
        }).join("") : `<div class="card muted">هنوز پروژه‌ای ثبت نشده است؛ از فرم بالا اولین پروژه را بسازید.</div>`;
    }

    function renderSettings(s) {
        const focusEl = document.activeElement;
        if (focusEl !== $("#s-hub")) $("#s-hub").value = s.hub_url || "https://aia.zpir.ir/hub/api.php";
        if (focusEl !== $("#s-uid")) $("#s-uid").value = s.agent_uid || "";
        if (focusEl !== $("#s-hub-proxy")) $("#s-hub-proxy").value = s.hub_proxy || "";
        if (focusEl !== $("#s-llm-proxy")) $("#s-llm-proxy").value = s.llm_proxy || "";
        $("#s-sec-status").textContent = s.has_secret_key ? `کلید خصوصی: 🟢 ذخیره‌شده (${s.masked_secret_key})` : "کلید خصوصی: ⚪ ثبت نشده";
        $("#chk-allow-desktop").checked = !!s.allow_full_desktop_control;
        $("#chk-allow-install").checked = !!s.allow_software_install;
        $("#chk-allow-power").checked = !!s.allow_power_actions;
        $("#chk-tray").checked = !!s.minimize_to_tray;
        $("#chk-startup").checked = !!s.auto_start_windows;
        $("#s-admin-info").textContent = s.is_admin
            ? "✅ برنامه هم‌اکنون با دسترسی کامل مدیر سیستم (Administrator) اجرا شده است."
            : "ℹ️ برای مدیریت سرویس‌های ویندوز و نصب‌های سیستمی می‌توانید «اجرا با دسترسی مدیر» را بزنید.";

        const c = s.connectors || {};
        if (focusEl !== $("#c-tg-chat")) $("#c-tg-chat").value = (c.telegram && c.telegram.default_chat_id) || "";
        if (focusEl !== $("#c-ig-uid")) $("#c-ig-uid").value = (c.instagram && c.instagram.ig_user_id) || "";
        if (focusEl !== $("#c-yt-ch")) $("#c-yt-ch").value = (c.youtube && c.youtube.channel_id) || "";
        $("#conns-status").textContent = `Telegram: ${c.telegram && c.telegram.configured ? "🟢 (" + c.telegram.masked_token + ")" : "⚪"} | Instagram: ${c.instagram && c.instagram.configured ? "🟢 (" + c.instagram.masked_token + ")" : "⚪"} | YouTube: ${c.youtube && c.youtube.configured ? "🟢 (" + c.youtube.masked_key + ")" : "⚪"}`;

        const provs = s.providers || [];
        $("#llm-list").innerHTML = provs.length ? provs.map((p) => `
            <div class="row-between subcard">
                <div><strong>${p.enabled ? "🟢" : "⚪"} ${esc(p.preset)} • ${esc(p.model)}</strong><div class="muted">کلید: ${esc(p.masked_key)}</div></div>
                <div class="row">
                    <button class="btn-outline btn-sm" onclick="window.__togLlm('${esc(p.name)}')">${p.enabled ? "غیرفعال" : "فعال"}</button>
                    <button class="btn btn-red btn-sm" onclick="window.__delLlm('${esc(p.name)}')">حذف</button>
                </div>
            </div>
        `).join("") : `<div class="muted">هنوز مدل زبانی ثبت نشده است.</div>`;
    }

    async function loadSkills() {
        try {
            const res = await api("skills");
            const arr = res.skills || [];
            $("#skills-list").innerHTML = arr.length
                ? arr.map((s) => `<div>• <strong>${esc(s.name)}</strong> (v${esc(s.version || "1.0")}) — ${esc(s.description || "")}</div>`).join("")
                : "پلاگین فعالی یافت نشد.";
        } catch (_) {}
    }

    function renderAttachmentBars() {
        const pb = $("#proj-att-bar");
        if (st.projAtts.length) {
            pb.classList.remove("hidden");
            pb.innerHTML = `<span>📎 ضمیمه (${st.projAtts.length} در input): ${esc(st.projAtts.map((x) => x.filename).join("، "))}</span><button class="btn-outline btn-sm" id="x-pa">✕</button>`;
            $("#x-pa").onclick = () => { st.projAtts = []; renderAttachmentBars(); };
        } else pb.classList.add("hidden");

        const cb = $("#chat-att-bar");
        if (st.chatAtts.length) {
            cb.classList.remove("hidden");
            cb.innerHTML = `<span>📎 ضمیمه (${st.chatAtts.length} در input): ${esc(st.chatAtts.map((x) => x.filename).join("، "))}</span><button class="btn-outline btn-sm" id="x-ca">✕</button>`;
            $("#x-ca").onclick = () => { st.chatAtts = []; renderAttachmentBars(); };
        } else cb.classList.add("hidden");
    }

    function uploadFileToInput(file, targetArr) {
        if (!file) return;
        const r = new FileReader();
        r.onload = async () => {
            const b64 = String(r.result || "").split(",")[1] || "";
            try {
                const res = await api("upload_attachment", { method: "POST", body: { filename: file.name, data_b64: b64 } });
                targetArr.push({ filename: res.filename, path: res.path });
                renderAttachmentBars();
                refreshState();
                toast(`📎 «${res.filename}» در پوشه input ذخیره و ضمیمه شد.`);
            } catch (e) { toast(e.message); }
        };
        r.readAsDataURL(file);
    }

    async function captureWebcam(targetArr) {
        toast("📷 در حال عکس‌برداری با وب‌کم...");
        try {
            const res = await api("capture_webcam", { method: "POST", body: {} });
            targetArr.push({ filename: res.filename, path: res.path });
            renderAttachmentBars();
            refreshState();
            toast(`📷 عکس وب‌کم در پوشه input ذخیره شد: ${res.filename}`);
        } catch (e) { toast("❌ " + e.message); }
    }

    function addBubble(text, isUser) {
        const d = document.createElement("div");
        d.className = "bubble " + (isUser ? "u" : "a");
        d.textContent = isUser ? text : `${text}\n🔊 (برای پخش مجدد کلیک کنید)`;
        if (!isUser) d.onclick = () => speakPersian(text);
        $("#chat-messages").appendChild(d);
        $("#chat-messages").scrollTop = $("#chat-messages").scrollHeight;
    }

    async function sendChat(msg, fromVoice = false) {
        const atts = st.chatAtts.slice();
        const label = msg || (atts.length ? `📎 ضمیمه: ${atts.map((a) => a.filename).join("، ")}` : "");
        addBubble(label, true);
        st.chatAtts = [];
        renderAttachmentBars();
        $("#voice-status").textContent = "⏳ در حال دریافت پاسخ از ایجنت...";
        try {
            const res = await api("live_chat", {
                method: "POST",
                body: { message: msg, voice_mode: fromVoice || $("#chk-voice-reply").checked, attachments: atts.map((a) => a.path) },
            });
            addBubble(res.reply, false);
            refreshState();
            if ($("#chk-voice-reply").checked) {
                speakPersian(res.reply, () => {
                    if (fromVoice && $("#chk-cont-voice").checked) toggleDictation();
                });
            } else {
                $("#voice-status").textContent = `پاسخ با ${res.provider}`;
            }
        } catch (e) {
            addBubble("❌ " + e.message, false);
            $("#voice-status").textContent = "خطا در دریافت پاسخ.";
        }
    }

    function toggleDictation() {
        const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!SR) return toast("تشخیص گفتار مرورگر پشتیبانی نشد؛ از «🔴 ضبط صوت مستقیم میکروفون» استفاده کنید.");
        if (st.dictating) {
            st.dictating = false;
            try { st.speechRec && st.speechRec.stop(); } catch (_) {}
            $("#btn-speech-dictate").textContent = "🎙️ گفتار به متن (پیوسته)";
            const txt = ($("#chat-input").value || st.speechText).trim();
            st.speechText = "";
            if (txt) { $("#chat-input").value = ""; sendChat(txt, true); }
            return;
        }
        stopAudio();
        st.dictating = true;
        st.speechText = "";
        $("#btn-speech-dictate").textContent = "⏹ پایان گفتار و ارسال";
        $("#voice-status").textContent = "🎙️ در حال گوش دادن... پس از پایان دکمه را بزنید.";
        const rec = new SR();
        rec.lang = "fa-IR";
        rec.continuous = true;
        rec.interimResults = true;
        rec.onresult = (ev) => {
            let full = "";
            for (let i = 0; i < ev.results.length; i++) full += ev.results[i][0].transcript + " ";
            st.speechText = full.trim();
            $("#chat-input").value = st.speechText;
        };
        rec.onend = () => { if (st.dictating) try { rec.start(); } catch (_) {} };
        st.speechRec = rec;
        rec.start();
    }

    async function toggleMicRecord() {
        if (!st.micRecording) {
            stopAudio();
            try {
                await api("mic_start", { method: "POST", body: {} });
                st.micRecording = true;
                $("#btn-mic-record").textContent = "⏹ توقف و ارسال صدا";
                $("#voice-status").textContent = "🔴 در حال ضبط مستقیم از میکروفون ویندوز...";
            } catch (e) { toast("❌ " + e.message); }
        } else {
            st.micRecording = false;
            $("#btn-mic-record").textContent = "🔴 ضبط صوت مستقیم میکروفون (دقیق)";
            addBubble("🎙️ [پیام صوتی میکروفون ارسال شد]", true);
            $("#voice-status").textContent = "⏳ در حال تحلیل مستقیم صدا و پاسخ...";
            try {
                const res = await api("mic_stop_and_chat", { method: "POST", body: {} });
                addBubble(res.reply, false);
                if ($("#chk-voice-reply").checked) speakPersian(res.reply);
                else $("#voice-status").textContent = "آماده گفتگو";
            } catch (e) {
                addBubble("❌ " + e.message, false);
                $("#voice-status").textContent = "خطا در پردازش صوت.";
            }
        }
    }

    window.__useProj = async (id) => { await api("project_set_active", { method: "POST", body: { id } }); toast("✅ پروژه فعال شد."); refreshState(); };
    window.__delProj = async (id) => { if (!confirm("پروژه فقط از لیست حذف شود؟ (فایل‌های Downloads\\agent باقی می‌مانند)")) return; await api("project_remove", { method: "POST", body: { id } }); refreshState(); };
    window.__openProjDir = async (id) => { await api("project_open_folder", { method: "POST", body: { id } }); };
    window.__editMem = async (id) => {
        const res = await api("project_memory", { params: { id } });
        st.modalProjectId = id;
        $("#modal-title").textContent = `PROJECT_MEMORY.md — ${res.project.name}`;
        $("#modal-editor").value = res.memory || "";
        $("#modal-bg").classList.remove("hidden");
    };
    window.__resumeProj = async (id) => {
        $("#pcmd-out").textContent = "⏳ در حال ادامه پروژه از آخرین چک‌پوینت STATE.json...";
        try {
            const res = await api("project_resume", { method: "POST", body: { project_id: id } });
            $("#pcmd-out").textContent = res.output;
            refreshState();
        } catch (err) { $("#pcmd-out").textContent = "❌ " + err.message; }
    };
    window.__viewState = async (id) => {
        try {
            const res = await api("project_state", { params: { id } });
            st.modalProjectId = "";
            $("#modal-title").textContent = "STATE.json — حافظه فشرده و چک‌پوینت پروژه";
            $("#modal-editor").value = JSON.stringify(res.state, null, 2);
            $("#modal-bg").classList.remove("hidden");
        } catch (err) { toast(err.message); }
    };
        window.__togLlm = async (name) => { await api("llm_toggle", { method: "POST", body: { name } }); refreshState(); };
    window.__delLlm = async (name) => { await api("llm_delete", { method: "POST", body: { name } }); refreshState(); };

    $$(".nav-btn").forEach((b) => b.onclick = () => switchTab(b.dataset.tab));
    $("#btn-onb-theme").onclick = toggleTheme;
    $("#btn-theme-toggle").onclick = toggleTheme;
    $("#btn-theme-light").onclick = () => applyTheme("light");
    $("#btn-theme-dark").onclick = () => applyTheme("dark");
    $("#btn-refresh").onclick = () => { refreshState(); loadSkills(); };
    $("#btn-copy-support").onclick = () => { navigator.clipboard.writeText("+989125123036").catch(() => {}); toast("شماره پشتیبانی کپی شد: +989125123036"); };

    const handleImportCfg = (e) => {
        const f = e.target.files && e.target.files[0];
        if (!f) return;
        f.text().then(async (raw) => {
            const res = await api("import_config", { method: "POST", body: { raw_json: raw } });
            toast("✅ " + res.message);
            refreshState();
        }).catch((err) => toast("❌ " + err.message));
        e.target.value = "";
    };
    $("#inp-onb-cfg").onchange = handleImportCfg;
    $("#inp-set-cfg").onchange = handleImportCfg;

    $("#onb-form").onsubmit = async (e) => {
        e.preventDefault();
        const pk = $("#o-prov").value;
        const [defModel, defUrl] = PRESETS[pk] || ["", ""];
        try {
            await api("save_account", {
                method: "POST",
                body: {
                    hub_url: $("#o-hub").value.trim(),
                    agent_uid: $("#o-uid").value.trim(),
                    secret_key: $("#o-sec").value.trim(),
                    initial_provider: pk,
                    initial_model: defModel,
                    initial_base_url: defUrl,
                    initial_api_key: $("#o-apikey").value.trim(),
                },
            });
            $("#o-sec").value = "";
            $("#o-apikey").value = "";
            toast("✅ فعال‌سازی انجام شد!");
            refreshState();
        } catch (err) { toast("❌ " + err.message); }
    };

    $("#proj-create-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
            const res = await api("project_create", { method: "POST", body: { name: $("#p-name").value.trim(), description: $("#p-desc").value.trim() } });
            $("#p-name").value = "";
            $("#p-desc").value = "";
            toast(res.message);
            refreshState();
        } catch (err) { toast("❌ " + err.message); }
    };
    $("#btn-scan-dl").onclick = async () => { const r = await api("project_scan", { method: "POST", body: {} }); toast(`اسکن شد؛ ${r.added} پروژه جدید اضافه گردید.`); refreshState(); };
    $("#btn-open-dl").onclick = () => api("project_open_folder", { method: "POST", body: { id: st.activeProjectId } });
    $("#btn-proj-clear").onclick = async () => { await api("project_set_active", { method: "POST", body: { id: "" } }); refreshState(); };

    $("#inp-proj-att").onchange = (e) => { uploadFileToInput(e.target.files[0], st.projAtts); e.target.value = ""; };
    $("#btn-proj-cam").onclick = () => captureWebcam(st.projAtts);
    $("#btn-pcmd-run").onclick = async () => {
        const txt = $("#pcmd-text").value.trim();
        if (!txt && !st.projAtts.length) return toast("متن دستور یا ضمیمه وارد کنید.");
        $("#pcmd-out").textContent = "⏳ در حال اجرا روی پروژه فعال...";
        try {
            const res = await api("project_run_cmd", {
                method: "POST",
                body: { project_id: st.activeProjectId, command: txt, attachments: st.projAtts.map((x) => x.path) },
            });
            $("#pcmd-out").textContent = res.output;
            $("#pcmd-text").value = "";
            st.projAtts = [];
            renderAttachmentBars();
            refreshState();
        } catch (err) { $("#pcmd-out").textContent = "❌ " + err.message; }
    };

    $("#inp-chat-att").onchange = (e) => { uploadFileToInput(e.target.files[0], st.chatAtts); e.target.value = ""; };
    $("#btn-chat-cam").onclick = () => captureWebcam(st.chatAtts);
    $("#btn-chat-send").onclick = () => { const m = $("#chat-input").value.trim(); if (!m && !st.chatAtts.length) return; $("#chat-input").value = ""; sendChat(m, false); };
    $("#chat-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#btn-chat-send").click(); } });
    $("#btn-speech-dictate").onclick = toggleDictation;
    $("#btn-mic-record").onclick = toggleMicRecord;
    $("#btn-tts-test").onclick = () => speakPersian("سلام! پخش صوتی فارسی نسخه ویندوز ایجنت شما آماده و فعال است.");
    $("#btn-tts-stop").onclick = () => { stopAudio(); $("#voice-status").textContent = "پخش صدا متوقف شد."; };
    $("#btn-chat-clear").onclick = async () => { await api("chat_clear", { method: "POST", body: {} }); $("#chat-messages").innerHTML = ""; addBubble("گفتگوی جدید آماده است.", false); };

    const doStart = async () => { const r = await api("service_start", { method: "POST", body: {} }); toast(r.ok ? "✅ سرویس شروع شد." : r.error); refreshState(); };
    const doStop = async () => { await api("service_stop", { method: "POST", body: {} }); toast("توقف درخواست شد."); setTimeout(refreshState, 600); };
    $("#btn-side-start").onclick = doStart;
    $("#btn-st-start").onclick = doStart;
    $("#btn-side-stop").onclick = doStop;
    $("#btn-st-stop").onclick = doStop;
    $("#btn-st-test").onclick = async () => {
        toast("در حال تست اتصال HMAC...");
        try { const r = await api("test_hub", { method: "POST", body: {} }); toast(r.message); refreshState(); }
        catch (err) { toast("❌ " + err.message); }
    };
    $("#btn-reload-skills").onclick = async () => { await api("reload_skills", { method: "POST", body: {} }); loadSkills(); toast("مهارت‌ها بازخوانی شدند."); };
    $("#btn-clear-logs").onclick = async () => { await api("clear_logs", { method: "POST", body: {} }); refreshState(); };

    $("#llm-preset").onchange = () => {
        const [m, u] = PRESETS[$("#llm-preset").value] || ["", ""];
        $("#llm-model").value = m;
        $("#llm-url").value = u;
    };
    $("#llm-preset").onchange();

    $("#llm-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
            const r = await api("llm_upsert", {
                method: "POST",
                body: { preset: $("#llm-preset").value, model: $("#llm-model").value.trim(), base_url: $("#llm-url").value.trim(), api_key: $("#llm-key").value.trim() },
            });
            $("#llm-key").value = "";
            toast("✅ " + r.message);
            refreshState();
        } catch (err) { toast("❌ " + err.message); }
    };

    $("#btn-save-account").onclick = async () => {
        try {
            const r = await api("save_account", {
                method: "POST",
                body: {
                    hub_url: $("#s-hub").value.trim(),
                    agent_uid: $("#s-uid").value.trim(),
                    secret_key: $("#s-sec").value.trim(),
                    hub_proxy: $("#s-hub-proxy").value.trim(),
                    llm_proxy: $("#s-llm-proxy").value.trim(),
                    allow_full_desktop_control: $("#chk-allow-desktop").checked,
                    allow_software_install: $("#chk-allow-install").checked,
                    allow_power_actions: $("#chk-allow-power").checked,
                    minimize_to_tray: $("#chk-tray").checked,
                },
            });
            $("#s-sec").value = "";
            toast("✅ " + r.message);
            refreshState();
        } catch (err) { toast("❌ " + err.message); }
    };
    $("#chk-startup").onchange = async () => {
        try { await api("startup_toggle", { method: "POST", body: { enabled: $("#chk-startup").checked } }); toast("تنظیم اجرای خودکار ویندوز ذخیره شد."); }
        catch (err) { toast("❌ " + err.message); }
    };
    $("#btn-relaunch-admin").onclick = async () => {
        try {
            const r = await api("relaunch_admin", { method: "POST", body: {} });
            toast(r.already_admin ? "هم‌اکنون با دسترسی مدیر اجرا شده است." : "در حال باز کردن مجدد با دسترسی مدیر...");
        } catch (err) { toast("❌ " + err.message); }
    };

    $("#btn-save-tg").onclick = async () => { await api("connector_save", { method: "POST", body: { connector: "telegram", field1: $("#c-tg-tok").value, field2: $("#c-tg-chat").value } }); $("#c-tg-tok").value = ""; toast("✅ کانکتور تلگرام ذخیره شد."); refreshState(); };
    $("#btn-save-ig").onclick = async () => { await api("connector_save", { method: "POST", body: { connector: "instagram", field1: $("#c-ig-tok").value, field2: $("#c-ig-uid").value } }); $("#c-ig-tok").value = ""; toast("✅ کانکتور اینستاگرام ذخیره شد."); refreshState(); };
    $("#btn-save-yt").onclick = async () => { await api("connector_save", { method: "POST", body: { connector: "youtube", field1: $("#c-yt-key").value, field2: $("#c-yt-ch").value } }); $("#c-yt-key").value = ""; toast("✅ کانکتور یوتیوب ذخیره شد."); refreshState(); };

    $("#modal-close").onclick = () => $("#modal-bg").classList.add("hidden");
    $("#modal-save").onclick = async () => {
        if (!st.modalProjectId) { $("#modal-bg").classList.add("hidden"); return; }
        await api("project_save_memory", { method: "POST", body: { id: st.modalProjectId, memory: $("#modal-editor").value } });
        $("#modal-bg").classList.add("hidden");
        toast("✅ فایل یادآوری ذخیره شد.");
    };

    addBubble("سلام! من آماده مکالمه متنی و صوتی فارسی و اجرای دستورات کامپیوتری روی ویندوز هستم.", false);
    refreshState();
    setInterval(() => {
        const tag = (document.activeElement && document.activeElement.tagName || "").toUpperCase();
        if (tag !== "INPUT" && tag !== "TEXTAREA" && tag !== "SELECT") refreshState();
    }, 6000);
})();
