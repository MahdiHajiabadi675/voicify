"""موتور اصلی: edge-tts (Microsoft Edge Neural) — کاملاً رایگان."""

from __future__ import annotations

from pathlib import Path

import edge_tts

from ..config import CFG

# نگاشت صداهای موجود در UI به صداهای واقعی edge-tts
VOICE_MAP: dict[str, str] = {
    "auto": "",  # بر اساس زبان انتخاب می‌شود
    # فارسی (پیش‌فرض: فرید — انتخاب شما از بین نمونه‌ها)
    "fa-auto": "fa-IR-FaridNeural",
    "fa-dilara": "fa-IR-DilaraNeural",
    "fa-farid": "fa-IR-FaridNeural",
    # انگلیسی
    "en-auto": "en-US-JennyNeural",
    "en-aria": "en-US-AriaNeural",
    "en-guy": "en-US-GuyNeural",
    "en-jenny": "en-US-JennyNeural",
}

DEFAULT_BY_LANG: dict[str, str] = {
    "fa": "fa-IR-FaridNeural",
    "en": "en-US-JennyNeural",
}

# ── تنظیم لحن هر صدا ─────────────────────────────────────────
# کمی کندتر خواندن، در فارسی طبیعی‌تر و روان‌تر است.
# می‌توان با متغیر محیطی EDGE_RATE همه را یکجا تغییر داد (مثلاً "-10%").
VOICE_RATE: dict[str, str] = {
    "fa-IR-FaridNeural": "-6%",
    "fa-IR-DilaraNeural": "-6%",
    "en-US-JennyNeural": "-4%",
    "en-US-AriaNeural": "-4%",
    "en-US-GuyNeural": "-4%",
}
DEFAULT_RATE = "-6%"


def resolve_voice(voice_id: str, lang: str) -> str:
    """نام کامل صدای edge-tts را برای (تنظیمات کانال، زبان تشخیص‌داده‌شده) برمی‌گرداند."""
    vid = (voice_id or "auto").strip()
    key = vid.lower()
    if key in VOICE_MAP and VOICE_MAP[key]:
        return VOICE_MAP[key]
    # نام کامل edge-tts (مثلاً fa-IR-FaridNeural) مستقیم پذیرفته می‌شود
    if "neural" in key and "-" in vid:
        return vid
    return DEFAULT_BY_LANG.get(lang, DEFAULT_BY_LANG["en"])


async def _stream_edge(text: str, voice: str, lang: str, out: Path) -> tuple[Path, list[dict]]:
    """سنتز با edge-tts و برگرداندن مرزهای کلمه‌ای (برای ویدیوی متحرک)."""
    voice = voice or DEFAULT_BY_LANG.get(lang, DEFAULT_BY_LANG["en"])
    rate = CFG.edge_rate or VOICE_RATE.get(voice, DEFAULT_RATE)
    pitch = CFG.edge_pitch
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")

    words: list[dict] = []
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "wb") as fh:
        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                fh.write(chunk.get("data", b""))
            elif ctype in ("WordBoundary", "wordBoundary", "SentenceBoundary"):
                start = float(chunk.get("offset", 0)) / 1e7      # 100ns → ثانیه
                dur = float(chunk.get("duration", 0)) / 1e7
                words.append(
                    {"text": str(chunk.get("text", "")), "start": start, "end": start + dur}
                )
    return out, words


async def synthesize_edge(text: str, voice: str, lang: str, out: Path) -> Path:
    path, _ = await _stream_edge(text, voice, lang, out)
    return path


async def synthesize_edge_timed(
    text: str, voice: str, lang: str, out: Path
) -> tuple[Path, list[dict]]:
    """همان synthesize_edge ولی زمان شروع/پایان هر کلمه را هم برمی‌گرداند."""
    return await _stream_edge(text, voice, lang, out)
