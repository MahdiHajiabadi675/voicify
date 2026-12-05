"""ماژول مانیتورینگ — نمایش «چه اتفاقی دارد می‌افتد» داخل ربات.

منبع داده:
  • حالت تولید  → D1 (از طریق Worker /api/stats)
  • حالت محلی   → SQLite خود سرویس
"""

from __future__ import annotations

from typing import Any

from . import store

# وضعیت‌ها → ایموجی
STATUS_EMOJI = {
    "done": "✅",
    "failed": "❌",
    "queued": "⏳",
    "running": "🔄",
}

MODE_FA = {
    "voice": "🔊 صوت",
    "video": "🎬 ویدیو",
    "both": "🔀 هر دو",
}

MAX_ROWS = 10


def _when(ts: Any) -> str:
    """'2026-12-06 01:23:45' → '12/06 01:23'"""
    if not ts:
        return "—"
    s = str(ts)
    if len(s) >= 16 and s[4] == "-":
        return f"{s[5:7]}/{s[8:10]} {s[11:16]}"
    return s[:16]


def _fail(data: dict[str, Any], what: str) -> str:
    return (
        f"⚠️ خطا در خواندن {what}:\n"
        f"«{data.get('error') or data.get('totals_error') or 'نامشخص'}»\n\n"
        "اگر Worker تازه مستقر شده، چند لحظه بعد دوباره امتحان کنید."
    )


# ─────────────────────────────────────────────────────────────
# /jobs — لاگ آخرین تبدیل‌ها
# ─────────────────────────────────────────────────────────────

async def jobs_text(chat_id: int, title: str | None = None) -> str:
    data = await store.fetch_stats(chat_id, days=14)
    if not data.get("ok"):
        return _fail(data, "لاگ تبدیل‌ها")

    rows: list[dict[str, Any]] = data.get("recent") or []
    if not rows:
        return (
            "📋 لاگ تبدیل‌ها\n\n"
            "هنوز تبدیلی ثبت نشده است.\n"
            "یک پست در کانال بگذارید تا اینجا نمایش داده شود."
        )

    head = "📋 آخرین تبدیل‌ها"
    if title:
        head += f"\n{title}"

    lines: list[str] = [head, ""]
    for j in rows[:MAX_ROWS]:
        emoji = STATUS_EMOJI.get(str(j.get("status")), "•")
        mode = MODE_FA.get(str(j.get("mode")), str(j.get("mode") or "—"))
        chars = int(j.get("chars") or 0)
        secs = j.get("seconds")
        dur = f" · {float(secs):.1f}s" if secs else ""
        line = f"{emoji} {_when(j.get('created_at'))} · {mode} · {chars} نویسه{dur}"
        err = str(j.get("error") or "").strip()
        if err:
            line += f"\n    ↳ ⚠️ {err[:90]}"
        lines.append(line)

    t = data.get("totals") or {}
    lines += [
        "",
        "──────────────",
        f"✅ موفق: {int(t.get('done') or 0)}",
        f"❌ ناموفق: {int(t.get('failed') or 0)}",
    ]
    if int(t.get("failed") or 0) > 0:
        lines += [
            "",
            "💡 خطاها را در تب Actions مخزن گیت‌هاب ببینید:",
            "github.com/MahdiHajiabadi675/voicify/actions",
        ]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────
# /stats — آمار روزانه
# ─────────────────────────────────────────────────────────────

async def stats_text(chat_id: int, days: int = 14, title: str | None = None) -> str:
    data = await store.fetch_stats(chat_id, days=days)
    if not data.get("ok"):
        return _fail(data, "آمار")

    t = data.get("totals") or {}
    daily: list[dict[str, Any]] = data.get("daily") or []

    head = f"📊 آمار {days} روز اخیر"
    if title:
        head += f"\n{title}"

    lines: list[str] = [
        head,
        "",
        f"✅ کل تبدیل موفق: {int(t.get('done') or 0)}",
        f"❌ کل تبدیل ناموفق: {int(t.get('failed') or 0)}",
        f"📦 کل ثبت‌شده: {int(t.get('total') or 0)}",
    ]

    if daily:
        lines += ["", "روز به روز:"]
        for d in daily[:days]:
            count = int(d.get("count") or 0)
            bar = "█" * min(count, 20)
            lines.append(f"  {d.get('day')}  {bar} {count}")
    else:
        lines += ["", "هنوز آمار روزانه‌ای ثبت نشده است."]

    if int(t.get("failed") or 0) == 0 and int(t.get("done") or 0) > 0:
        lines += ["", "همه‌چیز سالم است 🎉"]

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────
# /status — وضعیت لحظه‌ای
# ─────────────────────────────────────────────────────────────

async def status_text(chat_id: int, settings: dict[str, Any], title: str | None = None) -> str:
    data = await store.fetch_stats(chat_id, days=14)
    t = (data.get("totals") or {}) if data.get("ok") else {}

    from .settings_ui import MODE_LABELS as MODE_FA_LABELS, ON_OFF  # noqa: E402

    enabled = "✅ فعال" if settings.get("enabled", 1) else "❌ غیرفعال"
    mode = MODE_FA_LABELS.get(str(settings.get("mode", "voice")), str(settings.get("mode")))
    limit = settings.get("daily_limit", 0)
    limit_txt = "نامحدود" if not limit else f"{limit} پست در روز"
    sum_ = ON_OFF.get(int(settings.get("summarize", 0) or 0), "—")
    music = ON_OFF.get(int(settings.get("music", 0) or 0), "—")
    edit = ON_OFF.get(int(settings.get("edit_updates", 1) or 1), "—")

    head = "🩺 وضعیت ربات"
    if title:
        head += f"\nکانال: {title}"

    return "\n".join(
        [
            head,
            "",
            f"🚦 وضعیت: {enabled}",
            f"🎛️ نوع خروجی: {mode}",
            f"🗣️ صدا: {settings.get('voice_id', 'auto')}",
            f"✂️ خلاصه‌سازی: {sum_}",
            f"🎵 موسیقی: {music}",
            f"🔁 همگام با ادیت پست: {edit}",
            f"📊 سقف روزانه: {limit_txt}",
            "",
            "── آمار ──",
            f"✅ موفق: {int(t.get('done') or 0)}",
            f"❌ ناموفق: {int(t.get('failed') or 0)}",
            f"🕐 آخرین به‌روزرسانی تنظیمات: {_when(settings.get('updated_at'))}",
        ]
    )
