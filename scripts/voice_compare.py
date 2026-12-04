#!/usr/bin/env python3
"""
مقایسه‌ی لحن صداها — یک متن واحد را با چند صدا/سرعت می‌سازد تا گوش کنی و انتخاب کنی.

    py -3 scripts/voice_compare.py

خروجی در: out/compare/
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service"))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

import edge_tts  # noqa: E402

from app import media, textprep  # noqa: E402

SAMPLE = (
    "سلام و خوش آمدید! در هفته‌ی گذشته، کانال ما ۱۲۴۰۰ بازدید جدید داشت "
    "که نسبت به ماه قبل ۸۵ درصد رشد نشان می‌دهد. "
    "از فردا ساعت ۹ صبح، سری جدید آموزش‌ها آغاز می‌شود. "
    "منتظر نظرات شما هستیم؛ لینک فرم نظرسنجی در بخش توضیحات آمده است."
)

VARIANTS = [
    ("1_dilara_sad", "fa-IR-DilaraNeural", "+0%"),
    ("2_dilara_minus6", "fa-IR-DilaraNeural", "-6%"),
    ("3_dilara_minus12", "fa-IR-DilaraNeural", "-12%"),
    ("4_farid_minus6", "fa-IR-FaridNeural", "-6%"),
    ("5_farid_minus12", "fa-IR-FaridNeural", "-12%"),
]


async def run() -> None:
    out_dir = Path(__file__).resolve().parents[1] / "out" / "compare"
    out_dir.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="compare_"))

    prepared = textprep.prepare(SAMPLE, "auto")
    print("متنی که خوانده می‌شود:\n", prepared.text, "\n")
    print(f"زبان تشخیص‌داده‌شده: {prepared.lang}\n")

    for name, voice, rate in VARIANTS:
        raw = workdir / f"{name}.mp3"
        await edge_tts.Communicate(prepared.text, voice, rate=rate).save(str(raw))
        final = await media.to_voice(raw, out_dir / f"{name}.ogg")
        seconds = await media.duration(final)
        kb = final.stat().st_size // 1024
        print(f"🎧 {name:22} صدا={voice:22} rate={rate:5} {seconds:5.1f}s  {kb} KB")

    print(f"\nپوشه خروجی: {out_dir}")
    print("گوش کن و شماره‌ی دلخواهت را بگو تا همان را پیش‌فرض کنیم.")


if __name__ == "__main__":
    asyncio.run(run())
