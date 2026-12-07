"""تست سهمیه‌ها و تنظیمات زنده (حالت محلی، بدون شبکه).

اجرا از ریشه‌ی ریپو:  python scripts/test_quota.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="voicify-test-")
sys.path.insert(0, str(ROOT / "service"))

from app import store  # noqa: E402

FAILS: list[str] = []


def run(coro):
    return asyncio.run(coro)


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else f" → {detail}"))
    if not cond:
        FAILS.append(name)


G = store.GLOBAL_KEY

print("سهمیه‌ی کاربر:")
check("تبدیل اول با سقف 2 مجاز است", run(store.reserve([(111, 2), (G, 0)])) is None)
check("تبدیل دوم مجاز است", run(store.reserve([(111, 2), (G, 0)])) is None)
check("تبدیل سوم رد می‌شود", run(store.reserve([(111, 2), (G, 0)])) == 0)
check("کاربر دیگر تحت تأثیر نیست", run(store.reserve([(222, 2), (G, 0)])) is None)

print("سقف کل سرویس:")
check("تبدیل اول از سقف کل ۳ مجاز", run(store.reserve([(333, 0), (G, 3)])) is None)
check("تبدیل دوم مجاز", run(store.reserve([(444, 0), (G, 3)])) is None)
check("تبدیل سوم مجاز", run(store.reserve([(555, 0), (G, 3)])) is None)
check("تبدیل چهارم به‌خاطر سقف کل رد می‌شود", run(store.reserve([(666, 5), (G, 3)])) == 1)
check("رد شدن به‌خاطر سقف کل، سهمیه‌ی کاربر را مصرف نمی‌کند",
      run(store.used_today(666)) == 0, run(store.used_today(666)))

print("تنظیمات زنده:")
check("مقدار پیش‌فرض برمی‌گردد", run(store.get_kv("guest_tts", True)) is True)
run(store.set_kv("guest_tts", False))
check("بعد از تغییر، مقدار جدید خوانده می‌شود", run(store.get_kv("guest_tts", True)) is False)
run(store.set_kv("global_daily_cap", 50))
check("عدد هم ذخیره می‌شود", run(store.get_kv("global_daily_cap", 0)) == 50)

print("آمار ادمین:")
ov = run(store.admin_overview())
check("جمع تبدیل‌های امروز سرویس شمرده شده", ov["global_today"] == 3, ov)

print()
if FAILS:
    print(f"❌ {len(FAILS)} تست ناموفق")
    sys.exit(1)
print("✅ همه‌ی تست‌ها گذشتند")
