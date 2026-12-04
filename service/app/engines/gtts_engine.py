"""پشتیبان: gTTS (Google Translate TTS) — رایگان، بدون کلید API."""

from __future__ import annotations

from pathlib import Path

from gtts import gTTS


async def synthesize_gtts(text: str, voice: str, lang: str, out: Path) -> Path:
    """gTTS به صدا کار ندارد؛ فقط زبان (fa/en) مهم است."""
    code = "fa" if lang == "fa" else "en"
    try:
        tts = gTTS(text=text, lang=code, tld="com")
        tts.save(str(out))
    except Exception as exc:  # noqa: BLE001 — نوع خطا بین نسخه‌های gTTS فرق دارد
        raise RuntimeError(f"gTTS: {exc}") from exc
    return out
