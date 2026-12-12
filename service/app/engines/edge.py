"""موتور اصلی: edge-tts (Microsoft Edge Neural) — کاملاً رایگان."""

from __future__ import annotations

from pathlib import Path

import edge_tts

from ..config import CFG

# نگاشت صداهای موجود در UI به صداهای واقعی edge-tts
VOICE_MAP: dict[str, str] = {
    "auto": "",  # بر اساس زبان انتخاب می‌شود
    "fa-amir": "piper",  # Piper آفلاین — در engines.synthesize جدا مدیریت می‌شود
    # فارسی (پیش‌فرض: فرید — انتخاب شما از بین نمونه‌ها)
    "fa-auto": "fa-IR-FaridNeural",
    "fa-dilara": "fa-IR-DilaraNeural",
    "fa-dilara-slow": "fa-IR-DilaraNeural",
    "fa-dilara-deep": "fa-IR-DilaraNeural",
    "fa-farid": "fa-IR-FaridNeural",
    "fa-farid-slow": "fa-IR-FaridNeural",
    "fa-farid-deep": "fa-IR-FaridNeural",
    "fa-dilara-bright": "fa-IR-DilaraNeural",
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
    "fa-IR-FaridNeural": "-8%",
    "fa-IR-DilaraNeural": "-10%",
    "en-US-JennyNeural": "-4%",
    "en-US-AriaNeural": "-4%",
    "en-US-GuyNeural": "-4%",
}
DEFAULT_RATE = "-6%"

# ── لحنِ هر «گزینهٔ صدا» در پنل (کلید = voice_id انتخابی کاربر) ──
# صدای دیلرا یکی بیشتر نیست؛ برای اینکه بتوانید نسخه‌ی بهترش را
# پیدا کنید سه حالت دارد. هرکدام را انتخاب کنید و یک پست آزمایشی بفرستید.
VOICE_TUNE: dict[str, dict[str, str]] = {
    # کمی کندتر از حالت پیش‌فرض → کلمات کامل‌تر و طبیعی‌تر شنیده می‌شوند
    "fa-dilara": {"rate": "-10%"},
    # شمرده و آرام — برای متن‌های خبری/آموزشی
    "fa-dilara-slow": {"rate": "-18%"},
    # کمی بم‌تر → صمیمی‌تر و کمتر «رباتیک»
    "fa-dilara-deep": {"rate": "-10%", "pitch": "-6Hz"},
    # روشن و پرانرژی → برای پست‌های تبلیغاتی/اطلاع‌رسانی
    "fa-dilara-bright": {"rate": "-4%", "pitch": "+4Hz"},
    # فرید شمرده → خبری و آموزشی
    "fa-farid-slow": {"rate": "-16%"},
    # فرید بم و آرام → گفتار رسمی‌تر و گرم‌تر
    "fa-farid-deep": {"rate": "-8%", "pitch": "-8Hz"},
}


def resolve_tune(voice_id: str) -> dict[str, str]:
    """لحنِ (سرعت/زیر و بمی) مخصوص گزینهٔ صدای انتخاب‌شده."""
    return dict(VOICE_TUNE.get((voice_id or "").strip().lower(), {}))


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


async def _stream_edge(
    text: str,
    voice: str,
    lang: str,
    out: Path,
    tune: dict[str, str] | None = None,
) -> tuple[Path, list[dict]]:
    """سنتز با edge-tts و برگرداندن مرزهای کلمه‌ای (برای ویدیوی متحرک)."""
    voice = voice or DEFAULT_BY_LANG.get(lang, DEFAULT_BY_LANG["en"])
    t = tune or {}
    # اولویت: متغیر محیطی سراسری ← لحنِ گزینهٔ صدا ← پیش‌فرضِ خودِ صدا
    rate = CFG.edge_rate or t.get("rate") or VOICE_RATE.get(voice, DEFAULT_RATE)
    default_pitch = "+0Hz"
    pitch = (
        (CFG.edge_pitch if CFG.edge_pitch and CFG.edge_pitch != default_pitch else "")
        or t.get("pitch")
        or default_pitch
    )
    print(f"[tts] voice={voice} rate={rate} pitch={pitch}")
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


async def synthesize_edge(
    text: str, voice: str, lang: str, out: Path, tune: dict[str, str] | None = None
) -> Path:
    path, _ = await _stream_edge(text, voice, lang, out, tune=tune)
    return path


async def synthesize_edge_timed(
    text: str,
    voice: str,
    lang: str,
    out: Path,
    tune: dict[str, str] | None = None,
) -> tuple[Path, list[dict]]:
    """همان synthesize_edge ولی زمان شروع/پایان هر کلمه را هم برمی‌گرداند."""
    return await _stream_edge(text, voice, lang, out, tune=tune)
