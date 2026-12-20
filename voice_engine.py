"""Windows Persian Voice Playback & Direct Microphone Recorder (Swarm Agent v4.0)."""

from __future__ import annotations

import ctypes
import io
import os
import platform
import re
import subprocess
import tempfile
import threading
import time
import urllib.parse
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests


def clean_text_for_speech(raw: str, max_len: int = 700) -> str:
    txt = re.sub(r"https?://\S+", " ", str(raw or ""))
    txt = re.sub(r"```[\s\S]*?```", " ", txt)
    txt = re.sub(r"[*_`#~>\[\]|]+", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt[:max_len]


def split_tts_chunks(text: str, max_len: int = 150) -> List[str]:
    out: List[str] = []
    rem = text.strip()
    while len(rem) > max_len:
        cut = max(
            rem.rfind(".", 0, max_len),
            rem.rfind("؟", 0, max_len),
            rem.rfind("!", 0, max_len),
            rem.rfind("،", 0, max_len),
            rem.rfind(" ", 0, max_len),
        )
        if cut < 35:
            cut = max_len
        out.append(rem[:cut].strip())
        rem = rem[cut:].strip()
    if rem:
        out.append(rem)
    return out


def fetch_online_tts_mp3(text: str, lang: str = "fa", proxy: str = "") -> bytes:
    """Fetches Persian/English MP3 audio from Google TTS endpoints (with optional proxy)."""
    enc = urllib.parse.quote(text[:180], safe="")
    urls = [
        f"https://translate.googleapis.com/translate_tts?ie=UTF-8&client=gtx&tl={lang}&q={enc}",
        f"https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl={lang}&q={enc}",
    ]
    sess = requests.Session()
    if proxy and proxy.lower() != "direct":
        sess.trust_env = False
        sess.proxies = {"http": proxy, "https": proxy}
    else:
        sess.trust_env = True
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://translate.google.com/",
    }
    for u in urls:
        try:
            r = sess.get(u, headers=headers, timeout=10)
            if r.ok and len(r.content) > 200:
                return r.content
        except Exception:
            continue
    return b""


def speak_on_windows_speakers(raw_text: str, proxy: str = "") -> Dict[str, Any]:
    """Speaks text aloud directly through Windows PC speakers (Online Persian MP3 via winmm MCI, fallback PowerShell SAPI)."""
    text = clean_text_for_speech(raw_text, max_len=500)
    if not text:
        return {"ok": False, "error": "متن برای خواندن خالی است."}

    has_fa = any("\u0600" <= ch <= "\u06FF" for ch in text)
    lang = "fa" if has_fa else "en"

    if platform.system().lower() == "windows":
        # Tier 1: Online Persian/English MP3 played natively via winmm.dll (zero extra libraries!)
        chunks = split_tts_chunks(text, 150)
        played_any = False
        tmp_files: List[Path] = []
        try:
            winmm = ctypes.windll.winmm
            for idx, ch in enumerate(chunks):
                mp3 = fetch_online_tts_mp3(ch, lang=lang, proxy=proxy)
                if not mp3:
                    continue
                tf = Path(tempfile.gettempdir()) / f"swarm_tts_{int(time.time()*1000)}_{idx}.mp3"
                tf.write_bytes(mp3)
                tmp_files.append(tf)
                alias = f"swarm_s_{idx}"
                winmm.mciSendStringW(f'open "{tf}" type mpegvideo alias {alias}', None, 0, None)
                winmm.mciSendStringW(f"play {alias} wait", None, 0, None)
                winmm.mciSendStringW(f"close {alias}", None, 0, None)
                played_any = True
        except Exception:
            pass
        finally:
            for tf in tmp_files:
                try:
                    tf.unlink(missing_ok=True)
                except Exception:
                    pass

        if played_any:
            return {"ok": True, "engine": "online_mp3_winmm", "spoken_len": len(text)}

        # Tier 2: Built-in Windows SAPI SpeechSynthesizer via PowerShell
        try:
            ps_script = (
                "Add-Type -AssemblyName System.Speech;"
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                "$s.Speak($env:SWARM_TTS_TEXT);"
            )
            env = os.environ.copy()
            env["SWARM_TTS_TEXT"] = text
            subprocess.run(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
                env=env,
                timeout=35,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return {"ok": True, "engine": "windows_sapi", "spoken_len": len(text)}
        except Exception as exc:
            return {"ok": False, "error": f"خطای پخش صوت ویندوز: {exc}"}

    return {"ok": False, "error": "پخش مستقیم بلندگو فقط در محیط ویندوز فعال است."}


class MicRecorder:
    """Thread-safe Windows microphone WAV recorder using sounddevice + stdlib wave."""

    def __init__(self, sample_rate: int = 16000) -> None:
        self.sample_rate = sample_rate
        self._lock = threading.Lock()
        self._recording = False
        self._frames: List[bytes] = []
        self._stream: Any = None

    @property
    def is_recording(self) -> bool:
        return self._recording

    def start(self) -> Dict[str, Any]:
        with self._lock:
            if self._recording:
                return {"ok": True, "recording": True}
            try:
                import sounddevice as sd  # type: ignore
            except Exception as exc:
                return {"ok": False, "error": f"ماژول میکروفون (sounddevice) در دسترس نیست: {exc}"}

            self._frames = []

            def callback(indata: Any, frames: int, time_info: Any, status: Any) -> None:
                if self._recording:
                    self._frames.append(bytes(indata))

            try:
                self._recording = True
                self._stream = sd.RawInputStream(
                    samplerate=self.sample_rate,
                    channels=1,
                    dtype="int16",
                    callback=callback,
                )
                self._stream.start()
                return {"ok": True, "recording": True}
            except Exception as exc:
                self._recording = False
                self._stream = None
                return {"ok": False, "error": f"خطا در باز کردن میکروفون: {exc}"}

    def stop_to_wav(self, out_path: Path) -> Dict[str, Any]:
        with self._lock:
            if not self._recording:
                return {"ok": False, "error": "ضبط صدا فعال نیست."}
            self._recording = False
            try:
                if self._stream is not None:
                    self._stream.stop()
                    self._stream.close()
            except Exception:
                pass
            self._stream = None
            raw_pcm = b"".join(self._frames)
            self._frames = []

        if len(raw_pcm) < 1600:
            return {"ok": False, "error": "صدایی ضبط نشد (زمان ضبط خیلی کوتاه بود)."}

        out_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)  # 16-bit PCM
            wf.setframerate(self.sample_rate)
            wf.writeframes(raw_pcm)

        return {"ok": True, "path": str(out_path), "bytes": out_path.stat().st_size, "mime_type": "audio/wav"}

    def record_fixed_seconds(self, seconds: float, out_path: Path) -> Dict[str, Any]:
        sec = max(1.0, min(60.0, float(seconds)))
        st = self.start()
        if not st.get("ok"):
            return st
        time.sleep(sec)
        return self.stop_to_wav(out_path)
