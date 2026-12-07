"""تست واقعی مسیر «ویدیو»: edge-tts + ffmpeg (بدون مocks برای موتور صدا/ویدیو).

هدف: بفهمیم چرا حالت video در Actions خروجی نمی‌دهد.
Fake فقط برای تلگرام است (اسکریپت‌ها به شبکه‌ی تلگرام دسترسی ندارند).
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service"))

from app import handlers, media, store  # noqa: E402
from app.config import CFG  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    if cond:
        print(f"  ✅ {name}")
    else:
        print(f"  ❌ {name} → {detail}")
        FAILS.append(name)


class FakeTG:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []

    async def send_voice(self, chat_id, path, caption=None, reply_to=None, **kw):
        p = Path(path)
        self.sent.append(("voice", {"chat": chat_id, "size": p.stat().st_size if p.exists() else 0,
                                     "caption": caption}))
        return {"message_id": 900 + len(self.sent)}

    async def send_video(self, chat_id, path, caption=None, reply_to=None, **kw):
        p = Path(path)
        self.sent.append(("video", {"chat": chat_id, "size": p.stat().st_size if p.exists() else 0,
                                    "caption": (caption or "")[:60]}))
        if not p.exists() or p.stat().st_size == 0:
            raise RuntimeError(f"ویدیوی خالی/ناپدید: {path}")
        return {"message_id": 1900 + len(self.sent)}

    async def send_message(self, chat_id, text, **kw):
        self.sent.append(("text", {"text": str(text)[:80]}))
        return {"message_id": 2900 + len(self.sent)}

    async def edit_message_text(self, *a, **kw):
        return {"message_id": 1}

    async def delete_message(self, *a, **kw):
        return True


async def run_post(mode: str, text: str, music: int = 0) -> list[tuple[str, dict]]:
    tg = FakeTG()
    handlers.TG = tg
    handlers.store.get_settings = None  # نباید استفاده شود (settings در payload است)
    payload = {
        "chat": {"id": -1001234, "type": "channel", "title": "کانال آزمایشی"},
        "message_id": 77,
        "text": text,
        "settings": {
            "chat_id": -1001234, "mode": mode, "voice_id": "auto",
            "summarize": 0, "music": music, "edit_updates": 1,
            "daily_limit": 0, "translate": 0, "enabled": 1,
        },
    }

    async def fake_settings(*a, **kw):  # نباید صدا زده شود
        raise AssertionError("settings باید از payload بیاید")

    store.get_settings = fake_settings
    await handlers.handle_post(payload)
    return tg.sent


async def main() -> None:
    ensure_dirs()
    text = "این یک جمله آزمایشی است برای بررسی مسیر ویدیو. " * 4  # ~۲۲۰ نویسه

    print("0) شکل‌دهی متن فارسی (باگ «حروف پراکنده»)")
    from app import engines, textprep  # noqa: F811

    fa = "این یک متن آزمایشی فارسی است"
    shaped = media._shape(fa, "en")
    check(
        "فارسی حتی با lang=en شکل‌دهی می‌شود (حروف می‌چسبند)",
        shaped != fa and media._shape(fa, "fa") == shaped,
        repr(shaped),
    )
    check(
        "متن لاتین دست نمی‌خورد",
        media._shape("hello world", "fa") == "hello world",
        media._shape("hello world", "fa"),
    )
    lay = media.prepare_layout(fa, "en", title="کانال آزمایشی")
    check("چیدمان راست‌به‌چپ می‌ماند حتی با lang=en", lay.rtl is True, lay.rtl)
    check(
        "خطوط رندرشده با خط خام فرق دارند (شکل‌دهی شده)",
        bool(lay.lines) and lay.lines[0] != lay.raw_lines[0],
        (lay.lines[:1], lay.raw_lines[:1]),
    )
    mixed = (
        "آپدیت جدید واتساپ: WhatsApp Messenger v2.24 released today "
        "با رفع باگ و حالت تاریک"
    )
    check(
        "تشخیص زبانِ پست فارسیِ لاتین‌دار → fa",
        textprep.detect_lang(mixed) == "fa",
        textprep.detect_lang(mixed),
    )
    check(
        "پست کاملاً انگلیسی → en",
        textprep.detect_lang("The new iPhone 17 Pro comes with a faster A19 chip") == "en",
        textprep.detect_lang("The new iPhone 17 Pro comes with a faster A19 chip"),
    )
    check(
        "resolve_tune دیلرا سرعت دارد",
        engines.resolve_tune("fa-dilara").get("rate") == "-10%",
        engines.resolve_tune("fa-dilara"),
    )
    def _pct(v: str) -> int:
        return abs(int(str(v).replace("%", "").replace("-", "").replace("+", "") or 0))

    check(
        "دیلرا-شمرده کندتر از دیلرا است",
        _pct(engines.resolve_tune("fa-dilara-slow").get("rate", "0%"))
        > _pct(engines.resolve_tune("fa-dilara").get("rate", "0%")),
        (engines.resolve_tune("fa-dilara-slow"), engines.resolve_tune("fa-dilara")),
    )
    check(
        "دیلرا-صمیمی زیر و بمی دارد",
        engines.resolve_tune("fa-dilara-deep").get("pitch") == "-6Hz",
        engines.resolve_tune("fa-dilara-deep"),
    )
    check(
        "صدای ناشناخته لحن پیش‌فرض می‌گیرد",
        engines.resolve_tune("auto") == {},
        engines.resolve_tune("auto"),
    )
    check(
        "هر سه گزینهٔ فارسی به edge وصل‌اند",
        all(
            engines.resolve_voice(k, "fa") == "fa-IR-DilaraNeural"
            for k in ("fa-dilara", "fa-dilara-slow", "fa-dilara-deep")
        ),
        [engines.resolve_voice(k, "fa") for k in ("fa-dilara", "fa-dilara-slow", "fa-dilara-deep")],
    )

    print("1) حالت video")
    sent = await run_post("video", text)
    kinds = [k for k, _ in sent]
    check("دقیقاً یک ویدیو فرستاده شد", kinds.count("video") == 1, kinds)
    check("ویسی فرستاده نشده", "voice" not in kinds, kinds)
    if sent:
        print(f"     جزئیات: {sent}")

    print("2) حالت both")
    sent = await run_post("both", text)
    kinds = [k for k, _ in sent]
    check("هم ویس هم ویدیو", kinds.count("voice") == 1 and kinds.count("video") == 1, kinds)

    print("3) حالت voice با موزیک (assets/music خالی است؟)")
    # ⚠️ مسیر مطلقِ ریشه‌ی مخزن — چون CFG.music_dir نسبی است و به CWD بستگی دارد
    music_dir = Path(__file__).resolve().parents[1] / "assets" / "music"
    files = list(music_dir.glob("*")) if music_dir.exists() else []
    print(f"     music_dir={music_dir} → {len(files)} فایل")
    sent = await run_post("voice", text, music=1)
    kinds = [k for k, _ in sent]
    check("ویس فرستاده شد", kinds.count("voice") == 1, kinds)

    print("4) نگهبان رگرسیون")
    src = (
        Path(__file__).resolve().parents[1] / "service" / "app" / "media.py"
    ).read_text(encoding="utf-8")
    feed = src.split("def _feed", 1)[-1].split("asyncio.to_thread(_feed)", 1)[0]
    # باگ واقعی Actions: communicate() روی stdinِ بسته → Python ≤3.12
    # ValueError «flush of closed file» می‌دهد و کل ویدیو می‌شکست.
    check(
        "proc.communicate داخل _feed نیست (باگ flush of closed file)",
        "proc.communicate" not in feed,
        "دوباره communicate() برگشته!",
    )
    check(
        "فایل موسیقی در assets/music هست",
        len([p for p in files if p.suffix.lower() == ".mp3"]) >= 2,
        [p.name for p in files],
    )

    print(f"\nنتیجه: {'همه پاس ✅' if not FAILS else f'{len(FAILS)} خطا ❌'}")
    if FAILS:
        sys.exit(1)


def ensure_dirs() -> None:
    from app.config import ensure_dirs as _e

    _e()


if __name__ == "__main__":
    asyncio.run(main())
