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
    ("fa-dilara-slow", "فارسی — دیلرا (شمرده)"),
    ("fa-dilara-deep", "فارسی — دیلرا (صمیمی)"),
    ("fa-dilara-bright", "فارسی — دیلرا (پرانرژی)"),
    ("fa-farid", "فارسی — فرید (مذکر)"),
    ("fa-farid-slow", "فارسی — فرید (شمرده)"),
    ("fa-farid-deep", "فارسی — فرید (بم و رسمی)"),
    ("fa-amir", "فارسی — امیر (آفلاین، Piper)"),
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
        [_btn(
            "🗓 تبدیل: " + ("خلاصه‌ی پرسش" if s.get("convert_mode") == "digest" else "خودکار"),
            "cfg:conv:toggle",
        )],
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
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_btn("⬅️ بازگشت", "cfg:back")])
    return {"inline_keyboard": rows}


def parse_callback(data: str) -> tuple[str, str] | None:
    """'cfg:mode:voice' → ('mode', 'voice')   ·   'cfg:cmd:jobs' → ('cmd', 'jobs')"""
    parts = (data or "").split(":")
    if len(parts) != 3 or parts[0] != "cfg":
        return None
    return parts[1], parts[2]


# ─────────────────────────────────────────────────────────────
#  منوی استارت — سطوح دسترسی
# ─────────────────────────────────────────────────────────────

ROLE_BADGE = {
    "owner": "👑 مدیر ارشد",
    "admin": "🛡️ ادمین چت",
    "user": "👤 کاربر عادی",
}

_MANAGE_CMDS = [
    ("/settings", "پنل تنظیمات با دکمه‌های شیشه‌ای"),
    ("/jobs", "آخرین تبدیل‌ها (موفق / ناموفق)"),
    ("/stats", "آمار روزانه"),
    ("/status", "وضعیت و تنظیمات فعلی"),
    ("/mode voice|video|both", "نوع خروجی"),
    ("/voice auto|fa-dilara|fa-farid|…", "انتخاب صدا (۷ گزینه‌ی فارسی و انگلیسی)"),
    ("/summarize on|off", "خلاصه‌سازی متن‌های بلند"),
    ("/music on|off", "موسیقی پس‌زمینه"),
    ("/limit 0", "سقف روزانه (0 = نامحدود)"),
    ("/on · /off", "فعال / غیرفعال کردن ربات"),
]

_USER_CMDS = [
    ("/start", "شروع و همین منو"),
    ("/help", "نمایش دوباره‌ی منو"),
    ("/ping", "تست اتصال ربات"),
    ("/whoami", "آیدی تلگرام و سطح دسترسی شما"),
    ("/status", "وضعیت این گفتگو"),
]


def menu_text(role: str) -> str:
    badge = ROLE_BADGE.get(role, ROLE_BADGE["user"])
    lines = ["🎙️ *Voicify*", f"سطح دسترسی شما: {badge}", ""]

    if role in ("owner", "admin"):
        lines += ["دستورات مدیریتی:"]
        lines += [f"`{cmd}` — {desc}" for cmd, desc in _MANAGE_CMDS]
        if role == "owner":
            lines += [
                "",
                "👑 مدیر ارشد: در همه‌ی چت‌ها و در پیام خصوصی به همه‌چیز دسترسی دارید.",
            ]
        else:
            lines += ["", "🛡️ دسترسی شما به همین چت محدود است."]
        lines += ["", "در کانال کافیست `/settings` بزنید تا پنل دکمه‌دار باز شود."]
    else:
        lines += ["دستورات در دسترس شما:"]
        lines += [f"`{cmd}` — {desc}" for cmd, desc in _USER_CMDS]
        lines += [
            "",
            "🔒 تنظیمات، آمار و لاگ تبدیل‌ها فقط برای مدیر ربات است.",
            "اگر مدیر هستید، آیدی خود را با `/whoami` بگیرید و در",
            "Secret `ADMIN_IDS` مخزن گیت‌هاب ثبت کنید.",
        ]

    lines += ["", "دکمه‌های زیر سریع‌ترند 👇"]
    return "\n".join(lines)


def kb_menu(role: str) -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    if role in ("owner", "admin"):
        rows.append([
            _btn("⚙️ تنظیمات", "cfg:cmd:settings"),
            _btn("📊 آمار", "cfg:cmd:stats"),
        ])
        rows.append([
            _btn("📋 تبدیل‌ها", "cfg:cmd:jobs"),
            _btn("🩺 وضعیت", "cfg:cmd:status"),
        ])
    rows.append([
        _btn("🆔 آیدی من", "cfg:cmd:whoami"),
        _btn("❓ راهنما", "cfg:cmd:help"),
    ])
    if role in ("owner", "admin"):
        rows.append([_btn("🔄 به‌روزرسانی منو", "cfg:cmd:menu")])
    return {"inline_keyboard": rows}
