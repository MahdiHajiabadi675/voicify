"""تست گزارش هفتگی و هشدار سکوت (حالت محلی، بدون شبکه).

اجرا از ریشه‌ی ریپو:  python scripts/test_maintenance.py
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
DATA = tempfile.mkdtemp(prefix="voicify-maint-")
os.environ["DATA_DIR"] = DATA
sys.path.insert(0, str(ROOT / "service"))

from app import digest, handlers, store  # noqa: E402

FAILS: list[str] = []
CHAT, OWNER = -1003, 99


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else f" → {detail}"))
    if not cond:
        FAILS.append(name)


class FakeTG:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        self.sent.append((chat_id, text))
        return {"message_id": 1}


tg = FakeTG()
handlers._tg = lambda: tg


def db() -> sqlite3.Connection:
    return sqlite3.connect(Path(DATA) / "voicify.db")


def ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


async def main() -> None:
    store._db()
    conn = db()
    conn.execute(
        "INSERT OR REPLACE INTO channels (chat_id, title, added_by, convert_mode) VALUES (?, 'کانال تست', ?, 'auto')",
        (CHAT, OWNER),
    )
    conn.execute(
        "INSERT INTO jobs (id, chat_id, message_id, status, created_at) VALUES ('j1', ?, 1, 'done', ?)",
        (CHAT, ago(10)),
    )
    conn.commit()
    conn.close()

    print("گزارش هفتگی:")
    await digest._maintenance(datetime.now(timezone.utc))
    check("اولین بار فقط زمان ثبت شد و پیام نرفت", tg.sent == [] or all("گزارش هفتگی" not in t for _, t in tg.sent), tg.sent)
    check("زمان گزارش ثبت شد", (await store.get_kv(f"weekly:{CHAT}")) is not None)

    print("هشدار سکوت:")
    conn = db()
    conn.execute("DELETE FROM kv WHERE k = ?", (f"silence:{CHAT}",))  # از اجرای اول، خنک‌سازی را پاک می‌کنیم
    conn.execute("UPDATE jobs SET created_at = ? WHERE id = 'j1'", (ago(5),))
    conn.execute("UPDATE kv SET v = ? WHERE k = ?", ('"' + ago(8) + '"', f"weekly:{CHAT}"))
    conn.commit()
    conn.close()
    tg.sent.clear()
    await digest._maintenance(datetime.now(timezone.utc))
    check("بعد از سکوت طولانی، هشدار به مالک رفت", any(c == OWNER and "پستی" in t for c, t in tg.sent), tg.sent)
    check("گزارش هفتگی هم رفت", any("گزارش هفتگی" in t for _, t in tg.sent), tg.sent)

    tg.sent.clear()
    await digest._maintenance(datetime.now(timezone.utc))
    check("هشدار تکراری در ۲۴ ساعت نمی‌آید", not any("پستی" in t for _, t in tg.sent), tg.sent)

    print()
    if FAILS:
        print(f"❌ {len(FAILS)} تست ناموفق")
        sys.exit(1)
    print("✅ همه‌ی تست‌ها گذشتند")


asyncio.run(main())
