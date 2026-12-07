"""تست جریان «خلاصه‌ی پرسش» در حالت محلی (بدون شبکه، با تلگرام و صدای ساختگی).

اجرا از ریشه‌ی ریپو:  python scripts/test_digest.py
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = tempfile.mkdtemp(prefix="voicify-digest-")
os.environ["DATA_DIR"] = DATA
sys.path.insert(0, str(ROOT / "service"))

from app import digest, handlers, store  # noqa: E402

FAILS: list[str] = []
CHAT, OWNER = -1001, 77


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else f" → {detail}"))
    if not cond:
        FAILS.append(name)


class FakeTG:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str, dict | None]] = []
        self.edits: list[tuple[str, dict]] = []
        self.deleted: list[int] = []
        self.voices: list[int] = []

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        self.sent.append((chat_id, text, reply_markup))
        return {"message_id": 500 + len(self.sent)}

    async def call(self, method, **kw):
        self.edits.append((method, kw))
        return {}

    async def answer_callback(self, cb_id, text=None, alert=False):
        return None

    async def delete_message(self, chat_id, message_id):
        self.deleted.append(message_id)
        return True

    async def send_voice(self, chat_id, path, **kw):
        self.voices.append(kw.get("reply_to") or -1)
        return {"message_id": 9}


tg = FakeTG()
handlers.TG = tg
handlers._tg = lambda: tg
produced: list[int] = []


async def fake_send_post_audio(chat_id, reply_to, text, settings, opts):
    produced.append(int(reply_to))


handlers.send_post_audio = fake_send_post_audio


def set_owner_and_mode() -> None:
    store._db()
    conn = sqlite3.connect(Path(DATA) / "voicify.db")
    conn.execute("INSERT OR REPLACE INTO channels (chat_id, title, added_by, convert_mode) VALUES (?, 'کانال', ?, 'digest')", (CHAT, OWNER))
    conn.commit()
    conn.close()


async def main() -> None:
    set_owner_and_mode()

    print("جمع‌آوری پست‌ها:")
    for i in range(3):
        await digest.enqueue(CHAT, 100 + i, f"پست شماره {i}", {})
    check("سه پست در صف", len(await store.queue_list(CHAT, "waiting")) == 3)

    print("خلاصه‌ی اول:")
    await digest.tick()
    check("یک پیام خصوصی به مالک", len(tg.sent) == 1 and tg.sent[0][0] == OWNER, tg.sent)
    dig = (await store.digest_list("open"))[0]
    check("خلاصه ثبت شده", dig["owner_id"] == OWNER and len(dig["ids"]) == 3, dig)

    print("انتخاب و تبدیل:")
    await digest.on_callback({"callback_id": "c", "from": {"id": OWNER}, "data": f"dg:{dig['id']}:t:0"})
    await digest.on_callback({"callback_id": "c", "from": {"id": OWNER}, "data": f"dg:{dig['id']}:t:2"})
    check("دو پست انتخاب شد", len((await store.digest_get(dig["id"]))["selected"]) == 2)
    await digest.on_callback({"callback_id": "c", "from": {"id": 999}, "data": f"dg:{dig['id']}:ok"})
    check("غیرمالک نمی‌تواند تأیید کند", produced == [], produced)
    await digest.on_callback({"callback_id": "c", "from": {"id": OWNER}, "data": f"dg:{dig['id']}:ok"})
    check("دو پست ریپلای‌شده تبدیل شدند", sorted(produced) == [100, 102], produced)
    check("پست بدون انتخاب رها شد", (await store.queue_list(CHAT, "waiting")) == [])
    check("خلاصه بسته شد", (await store.digest_get(dig["id"]))["status"] == "done")

    print("انقضا (بی‌پاسخ):")
    for i in range(2):
        await digest.enqueue(CHAT, 200 + i, f"جدید {i}", {})
    # خلاصه‌ی دوم را با زمان قدیمی بسازیم تا از مهلت گذشته باشد
    await digest.tick()  # فاصله‌ی ۲ ساعت از خلاصه‌ی قبلی هنوز نگذشته → نباید بفرستد
    check("قبل از فاصله‌ی زمانی خلاصه‌ی جدید نمی‌فرستد", len(tg.sent) == 1, len(tg.sent))
    conn = sqlite3.connect(Path(DATA) / "voicify.db")
    old = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE digests SET created_at = ? WHERE id = ?", (old, dig["id"]))
    conn.execute("UPDATE pending_posts SET created_at = ? WHERE status = 'waiting'", (old,))
    conn.commit()
    conn.close()
    await digest.tick()
    check("خلاصه‌ی تازه پس از فاصله فرستاده شد", len(tg.sent) == 2, len(tg.sent))
    dig2 = (await store.digest_list("open"))[0]
    conn = sqlite3.connect(Path(DATA) / "voicify.db")
    conn.execute("UPDATE digests SET created_at = ? WHERE id = ?", (old, dig2["id"]))
    conn.commit()
    conn.close()
    await digest.tick()
    check("بعد از ۳۰ دقیقه بی‌پاسخ، پیام خلاصه پاک شد", dig2["message_id"] in tg.deleted, tg.deleted)
    check("بعد از انقضا هیچ تبدیلی انجام نشد", produced == [100, 102], produced)
    check("پست‌های رها‌شده دیگر منتظر نیستند", (await store.queue_list(CHAT, "waiting")) == [])

    print()
    if FAILS:
        print(f"❌ {len(FAILS)} تست ناموفق")
        sys.exit(1)
    print("✅ همه‌ی تست‌ها گذشتند")


asyncio.run(main())
