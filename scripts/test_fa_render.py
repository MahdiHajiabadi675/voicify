"""تست رگرسیون رندر متن فارسی روی ویدیو.

باگ قدیمی: وقتی Pillow با raqm کار می‌کند، اجرای arabic-reshaper + bidi
روی متن، حروف را دوبار شکل‌دهی می‌کرد و نتیجه «کلمه‌کلمه و برعکس» بود.

اجرا:  python scripts/test_fa_render.py   (از ریشه‌ی ریپو)
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "service"))

from app import media  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else f" → {detail}"))
    if not cond:
        FAILS.append(name)


SAMPLE = "سلام دوستان! امروز دربارهٔ تبدیل متن به صدا صحبت می‌کنیم."

print("شکل‌دهی:")
shaped = media._shape(SAMPLE)
if media._HAS_RAQM:
    # با raqm، متن نباید دستکاری شود (Pillow خودش شکل‌دهی می‌کند)
    check("raqm فعال: متن دست‌نخورده می‌ماند", shaped == SAMPLE, shaped[:40])
else:
    check("بدون raqm: متن شکل‌دهی می‌شود", shaped != SAMPLE)

print("جهت متن:")
opts = media._opts(SAMPLE)
if media._HAS_RAQM:
    check("raqm: جهت rtl تنظیم شده", opts.get("direction") == "rtl", opts)
else:
    check("بدون raqm: پارامتر جهت استفاده نمی‌شود", opts == {}, opts)

print("چیدمان خطوط:")
layout = media.prepare_layout(SAMPLE * 3, "fa")
check("متن به چند خط شکسته شده", len(layout.raw_lines) > 1, layout.raw_lines)
check("چیدمان راست‌به‌چپ است", layout.rtl is True)

print("زمان‌بندی کاراوکه:")
words = [{"text": w, "start": i * 0.4, "end": i * 0.4 + 0.35} for i, w in enumerate(SAMPLE.split())]
timings = media._line_timings(SAMPLE, layout.raw_lines[:1], words)
check("خط اول زمان شروع دارد", bool(timings) and timings[0][0] == 0.0, timings)

print()
if FAILS:
    print(f"❌ {len(FAILS)} تست ناموفق")
    sys.exit(1)
print("✅ همه‌ی تست‌ها گذشتند")
