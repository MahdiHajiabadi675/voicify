"""پنل تنظیمات ادمین با دکمه‌های شیشه‌ای (Inline Keyboard).

قالب callback_data:  cfg:<بخش>:<مقدار>
"""

from __future__ import annotations

from typing import Any

MODE_LABELS = {
    "voice": "🔊 صوت",
    "video": "🎬 ویدیو",
    "both": "🔀 هر دو",
}

VOICE_OPTIONS: list[tuple[str, str]] = [
    ("auto", "🤖 خودکار (تشخیص زبان)"),
    ("fa-dilara", "فارسی — دیلرا (مونث)"),
    ("fa-farid", "فارسی — فرید (مذکر)"),
    ("en-aria", "English — Aria"),
    ("en-guy", "English — Guy"),
]

VOICE_LABELS = dict(VOICE_OPTIONS)

ON_OFF = {1: "✅ روشن", 0: "❌ خاموش"}


def _btn(text: str, data: str) -> dict[str, str]:
    return {"text": text, "callback_data": data}


def settings_text(s: dict[str, Any], channel_title: str | None = None) -> str:
    head = f"⚙️ تنظیمات ربات صوتی"
    if channel_title:
        head += f"\nکانال: {channel_title}"
    mode = MODE_LABELS.get(str(s.get("mode", "voice")), str(s.get("mode")))
    voice = VOICE_LABELS.get(str(s.get("voice_id", "auto")), str(s.get("voice_id")))
    limit = s.get("daily_limit", 0)
    limit_txt = "نامحدود" if not limit else f"{limit} پست در روز"
    enabled = "✅ فعال" if s.get("enabled", 1) else "❌ غیرفعال"

    return (
        f"{head}\n\n"
        f"🎛️ نوع خروجی: {mode}\n"
        f"🗣️ صدا: {voice}\n"
        f"✂️ خلاصه‌سازی: {ON_OFF.get(int(s.get('summarize', 0)), '—')}\n"
        f"🎵 موسیقی پس‌زمینه: {ON_OFF.get(int(s.get('music', 0)), '—')}\n"
        f"🔁 همگام‌سازی با ادیت پست: {ON_OFF.get(int(s.get('edit_updates', 1)), '—')}\n"
        f"📊 سقف روزانه: {limit_txt}\n"
        f"🚦 وضعیت: {enabled}\n\n"
        f"هر پست جدیدِ کانال، بلافاصله و به‌صورت خودکار به صدا تبدیل می‌شود."
    )


def kb_main(s: dict[str, Any]) -> dict[str, Any]:
    mode = MODE_LABELS.get(str(s.get("mode", "voice")), str(s.get("mode")))
    voice = VOICE_LABELS.get(str(s.get("voice_id", "auto")), str(s.get("voice_id")))
    rows = [
        [_btn(f"🎛️ خروجی: {mode}", "cfg:mode:open"), _btn(f"🗣️ {voice}", "cfg:voice:open")],
        [
            _btn(f"✂️ خلاصه: {'✅' if s.get('summarize') else '❌'}", "cfg:toggle:summarize"),
            _btn(f"🎵 موسیقی: {'✅' if s.get('music') else '❌'}", "cfg:toggle:music"),
        ],
        [
            _btn(f"🔁 ادیت پست: {'✅' if s.get('edit_updates') else '❌'}", "cfg:toggle:edit_updates"),
            _btn(f"🚦 {'✅ فعال' if s.get('enabled') else '❌ غیرفعال'}", "cfg:toggle:enabled"),
        ],
        [_btn("❌ بستن", "cfg:close")],
    ]
    return {"inline_keyboard": rows}


def kb_mode(s: dict[str, Any]) -> dict[str, Any]:
    current = s.get("mode", "voice")
    rows = [
        [_btn(("▶️ " if current == k else "") + label, f"cfg:mode:{k}")]
        for k, label in MODE_LABELS.items()
    ]
    rows.append([_btn("⬅️ بازگشت", "cfg:back")])
    return {"inline_keyboard": rows}


def kb_voice(s: dict[str, Any]) -> dict[str, Any]:
    current = s.get("voice_id", "auto")
    rows: list[list[dict[str, str]]] = []
    row: list[dict[str, str]] = []
    for key, label in VOICE_OPTIONS:
        row.append(_btn(("▶️ " if current == key else "") + label, f"cfg:voice:{key}"))
        if len(row) == 1:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_btn("⬅️ بازگشت", "cfg:back")])
    return {"inline_keyboard": rows}


def parse_callback(data: str) -> tuple[str, str] | None:
    """'cfg:mode:voice' → ('mode', 'voice')"""
    parts = (data or "").split(":")
    if len(parts) != 3 or parts[0] != "cfg":
        return None
    return parts[1], parts[2]
