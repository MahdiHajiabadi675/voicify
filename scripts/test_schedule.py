"""تست زمان‌بندی انتشار در حالت «خلاصه‌ی پرسش» (حالت محلی، بدون شبکه).

اجرا از ریشه‌ی ریپو:  python scripts/test_schedule.py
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
DATA = tempfile.mkdtemp(prefix="voicify-sched-")
os.environ["DATA_DIR"] = DATA
sys.path.insert(0, str(ROOT / "service"))

from app import digest, handlers, store  # noqa: E402

FAILS: list[str] = []
CHAT, OWNER = -1002, 88


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else f" → {detail}"))
    if not cond:
        FAILS.append(name)


class FakeTG:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []
        self.calls: list[tuple[str, dict]] = []

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        self.sent.append((chat_id, text))
        return {"message_id": 700 + len(self.sent)}

    async def call(self, method, **kw):
        self.calls.append((method, kw))
        return {}

    async def answer_callback(self, cb_id, text=None, alert=False):
        return None

    async def delete_message(self, chat_id, message_id):
        return True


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
    conn.execute(
        "INSERT OR REPLACE INTO channels (chat_id, title, added_by, convert_mode) VALUES (?, 'کانال', ?, 'digest')",
        (CHAT, OWNER),
    )
    conn.commit()
    conn.close()


async def main() -> None:
    set_owner_and_mode()
    for i in range(2):
        await digest.enqueue(CHAT, 300 + i, f"پست زمان‌بندی {i}", {})
    await digest.tick()
    dig = (await store.digest_list("open"))[0]
    did = dig["id"]

    print("انتخاب و زمان‌بندی:")
    await digest.on_callback({"callback_id": "c", "from": {"id": OWNER}, "data": f"dg:{did}:t:0"})
    await digest.on_callback({"callback_id": "c", "from": {"id": OWNER}, "data": f"dg:{did}:s:3"})
    check("پست انتخاب‌شده برای زمان‌بندی ثبت شد", (await store.queue_list(CHAT, "scheduled"))[0]["message_id"] == 300)
    check("پست انتخاب‌نشده رها شد", not [p for p in await store.queue_list(CHAT, "waiting")])
    check("هنوز چیزی تبدیل نشده", produced == [], produced)
    due_now = await store.queue_due(datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
    check("قبل از ساعت مقرر، پستی سررسیده نیست", due_now == [], due_now)

    print("ارسال در موعد:")
    conn = sqlite3.connect(Path(DATA) / "voicify.db")
    past = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE pending_posts SET opts = json_set(opts, '$.run_at', ?) WHERE status = 'scheduled'", (past,))
    conn.commit()
    conn.close()
    await digest.tick()
    check("پست در موعد ریپلای‌شده فرستاده شد", produced == [300], produced)
    check("وضعیت پست به done رسید", (await store.queue_list(CHAT, "scheduled")) == [])

    print()
    if FAILS:
        print(f"❌ {len(FAILS)} تست ناموفق")
        sys.exit(1)
    print("✅ همه‌ی تست‌ها گذشتند")


asyncio.run(main())
