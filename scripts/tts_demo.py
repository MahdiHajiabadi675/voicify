#!/usr/bin/env python3
"""
دموی سریع: تبدیل یک متن فارسی/انگلیسی به صدا — بدون نیاز به ربات یا سرور.

مثال:
    python scripts/tts_demo.py --text "سلام، این یک تست برای کانال شماست."
    python scripts/tts_demo.py --text "Hello, this is a test." --voice en-aria
    python scripts/tts_demo.py --file post.txt --both
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

# کنسول ویندوز ممکن است cp1252 باشد؛ خروجی فارسی را UTF-8 کن
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service"))

from app import engines, media, textprep  # noqa: E402
from app.config import ensure_dirs  # noqa: E402


async def run(text: str, voice_id: str, out: Path, both: bool, music: bool, style: str) -> int:
    ensure_dirs()
    prepared = textprep.prepare(text, voice_id)
    if not prepared.text:
        print("متن خالی است")
        return 1

    voice = engines.resolve_voice(voice_id, prepared.lang)
    print(f"زبان: {prepared.lang} | صدا: {voice} | کاراکتر: {len(prepared.text)}")

    workdir = Path(tempfile.mkdtemp(prefix="demo_"))
    karaoke = both and style == "karaoke"
    if karaoke:
        synth = await engines.synthesize_timed(prepared.text, voice, prepared.lang, workdir)
        if synth.words:
            print(f"✅ موتور: {synth.engine} | کلمات زمان‌دار: {len(synth.words)}")
        else:
            print(f"✅ موتور: {synth.engine} | ⚠ زمان‌بندی ندارد → ویدیوی ثابت")
    else:
        synth = await engines.synthesize(prepared.text, voice, prepared.lang, workdir)
        print(f"✅ موتور: {synth.engine}")

    ogg = await media.to_voice(
        synth.path, out.with_suffix(".ogg"), music=media.pick_music() if music else None
    )
    print(f"🎙️ صدا (voice): {ogg}")

    # نسخه mp3 هم برای گوش دادن راحت‌تر
    if synth.path.suffix == ".mp3":
        print(f"🎧 فایل خام: {synth.path}")

    if both:
        if karaoke and synth.words:
            mp4 = await media.make_karaoke_video(
                prepared.text,
                ogg,
                out.with_suffix(".mp4"),
                lang=prepared.lang,
                title="Voicify Demo",
                words=synth.words,
            )
            print(f"🎬 ویدیوی متحرک (کاراوکه): {mp4}")
        else:
            poster = media.render_poster(
                prepared.text, workdir / "poster.png", prepared.lang, "Voicify Demo"
            )
            mp4 = await media.make_video(poster, ogg, out.with_suffix(".mp4"))
            print(f"🎬 ویدیو (ثابت): {mp4}")

    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--text", default="")
    p.add_argument("--file", default="")
    p.add_argument("--voice", default="auto",
                   help="auto|fa-dilara|fa-dilara-slow|fa-dilara-deep|fa-dilara-bright|fa-farid|fa-farid-slow|fa-farid-deep|en-aria|en-guy")
    p.add_argument("--out", default="./demo")
    p.add_argument("--both", action="store_true", help="ویدیو هم بساز")
    p.add_argument("--music", action="store_true", help="موسیقی پس‌زمینه")
    p.add_argument(
        "--style",
        default="karaoke",
        choices=["karaoke", "static"],
        help="karaoke = خطوط همزمان با خواندن ظاهر شوند | static = تصویر ثابت",
    )
    args = p.parse_args()

    text = args.text
    if args.file:
        text = Path(args.file).read_text(encoding="utf-8")
    if not text:
        text = (
            "سلام! این یک نمونه از تبدیل پست کانال تلگرام به صدا است. "
            "با اضافه کردن ربات به کانال، هر پستی که بگذارید بلافاصله به صوت تبدیل می‌شود."
        )

    return asyncio.run(run(text, args.voice, Path(args.out), args.both, args.music, args.style))


if __name__ == "__main__":
    sys.exit(main())
