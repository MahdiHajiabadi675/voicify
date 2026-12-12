"""موتورهای TTS رایگان + زنجیره پشتیبان.

ترتیب تلاش:
   1) edge-tts  → صدای نورال مایکروسافت (کیفیت عالی، فارسی و انگلیسی)
   2) gTTS      → پشتیبان گوگل (فقط انگلیسی/عربی — فارسی ندارد)
   3) Piper     → موتور محلی/آفلاین (اگر نصب شده باشد)

⚠️ برای فارسی فقط edge-tts کار می‌کند: gTTS از `fa` پشتیبانی نمی‌کند
(گویش `translate_tws` گوگل حذف شده). پس اگر edge-tts قطع شود، هیچ
جایگزینِ فارسی وجود ندارد — لاگ دقیقاً همین را می‌گوید.

هر موتوری که در دسترس نباشد رد می‌شود و موتور بعدی امتحان می‌گردد،
تا پست هرگز بدون صدا نماند.
"""

from __future__ import annotations

import asyncio
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

from ..config import CFG
from .edge import (
    VOICE_MAP,
    resolve_tune,
    resolve_voice,
    synthesize_edge,
    synthesize_edge_timed,
)
from .gtts_engine import synthesize_gtts
from .piper import PIPER_MODELS, model_path, piper_available, synthesize_piper


@dataclass
class Synthesis:
    path: Path
    engine: str
    voice: str
    words: list[dict] | None = None   # مرز کلمه‌ای (برای ویدیوی متحرک)


class AllEnginesFailed(RuntimeError):
    pass


# هر موتور: (نام، فعال بودن، تابع async(text, voice, lang, out_path)))
Engine = tuple[str, bool, Callable[..., Awaitable[Path]]]


def _engines() -> list[Engine]:
    return [
        ("edge", True, synthesize_edge),
        ("gtts", CFG.gtts_enabled, synthesize_gtts),
        ("piper", piper_available(), synthesize_piper),
    ]


async def _retry(factory, tries: int = 3):
    """چند بار تلاش دوباره با فاصله‌ی افزایشی (خطاهای گذرای شبکه‌ی edge-tts)."""
    last: Exception | None = None
    for attempt in range(tries):
        try:
            return await factory()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt + 1 < tries:
                await asyncio.sleep(1.5 * (attempt + 1))
    assert last is not None
    raise last


async def _call(fn, name: str, text: str, voice: str, lang: str, out: Path, tune: dict):
    """فقط موتور edge لحنِ (سرعت/زیر و بمی) مخصوصِ صدای انتخابی را می‌گیرد."""
    if name == "edge":
        return await _retry(lambda: fn(text, voice, lang, out, tune=tune))
    return await fn(text, voice, lang, out)


async def synthesize(text: str, voice_id: str, lang: str, workdir: Path) -> Synthesis:
    """تولید فایل صوتی از متن با زنجیره پشتیبان موتورها."""
    text = (text or "").strip()
    if not text:
        raise AllEnginesFailed("متن خالی است")

    workdir.mkdir(parents=True, exist_ok=True)
    # صدای آفلاین Piper (مثلاً امیر): مستقیم با مدل خودش؛ اگر نشد، فرید (edge)
    key = (voice_id or "").strip().lower()
    if key in PIPER_MODELS:
        model = model_path(key)
        if model and piper_available():
            try:
                path = await synthesize_piper(text, key, lang, workdir / "tts_piper_voice.wav", model=str(model))
                if path.exists() and path.stat().st_size >= 512:
                    return Synthesis(path=path, engine="piper", voice=key)
            except Exception as exc:  # noqa: BLE001
                print(f"[tts] Piper ({key}) شکست خورد؛ به فرید برمی‌گردد: {exc}")
        voice_id = "fa-farid"

    voice = resolve_voice(voice_id, lang)
    tune = resolve_tune(voice_id)
    errors: list[str] = []

    for name, enabled, fn in _engines():
        if not enabled:
            continue
        out = workdir / f"tts_{name}.mp3" if name != "piper" else workdir / f"tts_{name}.wav"
        try:
            path = await _call(fn, name, text, voice, lang, out, tune)
            if not path.exists() or path.stat().st_size < 512:
                raise RuntimeError("فایل صوتی خالی تولید شد")
            return Synthesis(path=path, engine=name, voice=voice)
        except Exception as exc:  # noqa: BLE001 — هر خطایی یعنی رفتن به موتور بعدی
            errors.append(f"{name}: {exc}")
            if out.exists():
                out.unlink(missing_ok=True)

    raise AllEnginesFailed(" | ".join(errors) or "هیچ موتوری در دسترس نیست")


async def synthesize_timed(text: str, voice_id: str, lang: str, workdir: Path) -> Synthesis:
    """همان synthesize ولی اگر موتور edge-tts باشد، زمان‌بندی کلمه‌ها را هم می‌دهد.

    برای موتورهای دیگر (gTTS/Piper) زمان‌بندی وجود ندارد → words = None
    و ویدیو به‌صورت خودکار به حالت ثابت برمی‌گردد.
    """
    text = (text or "").strip()
    if not text:
        raise AllEnginesFailed("متن خالی است")

    if (voice_id or "").strip().lower() in PIPER_MODELS:
        # Piper زمان‌بندی کلمه‌ها ندارد؛ مسیر عادی (با پشتیبان) استفاده می‌شود
        return await synthesize(text, voice_id, lang, workdir)

    workdir.mkdir(parents=True, exist_ok=True)
    voice = resolve_voice(voice_id, lang)
    tune = resolve_tune(voice_id)

    out = workdir / "tts_timed.mp3"
    try:
        path, words = await _retry(lambda: synthesize_edge_timed(text, voice, lang, out, tune=tune))
        if path.exists() and path.stat().st_size >= 512:
            return Synthesis(path=path, engine="edge", voice=voice, words=words or None)
        out.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001
        out.unlink(missing_ok=True)
        print(f"[tts] edge-tts زمان‌دار شکست خورد، به موتور عادی برمی‌گردد: {exc}")

    return await synthesize(text, voice_id, lang, workdir)


def health() -> dict[str, object]:
    """وضعیت موتورها برای endpoint /health."""
    return {
        "edge": True,
        "gtts": CFG.gtts_enabled,
        "piper": piper_available(),
        "ffmpeg": shutil.which("ffmpeg") is not None,
        # gTTS فارسی ندارد → فقط وقتی مفید است که انگلیسی بخواند
        "gtts_fa": False,
    }
