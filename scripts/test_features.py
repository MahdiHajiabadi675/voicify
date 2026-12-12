"""تست‌های مرحله‌های جدید: هشتگ‌های کنترلی، زیرنویس SRT، و مسیر بی‌صدا/لیست سیاه.

اجرا از ریشه‌ی ریپو:  python scripts/test_features.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="voicify-feat-")
sys.path.insert(0, str(ROOT / "service"))

from app import handlers, media, store, subtitles, textprep  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else f" → {detail}"))
    if not cond:
        FAILS.append(name)


print("هشتگ‌های کنترلی:")
txt, o = textprep.parse_directives("سلام #ویدیو #فریدبم دنیا")
check("متن بدون هشتگ‌ها", txt == "سلام دنیا", txt)
check("حالت و صدا از هشتگ‌ها", o == {"mode": "video", "voice_id": "fa-farid-deep"}, o)
txt, o = textprep.parse_directives("#بی‌صدا خبر مهم")
check("#بی‌صدا پست را رد می‌کند", o.get("skip") is True, o)
txt, o = textprep.parse_directives("#بی‌صدا خبر")
check("نیم‌فاصله در هشتگ نادیده گرفته می‌شود", o.get("skip") is True, o)
txt, o = textprep.parse_directives("متن معمولی بدون هشتگ")
check("پست بی‌هشتگ دست‌نخورده است", txt == "متن معمولی بدون هشتگ" and o == {}, (txt, o))
txt, o = textprep.parse_directives("خبر #متن")
check("#متن فقط علامت صادرات می‌گذارد", o == {"export": True} and txt == "خبر", (txt, o))

print("زیرنویس SRT:")
words = [{"text": w, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, w in enumerate("یک دو سه چهار پنج شش هفت هشت نه".split())]
srt = subtitles.to_srt(words)
check("شماره‌گذاری بلوک‌ها از ۱", srt.startswith("1\n00:00:00,000 --> "), srt[:40])
check("هر بلوک حداکثر ۷ کلمه", all(len(c[2].split()) <= 7 for c in subtitles.cues(words)))
check("زمان با فرمت SRT", "00:00:03,000" in srt or "00:00:03,400" in srt, srt[:120])

print("گفتگو و ترجمه و بشنو:")
segs = textprep.split_dialog("علی: سلام\nنگار: سلام خوبی؟\nادامه‌ی نگار\nعلی: خوبم")
check("سه بخش با دو گوینده", [w for w, _ in segs] == ["علی", "نگار", "علی"], segs)
check("خط بی‌نام به گوینده‌ی قبلی می‌چسبد", "ادامه" in segs[1][1], segs)
check("یک گوینده گفتگو نیست", textprep.split_dialog("علی: سلام\nعلی: خداحافظ") == [])
_, o = textprep.parse_directives("متن #گفتگو #بشنو #انگلیسی")
check("هشتگ‌های گفتگو/بشنو/انگلیسی شناسایی می‌شوند",
      o == {"dialog": True, "listen": True, "translate": True}, o)

print("توضیح تصویر و آواتار:")
_, o = textprep.parse_directives("عکس #بدون‌توضیح")
check("#بدون‌توضیح توضیح تصویر را خاموش می‌کند", o == {"no_alt": True}, o)
import io as _io
from PIL import Image as _Image
_buf = _io.BytesIO(); _Image.new("RGB", (300, 300), (230, 80, 60)).save(_buf, "PNG")
media.set_brand_avatar(_buf.getvalue())
check("آواتار کانال ثبت شد", media._BRAND.get("avatar") is not None)
media.set_brand_avatar(b"not-an-image")
check("آواتار خراب، ویدیو را نمی‌شکند", media._BRAND.get("avatar") is None)
media.set_brand_avatar(_buf.getvalue())
_lay = media.prepare_layout("سلام دنیا", "fa", "کانال تست")
media.render_frame(_lay, Path(tempfile.gettempdir()) / "voicify_brand_test.png", active=None)
check("فریم برندشده ساخته شد", (Path(tempfile.gettempdir()) / "voicify_brand_test.png").exists())
media.set_brand_avatar(None)

print("بی‌صدا و لیست سیاه (مسیر پردازش):")
sent: list[str] = []


class FakeTG:
    async def send_message(self, chat_id, text, **kw):
        sent.append(text)
        return {"message_id": 1}

    async def me(self):
        return {"id": 42}

    async def member(self, chat_id, user_id):
        return {"status": "administrator", "can_post_messages": True, "can_edit_messages": True, "can_delete_messages": False}


handlers._tg = lambda: FakeTG()


async def main() -> None:
    called = []

    async def no_settings(*a, **k):
        called.append(1)
        return {"enabled": 1, "mode": "voice", "voice_id": "auto", "daily_limit": 0}

    store.get_settings = no_settings
    await handlers.handle_post({"chat": {"id": -100, "type": "channel"}, "message_id": 7, "text": "#بی‌صدا خبر", "settings": None})
    check("پست #بی‌صدا هیچ تبدیلی شروع نمی‌کند", not called, called)

    await store.set_kv("banned", [-200])
    await handlers.handle_post({"chat": {"id": -200, "type": "channel"}, "message_id": 8, "text": "خبر", "settings": None})
    check("چت مسدودشده نادیده گرفته می‌شود", not called, called)

    await handlers.handle_setup({"chat": {"id": -300, "type": "channel", "title": "کانال من"}, "from": {"id": 5}})
    check("چک‌لیست راه‌اندازی به مالک فرستاده شد", any("فعال شد" in s and "⚠️" in s for s in sent), sent[-1:])


asyncio.run(main())

print()
if FAILS:
    print(f"❌ {len(FAILS)} تست ناموفق")
    sys.exit(1)
print("✅ همه‌ی تست‌ها گذشتند")
