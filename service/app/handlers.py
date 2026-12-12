"""منطق اصلی: پردازش پست‌ها، دستورات ادمین و دکمه‌های شیشه‌ای."""

from __future__ import annotations

import shutil
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

from . import engines, llm, media, monitor, store, subtitles, textprep
from .config import CFG
from .settings_ui import (
    ROLE_BADGE,
    kb_main,
    kb_menu,
    kb_mode,
    kb_voice,
    menu_text,
    parse_callback,
    settings_text,
)
from .tg import Telegram, TelegramError

# کلاینت تلگرام در main تنظیم می‌شود
TG: Telegram | None = None

# کش ساده‌ی ادمین‌های کانال (۶۰ ثانیه)
_ADMINS_CACHE: dict[int, tuple[set[int], float]] = {}

HELP_TEXT = (
    "🎙️ *Voicify* — تبدیل خودکار پست‌های کانال به صدا\n\n"
    "کافیست ربات را به کانال اضافه کنید (با اختیار Post Messages)، "
    "از این پس هر پستی بگذارید بلافاصله به‌صورت خودکار صوتی می‌شود.\n\n"
    "دستورات:\n"
    "/settings — پنل تنظیمات با دکمه‌های شیشه‌ای\n"
    "/mode voice|video|both — نوع خروجی\n"
    "/voice auto|fa-dilara|fa-farid — انتخاب صدا (دیلرا، شمرده، صمیمی)\n"
    "/summarize on|off — خلاصه‌سازی متن‌های بلند\n"
    "/music on|off — موسیقی پس‌زمینه\n"
    "/limit 0 — سقف روزانه (0 = نامحدود)\n"
    "/status — آمار و وضعیت\n"
    "/whoami — نمایش آیدی تلگرام شما\n"
    "/on و /off — فعال/غیرفعال کردن ربات برای کانال"
)


def _tg() -> Telegram:
    if TG is None:
        raise RuntimeError("Telegram client تنظیم نشده است")
    return TG


def _last_lines(text: str, n: int) -> str:
    """چند خط آخر traceback — دقیقاً همان جایی که خطا افتاده است."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines[-n:])


async def _notify_owner(text: str) -> None:
    """فرستادن خطا به مالک ربات — تا لازم نباشد دنبال لاگ Actions بگردید."""
    try:
        ids = sorted(int(i) for i in CFG.admin_ids)
        if not ids:
            return
        await _tg().send_message(ids[0], text)
    except Exception as exc:  # noqa: BLE001
        print(f"[notify] اطلاع‌رسانی به مالک ناموفق: {exc}")


def _onoff(value: str) -> int | None:
    v = value.strip().lower()
    if v in {"on", "1", "yes", "روشن", "فعال"}:
        return 1
    if v in {"off", "0", "no", "خاموش", "غیرفعال"}:
        return 0
    return None


# ─────────────────────────────────────────────────────────────
#  کنترل دسترسی — سه سطح
#
#   سطح ۱ — مالک (ADMIN_IDS) : همه‌جا و همه‌چیز؛ پنل در پیام خصوصی
#   سطح ۲ — ادمین چت        : تنظیمات همان کانال/گروه
#   سطح ۳ — کاربر عادی      : فقط /start /help /ping /status /whoami
# ─────────────────────────────────────────────────────────────

# دستوراتی که تغییر ایجاد می‌کنند → سطح ۱ یا ۲
RESTRICTED_CMDS = {
    "settings", "mode", "voice", "summarize", "music",
    "translate", "on", "off", "limit", "jobs", "stats",
}

USER_HELP_TEXT = (
    "🎙️ *Voicify* — تبدیل خودکار پست‌های کانال به صدا و ویدیو\n\n"
    "⚠️ شما دسترسی محدودی دارید.\n\n"
    "دستورات در دسترس:\n"
    "/start — شروع\n"
    "/help — همین راهنما\n"
    "/ping — تست اتصال\n"
    "/status — وضعیت\n"
    "/whoami — نمایش آیدی تلگرام شما\n"
    "/mystats — آمار و سهمیه‌ی باقی‌مانده‌ی امروز شما\n\n"
    "⚙️ تنظیمات و پنل مدیریت فقط برای مدیر ربات در دسترس است."
)

DENY_TEXT = (
    "🔒 *دسترسی محدود*\n\n"
    "این بخش فقط برای مدیر ربات یا ادمین‌های همین چت است.\n"
    "دستورات مجاز برای شما: `/help` · `/ping` · `/status` · `/whoami`"
)


def _sender(payload: dict) -> int:
    """آیدی کاربر فرستنده (۰ = نامشخص)."""
    f = payload.get("from") or {}
    try:
        return int(f.get("id") or 0)
    except (TypeError, ValueError):
        return 0


# ── دامنه‌ی تنظیمات ─────────────────────────────────────────
# تنظیماتِ «پیام خصوصی» = تنظیمات سراسری (ردیف 0) → پیش‌فرضِ همه‌ی
# کانال‌ها و همه‌ی کاربران. کانال/گروه می‌تواند روی آن سری بسازد.
GLOBAL_CHAT_ID = 0


def _settings_target(chat: dict) -> int:
    return GLOBAL_CHAT_ID if str(chat.get("type") or "") == "private" else int(chat.get("id") or 0)


async def _role(chat: dict, payload: dict) -> str:
    """سطح دسترسی فرستنده: owner (مالک) | admin (ادمین چت) | user (کاربر عادی)"""
    sender = _sender(payload)

    # سطح ۱ — مالک ربات: همیشه و همه‌جا
    if sender and sender in CFG.admin_ids:
        return "owner"

    ctype = str(chat.get("type") or "")

    # سطح ۳ — در پیام خصوصی، فقط مالک (بالاتر بررسی شد)
    if ctype == "private":
        return "user"

    # سطح ۲ — ادمین‌های همان کانال/گروه
    chat_id = int(chat.get("id") or 0)
    admins = await _admins(chat_id, ctype)
    if not admins:
        # لیست ادمین‌ها در دسترس نبود (ربات ادمین نیست) → ایمن: رد می‌کنیم
        return "user"
    # پستِ خودِ کانال (ادمین ناشناس / ارسال از سوی کانال)
    if sender and (sender in admins or sender == chat_id):
        return "admin"
    return "user"


async def _can_manage(chat: dict, payload: dict) -> bool:
    """آیا فرستنده اجازه‌ی تغییر/دیدن تنظیمات این چت را دارد؟"""
    return await _role(chat, payload) in {"owner", "admin"}


# ─────────────────────────────────────────────────────────────
# پست کانال → صدا (ویدیو)
# ─────────────────────────────────────────────────────────────


_VOICE_NAMES = {
    "fa-IR-DilaraNeural": "دیلرا",
    "fa-IR-FaridNeural": "فرید",
    "en-US-JennyNeural": "Jenny",
    "en-US-AriaNeural": "Aria",
    "en-US-GuyNeural": "Guy",
}


def _na(value: Any) -> str:
    """مقدار ناموجود (مثلاً آمار محلی در حالت تولید) → «—»."""
    return "—" if value is None else str(value)


async def _send_dialogue(chat_id, segments, mode, workdir: Path, reply_to, link) -> None:
    """هر گوینده یک صدای ثابت دارد؛ بخش‌ها پشت‌سرهم خوانده و یک فایل می‌شوند."""
    lang = "fa" if any(textprep.detect_lang(t) == "fa" for _, t in segments) else "en"
    pool = ["fa-farid", "fa-dilara"] if lang == "fa" else ["en-guy", "en-aria"]
    order: list[str] = []
    for who, _ in segments:
        if who not in order:
            order.append(who)
    voice_of = {who: pool[i % len(pool)] for i, who in enumerate(order)}

    parts: list[Path] = []
    for i, (who, seg) in enumerate(segments, start=1):
        prepared = textprep.prepare(seg, voice_of[who])
        if not prepared.text.strip():
            continue
        seg_dir = workdir / f"seg_{i}"
        seg_dir.mkdir(parents=True, exist_ok=True)
        synth = await engines.synthesize(prepared.text, voice_of[who], prepared.lang, seg_dir)
        parts.append(synth.path)
    if not parts:
        return

    combined = await media.concat_audio(parts, workdir / "dialog.mp3")
    voice_path = await media.to_voice(combined, workdir / "dialog.ogg")
    caption = "🎭 گفتگو: " + " · ".join(order)
    if link:
        caption += f"\n{link}"
    if mode in ("voice", "both"):
        await _tg().send_voice(chat_id, voice_path, caption=caption, reply_to=reply_to)
    if mode in ("video", "both"):
        full = "\n".join(f"{who}: {seg}" for who, seg in segments)
        poster = media.render_poster(full, workdir / "dialog_poster.png", lang, None)
        video = await media.make_video(poster, voice_path, workdir / "dialog.mp4")
        await _tg().send_video(chat_id, video, caption=caption, reply_to=reply_to)


async def send_post_audio(chat_id, reply_to, text: str, settings: dict, opts: dict) -> None:
    """پست ذخیره‌شده را (با هشتگ‌های همان پست) صوتی/ویدیویی و ریپلای به خود پست می‌فرستد."""
    mode = str(opts.get("mode") or settings.get("mode", "voice"))
    voice_id = str(opts.get("voice_id") or settings.get("voice_id", "auto"))
    prepared = textprep.prepare(text, voice_id)
    if not prepared.text.strip():
        return
    link = textprep.post_link({"username": settings.get("username")}, reply_to)
    if mode in ("video", "both"):
        media.set_brand_avatar(await _tg().channel_avatar(chat_id))
    workdir = Path(tempfile.mkdtemp(prefix="job_", dir=str(CFG.data_dir / "work")))
    try:
        for i, chunk in enumerate(textprep.split_long(prepared.text, CFG.voice_max_chars), start=1):
            synth = await engines.synthesize(chunk, voice_id, prepared.lang, workdir)
            ogg = await media.to_voice(synth.path, workdir / f"post_{i}.ogg")
            part = f" ({i})" if i > 1 else ""
            if mode in ("voice", "both"):
                cap = "🎙️ صوتی شد" + part + (f"\n{link}" if link else "")
                await _tg().send_voice(chat_id, ogg, caption=cap, reply_to=reply_to)
            if mode in ("video", "both"):
                poster = media.render_poster(chunk[: CFG.max_chars], workdir / f"poster_{i}.png", prepared.lang, None)
                video = await media.make_video(poster, ogg, workdir / f"post_{i}.mp4")
                await _tg().send_video(chat_id, video, caption=("🎬 ویدیو" + part + (f"\n{link}" if link else "")), reply_to=reply_to)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


async def _send_listen(chat_id, reply_to, text: str, settings: dict) -> None:
    """صدای یک پیام به درخواست کاربر (دکمه‌ی 🔊 بشنو)."""
    voice_id = str(settings.get("voice_id", "auto"))
    prepared = textprep.prepare(text, voice_id)
    if not prepared.text.strip():
        return
    workdir = Path(tempfile.mkdtemp(prefix="job_", dir=str(CFG.data_dir / "work")))
    try:
        synth = await engines.synthesize(prepared.text[: CFG.voice_max_chars], voice_id, prepared.lang, workdir)
        ogg = await media.to_voice(synth.path, workdir / "listen.ogg")
        await _tg().send_voice(chat_id, ogg, caption="🎙️ صوتی شد", reply_to=reply_to)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


async def _send_transcript(chat_id, text: str, synth, workdir: Path, i: int, reply_to) -> None:
    """متن پست و (اگر زمان‌بندی کلمه‌ها باشد) زیرنویس SRT را به‌صورت فایل می‌فرستد."""
    txt = workdir / f"post_{i}.txt"
    txt.write_text(text, encoding="utf-8")
    await _tg().send_document(chat_id, txt, caption="📝 متن پست", reply_to=reply_to)
    if synth.words:
        srt = workdir / f"post_{i}.srt"
        srt.write_text(subtitles.to_srt(synth.words), encoding="utf-8")
        await _tg().send_document(chat_id, srt, caption="🎞 زیرنویس SRT", reply_to=reply_to)


async def _voice_info(voice: str, media_path) -> str:
    """خط کوتاه «گوینده · مدت» برای کپشن ویدیو/ویس."""
    name = _VOICE_NAMES.get(voice, voice or "")
    secs = int(round(await media.duration(media_path)))
    parts = []
    if name:
        parts.append(f"🗣️ {name}")
    if secs:
        parts.append(f"⏱ {secs // 60}:{secs % 60:02d}")
    return " · ".join(parts)


async def handle_setup(payload: dict[str, Any]) -> None:
    """وقتی ربات به کانال اضافه یا ادمین می‌شود: چک‌لیست دسترسی‌ها را برای مالک می‌فرستد."""
    chat = payload.get("chat") or {}
    owner = _sender(payload)
    chat_id = int(chat.get("id") or 0)
    if not owner or not chat_id:
        return
    me = await _tg().me()
    m = await _tg().member(chat_id, int(me.get("id") or 0))
    title = chat.get("title") or str(chat_id)
    lines = [f"🎙️ Voicify در «{title}» فعال شد.", ""]
    if m.get("status") != "administrator":
        lines.append("❌ ربات هنوز ادمین نیست. آن را ادمین کنید تا پست‌ها را بخواند.")
    else:
        checks = [
            ("can_post_messages", "ارسال پست (برای خروجی صوتی/ویدیو)"),
            ("can_edit_messages", "ویرایش پست (وقتی پست ویرایش می‌شود)"),
            ("can_delete_messages", "حذف پیام‌های قبلی ربات (پاک‌سازی)"),
        ]
        for key, label in checks:
            lines.append(("✅ " if m.get(key) else "⚠️ ") + label)
    lines += [
        "",
        "تنظیمات: /settings (در همین گفتگو یا در خود کانال)",
        "هشتگ‌های کنترلی هر پست: #بی‌صدا · #ویدیو · #فریدبم · #متن",
        "حریم خصوصی: /privacy",
    ]
    try:
        await _tg().send_message(owner, "\n".join(lines))
    except Exception as exc:  # noqa: BLE001 — اگر مالک هنوز ربات را در خصوصی استارت نکرده باشد
        print(f"[setup] پیام راه‌اندازی به {owner} نرسید: {exc}")


async def alt_text_for(text: str, photo_id: Any) -> str:
    """اگر پست عکس دارد، توضیح کوتاه آن (Gemini) را به ابتدای متن اضافه می‌کند.

    بدون کلید GEMINI_API_KEY یا در خطا، متن اصلی برگردانده می‌شود.
    """
    if not photo_id or not text.strip() or not CFG.gemini_api_key:
        return text
    raw = await _tg().download(str(photo_id))
    if not raw:
        return text
    lang_hint = "fa" if textprep.detect_lang(text) == "fa" else "en"
    desc = await llm.describe_image(raw, lang_hint)
    if not desc:
        return text
    label = "توضیح تصویر: " if lang_hint == "fa" else "Image: "
    return f"{label}{desc}\n{text}"


async def handle_post(payload: dict[str, Any]) -> None:
    chat = payload.get("chat") or {}
    chat_id = int(chat.get("id", 0))
    message_id = payload.get("message_id")
    text = payload.get("text") or ""

    # دستور ربات؟
    if textprep.looks_like_command(text):
        return await handle_command(payload)

    # هشتگ‌های کنترلی (#بی‌صدا، #ویدیو، #فریدبم، #متن …) و لیست سیاه
    text, directives = textprep.parse_directives(text)
    if directives.get("skip"):
        print(f"[directive] پست {message_id} با #بی‌صدا رد شد")
        return
    banned = set(await store.get_kv("banned", []) or [])
    if chat_id in banned:
        print(f"[ban] چت مسدود {chat_id} نادیده گرفته شد")
        return

    settings = payload.get("settings") or await store.get_settings(
        _settings_target(chat), chat
    )
    if not settings.get("enabled", 1):
        return
    if payload.get("edit") and not settings.get("edit_updates", 1):
        return
    # هشتگ‌ها فقط برای همین پست اعمال می‌شوند (تنظیم کانال تغییر نمی‌کند)
    settings = {**settings, **{k: v for k, v in directives.items() if k in ("mode", "voice_id")}}

    # حالت «خلاصه‌ی پرسش»: پست جمع می‌شود و مالک هر چند ساعت انتخاب می‌کند
    if settings.get("convert_mode") == "digest":
        if payload.get("edit") or not text.strip():
            return
        from . import digest

        opts = {k: v for k, v in directives.items() if k in ("mode", "voice_id", "dialog", "translate")}
        # شناسه‌ی عکس را نگه می‌داریم تا توضیح تصویر موقع تبدیل ساخته شود
        if payload.get("photo_file_id") and not directives.get("no_alt"):
            opts["photo_file_id"] = str(payload["photo_file_id"])
        await digest.enqueue(chat_id, int(message_id or 0), text, opts)
        return

    # #بشنو: به‌جای ساختن صدا، متن با دکمه‌ی «🔊 بشنو» فرستاده می‌شود (صدا فقط بر درخواست)
    if directives.get("listen") and text.strip():
        await _tg().send_message(
            chat_id,
            text.strip()[:3900],
            reply_to=message_id,
            reply_markup={"inline_keyboard": [[{"text": "🔊 بشنو", "callback_data": "listen"}]]},
        )
        return

    # توضیح تصویر برای نابینایان: اگر پست عکس دارد، در ابتدای متن توصیف می‌شود (#بدون‌توضیح برای خاموش‌کردن)
    if not directives.get("no_alt"):
        text = await alt_text_for(text, payload.get("photo_file_id"))

    # #انگلیسی / #ترجمه: ترجمه با Gemini (رایگان)؛ اگر نشد، متن اصلی خوانده می‌شود
    if directives.get("translate"):
        translated = await llm.translate(text, "English")
        if translated:
            text = translated
            if "voice_id" not in directives:
                settings = {**settings, "voice_id": "en-aria"}
        else:
            print(f"[translate] ترجمه‌ی پست {message_id} انجام نشد؛ متن اصلی خوانده می‌شود")

    # ── کنترل دسترسی در پیام خصوصی (غیر از دستورات) ──
    # کاربر عادی فقط وقتی اجازه‌ی تبدیل متن به صدا را دارد که GUEST_TTS روشن باشد.
    is_private = str(chat.get("type") or "") == "private"
    if is_private:
        sender = _sender(payload)
        guest_on = bool((await store.get_kv("guest_tts", CFG.guest_tts)))
        if sender not in CFG.admin_ids and not guest_on:
            print(f"[access] پیام خصوصی کاربر غیرمجاز {sender} نادیده گرفته شد")
            await _tg().send_message(
                chat_id,
                "🔒 تبدیل متن در پیام خصوصی فعلاً برای همه غیرفعال است.",
                reply_to=message_id,
            )
            return

    prepared = textprep.prepare(text, str(settings.get("voice_id", "auto")))
    if not prepared.text.strip():
        return

    # ── نوع خروجی + سقف طول هر قطعه ─────────────────────────
    # ❌ قبلاً سقف ۱۴۰۰ نویسه برای همه‌ی حالت‌ها بود و یک پست بلند
    #    (مثلاً ۸۰۰۰ نویسه) به ۶ ویس تقسیم می‌شد.
    # ✅ حالا حالت «صدا» سقف جداگانه و بزرگ‌تری دارد؛ ویدیو چون
    #    رندر سنگینی دارد همان سقف کوتاه را نگه می‌دارد.
    mode = str(settings.get("mode", "voice"))
    limit = CFG.voice_max_chars if mode == "voice" else CFG.max_chars

    # ── سهمیه‌ها ──
    # کانال: سقف روزانه‌ی همان کانال (تنظیمات کانال).
    # پیام خصوصی: سقف هر کاربر (پنل ادمین یا USER_DAILY_LIMIT، وگرنه سقف سراسری تنظیمات).
    # همیشه: سقف کل سرویس (پنل ادمین یا GLOBAL_DAILY_CAP).
    if is_private:
        user_limit = int((await store.get_kv("user_daily_limit", CFG.user_daily_limit)) or 0) or int(
            settings.get("daily_limit", 0) or 0
        )
    else:
        user_limit = int(settings.get("daily_limit", 0) or 0)
    global_cap = int((await store.get_kv("global_daily_cap", CFG.global_daily_cap)) or 0)

    hit = await store.reserve([(chat_id, user_limit), (store.GLOBAL_KEY, global_cap)])
    if hit is not None:
        print(f"[quota] سهمیه‌ی {'کاربر/کانال' if hit == 0 else 'کل سرویس'} برای {chat_id} پر است — رد شد")
        if is_private:
            text_msg = (
                "⛔ سقف روزانه‌ی شما تمام شده است. فردا دوباره امتحان کنید. (/mystats)"
                if hit == 0
                else "⛔ ظرفیت امروز سرویس تمام شده است. فردا دوباره امتحان کنید."
            )
            await _tg().send_message(chat_id, text_msg, reply_to=message_id)
        return

    job_id = store.start_job(chat_id, message_id, len(text), mode)
    t0 = time.time()
    engine_name: str | None = None
    voice_file_id: str | None = None
    video_file_id: str | None = None

    workdir = Path(tempfile.mkdtemp(prefix="job_", dir=str(CFG.data_dir / "work")))
    try:
        # ── خلاصه‌سازی اختیاری → هدف: «یک» ویس، نه چند ویس کوتاه ──
        # فقط وقتی معنا دارد که متن از سقف یک قطعه بزرگ‌تر باشد.
        summarized = False
        if settings.get("summarize") and len(prepared.text) > limit:
            summary = await llm.maybe_summarize(prepared.text, prepared.lang)
            if not summary:
                # کلید LLM نیست یا خلاصه‌سازی شکست خورد → چکیده‌ی محلی،
                # تا پست بلند به اندازه‌ی یک ویس کوتاه شود.
                summary = textprep.condense(
                    prepared.text, budget=max(400, int(limit * 0.72))
                )
                print(f"[llm] چکیده‌ی محلی ساخته شد ({len(summary)} نویسه)")
            if summary:
                prepared = textprep.Prepared(text=summary, lang=prepared.lang)
                summarized = True

        # ── تقسیم پست بلند (فقط اگر از سقف گذشته باشد) ──
        chunks = textprep.split_long(prepared.text, limit)
        voice = engines.resolve_voice(str(settings.get("voice_id", "auto")), prepared.lang)
        link = textprep.post_link(chat, message_id)

        # #گفتگو: هر گوینده (نام: متن) صدای جدا می‌گیرد
        segments = textprep.split_dialog(text) if directives.get("dialog") else []
        if segments:
            await _send_dialogue(chat_id, segments, mode, workdir, message_id, link)
            store.finish_job(job_id, status="done", engine="edge", seconds=round(time.time() - t0, 2))
            return

        # ── ادیت پست: حذف خروجی‌های قبلی ──
        if payload.get("edit"):
            for old_id in store.get_render(chat_id, message_id):
                await _tg().delete_message(chat_id, old_id)

        sent_ids: list[int] = []
        want_video = mode in ("video", "both")
        style = str(settings.get("video_style") or CFG.video_style or "karaoke").lower()
        karaoke = want_video and style == "karaoke"

        if want_video:
            # آواتار کانال یک‌بار برای کل این پست گرفته می‌شود (برندسازی ویدیو)
            media.set_brand_avatar(await _tg().channel_avatar(chat_id))

        for i, chunk in enumerate(chunks, start=1):
            # برای ویدیوی متحرک، زمان شروع هر کلمه را هم می‌گیریم
            synth = (
                await engines.synthesize_timed(chunk, voice, prepared.lang, workdir)
                if karaoke
                else await engines.synthesize(chunk, voice, prepared.lang, workdir)
            )
            engine_name = synth.engine

            music = media.pick_music() if settings.get("music") else None
            voice_path = await media.to_voice(
                synth.path, workdir / f"voice_{i}.ogg", music=music
            )

            part = f" ({i}/{len(chunks)})" if len(chunks) > 1 else ""
            if summarized:
                part += " ✂️"

            if mode in ("voice", "both"):
                caption = f"🎙️ صوتی شد{part}"
                if link:
                    caption += f"\n{link}"
                res = await _tg().send_voice(
                    chat_id, voice_path, caption=caption, reply_to=message_id
                )
                sent_ids.append(res["message_id"])
                voice_file_id = res.get("voice", {}).get("file_id")

            if want_video:
                if karaoke and synth.words:
                    video_path = await media.make_karaoke_video(
                        chunk,
                        voice_path,
                        workdir / f"video_{i}.mp4",
                        lang=prepared.lang,
                        title=chat.get("title"),
                        words=synth.words,
                    )
                else:
                    poster = media.render_poster(
                        chunk, workdir / f"poster_{i}.png", prepared.lang, chat.get("title")
                    )
                    video_path = await media.make_video(
                        poster, voice_path, workdir / f"video_{i}.mp4"
                    )
                caption = chunk[:900]
                info = await _voice_info(synth.voice, video_path)
                if info:
                    caption = f"{info}\n{caption}"[:1000]
                if len(chunks) > 1:
                    caption = f"قسمت {i}/{len(chunks)}\n{caption}"
                if link:
                    caption += f"\n{link}"
                res = await _tg().send_video(
                    chat_id, video_path, caption=caption, reply_to=message_id
                )
                sent_ids.append(res["message_id"])
                video_file_id = res.get("video", {}).get("file_id")

            if directives.get("export"):
                await _send_transcript(chat_id, chunk, synth, workdir, i, message_id)

        if sent_ids:
            store.save_render(chat_id, int(message_id or 0), sent_ids)

        elapsed = round(time.time() - t0, 2)
        store.finish_job(
            job_id,
            status="done",
            engine=engine_name,
            seconds=elapsed,
            voice_file_id=voice_file_id,
            video_file_id=video_file_id,
        )
        await store.report_job(
            {
                "id": job_id,
                "chat_id": chat_id,
                "message_id": message_id,
                "status": "done",
                "engine": engine_name,
                "mode": str(settings.get("mode")),
                "chars": len(text),
                "seconds": elapsed,
                "voice_file_id": voice_file_id,
                "video_file_id": video_file_id,
            }
        )
        print(f"[post] ✅ کانال {chat_id} پست {message_id} → {engine_name} در {elapsed}s")

    except Exception as exc:  # noqa: BLE001
        elapsed = round(time.time() - t0, 2)
        store.finish_job(job_id, status="failed", engine=engine_name, seconds=elapsed, error=str(exc))
        await store.report_job(
            {
                "id": job_id,
                "chat_id": chat_id,
                "message_id": message_id,
                "status": "failed",
                "engine": engine_name,
                "chars": len(text),
                "seconds": elapsed,
                "error": str(exc)[:500],
            }
        )
        print(f"[post] ❌ شکست کانال {chat_id} پست {message_id}: {exc}")
        # به مالک اطلاع بده تا لازم نباشد دنبال خطا در Actions بگردد
        # (مخصوصاً برای حالت ویدیو که اگر رندر شکست بخورد، چیزی ارسال نمی‌شود)
        tb = "".join(traceback.format_exception(exc)).strip()
        tb = _last_lines(tb, 6)
        await _notify_owner(
            f"❌ تبدیل پست ناموفق شد\n"
            f"کانال: {chat_id} · پست: {message_id} · حالت: {mode}\n"
            f"خطا: {type(exc).__name__}: {str(exc)[:400]}\n\n"
            f"محل خطا:\n{tb[:900]}"
        )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# ─────────────────────────────────────────────────────────────
# دستورات ادمین
# ─────────────────────────────────────────────────────────────

async def handle_command(payload: dict[str, Any]) -> None:
    chat = payload.get("chat") or {}
    chat_id = int(chat.get("id", 0))
    raw = (payload.get("text") or "").strip()
    parts = raw.split(maxsplit=1)
    command = parts[0].lstrip("/").split("@")[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    settings = payload.get("settings") or await store.get_settings(
        _settings_target(chat), chat
    )
    reply_to = payload.get("message_id") if chat.get("type") == "private" else None

    # ── سطح دسترسی ──
    sender = _sender(payload)
    role = await _role(chat, payload)

    if command in RESTRICTED_CMDS and role == "user":
        await _tg().send_message(chat_id, DENY_TEXT, parse_mode="Markdown", reply_to=reply_to)
        return

    # ── منوی اصلی (استارت / راهنما) ──
    if command in {"start", "help", "menu"}:
        await _tg().send_message(
            chat_id,
            menu_text(role),
            parse_mode="Markdown",
            reply_markup=kb_menu(role),
            reply_to=reply_to,
        )
        return

    if command == "ping":
        await _tg().send_message(chat_id, "pong 🏓", reply_to=reply_to)
        return

    if command == "whoami":
        await _tg().send_message(
            chat_id,
            f"آیدی تلگرام شما: `{sender}`\n"
            f"سطح دسترسی: {ROLE_BADGE.get(role, role)}\n"
            f"چت: `{chat_id}` ({chat.get('type') or '—'})",
            parse_mode="Markdown",
            reply_to=reply_to,
        )
        return

    # ── مانیتورینگ ──
    if command == "privacy":
        await _tg().send_message(
            chat_id,
            "🔐 حریم خصوصی Voicify\n\n"
            "• متن پست‌ها ذخیره نمی‌شود؛ فقط زمان پردازش، تعداد نویسه و شناسه‌ی فایل ارسالی در آمار ثبت می‌شود.\n"
            "• در حالت «خلاصه‌ی پرسش» متن پست‌های منتظر حداکثر ۳ ساعت نگه داشته می‌شود و بعد پاک می‌شود.\n"
            "• فایل‌های صوتی و ویدیویی فقط برای ارسال ساخته می‌شوند و بعد از پردازش پاک می‌شوند.\n"
            "• برای کنترل هر پست از هشتگ‌ها استفاده کنید: #بی‌صدا · #ویدیو · #متن",
            reply_to=reply_to,
        )
        return

    if command == "mystats":
        s = await store.fetch_stats(chat_id)
        used_today = await store.used_today(chat_id)
        limit = int((await store.get_kv("user_daily_limit", CFG.user_daily_limit)) or 0) or int(
            settings.get("daily_limit", 0) or 0
        )
        totals = (s.get("totals") or {}) if s.get("ok", True) else {}
        left = "نامحدود" if not limit else str(max(limit - used_today, 0))
        await _tg().send_message(
            chat_id,
            f"📊 آمار شما\n"
            f"امروز: {used_today} تبدیل\n"
            f"باقی‌مانده‌ی امروز: {left}\n"
            f"کل موفق: {totals.get('done', 0)} · ناموفق: {totals.get('failed', 0)}\n"
            f"🔊 دفعات «بشنو»: {await store.listen_count(chat_id)}",
            reply_to=reply_to,
        )
        return

    if command == "admin":
        if role != "owner":
            await _tg().send_message(chat_id, DENY_TEXT, parse_mode="Markdown", reply_to=reply_to)
            return
        sub_parts = arg.split(maxsplit=1)
        sub = sub_parts[0].lower() if sub_parts else ""
        val = sub_parts[1].strip().lower() if len(sub_parts) > 1 else ""
        note = ""
        if sub == "guest" and val in {"on", "off"}:
            await store.set_kv("guest_tts", val == "on")
            note = f"✅ پیام خصوصی برای همه: {'روشن' if val == 'on' else 'خاموش'}\n\n"
        elif sub == "cap" and val.isdigit():
            await store.set_kv("global_daily_cap", int(val))
            note = f"✅ سقف کل سرویس روزانه: {val} (۰ = نامحدود)\n\n"
        elif sub == "userlimit" and val.isdigit():
            await store.set_kv("user_daily_limit", int(val))
            note = f"✅ سقف روزانه‌ی هر کاربر: {val} (۰ = نامحدود)\n\n"
        elif sub in {"ban", "unban"} and val.lstrip("-").isdigit():
            banned = set(await store.get_kv("banned", []) or [])
            if sub == "ban":
                banned.add(int(val))
            else:
                banned.discard(int(val))
            await store.set_kv("banned", sorted(banned))
            note = f"✅ {'مسدود' if sub == 'ban' else 'آزاد'} شد: {val}\n\n"
        elif sub:
            note = "دستور نامعتبر. نمونه: /admin guest off · /admin cap 500 · /admin userlimit 20\n\n"

        ov = await store.admin_overview()
        guest = bool((await store.get_kv("guest_tts", CFG.guest_tts)))
        gcap = int((await store.get_kv("global_daily_cap", CFG.global_daily_cap)) or 0)
        ulim = int((await store.get_kv("user_daily_limit", CFG.user_daily_limit)) or 0)
        text_out = (
            note
            + "👑 پنل مدیریت Voicify\n\n"
            + f"پیام خصوصی برای همه: {'روشن' if guest else 'خاموش'}\n"
            + f"سقف کل سرویس: {gcap or 'نامحدود'} · امروز: {ov['global_today']}\n"
            + f"سقف هر کاربر: {ulim or 'نامحدود'} · کاربران امروز: {_na(ov['users_today'])}\n"
            + f"کانال‌ها: {_na(ov['channels'])}\n"
            + f"کل تبدیل‌ها: {_na(ov['jobs_total'])} · ناموفق: {_na(ov['jobs_failed'])}\n\n"
            + "فرمان‌ها:\n"
            + "`/admin guest on|off`\n"
            + "`/admin cap 500` (۰ = بی‌سقف)\n"
            + "`/admin userlimit 20` (۰ = بی‌سقف)\n"
            + "`/admin ban <id>` · `/admin unban <id>`"
        )
        await _tg().send_message(chat_id, text_out, parse_mode="Markdown", reply_to=reply_to)
        return

    if command == "jobs":
        await _tg().send_message(
            chat_id,
            await monitor.jobs_text(chat_id, str(chat.get("title") or "")),
            reply_to=reply_to,
        )
        return

    if command == "stats":
        days = 14
        if arg.isdigit() and 1 <= int(arg) <= 90:
            days = int(arg)
        await _tg().send_message(
            chat_id,
            await monitor.stats_text(chat_id, days, str(chat.get("title") or "")),
            reply_to=reply_to,
        )
        return

    if command == "settings":
        await _tg().send_message(
            chat_id,
            settings_text(settings, chat.get("title")),
            reply_markup=kb_main(settings),
            reply_to=reply_to,
        )
        return

    if command == "mode":
        if arg not in {"voice", "video", "both"}:
            await _tg().send_message(
                chat_id, "فرمت: /mode voice یا /mode video یا /mode both", reply_to=reply_to
            )
            return
        await store.put_settings(_settings_target(chat), {"mode": arg}, meta=_meta(chat, payload))
        await _tg().send_message(chat_id, f"✅ نوع خروجی: {arg}", reply_to=reply_to)
        return

    if command == "voice":
        valid = {"auto", *engines.VOICE_MAP.keys()}
        if arg.lower() not in valid:
            await _tg().send_message(
                chat_id,
                "فرمت: /voice " + "|".join(sorted(valid)),
                reply_to=reply_to,
            )
            return
        await store.put_settings(_settings_target(chat), {"voice_id": arg.lower()}, meta=_meta(chat, payload))
        await _tg().send_message(chat_id, f"✅ صدا: {arg}", reply_to=reply_to)
        return

    if command in {"summarize", "music", "translate"}:
        value = _onoff(arg)
        if value is None:
            await _tg().send_message(chat_id, f"فرمت: /{command} on یا /{command} off", reply_to=reply_to)
            return
        await store.put_settings(_settings_target(chat), {command: value}, meta=_meta(chat, payload))
        await _tg().send_message(chat_id, f"✅ {command}: {'روشن' if value else 'خاموش'}", reply_to=reply_to)
        return

    if command in {"on", "off"}:
        value = 1 if command == "on" else 0
        await store.put_settings(_settings_target(chat), {"enabled": value}, meta=_meta(chat, payload))
        await _tg().send_message(
            chat_id,
            "✅ ربات برای این کانال فعال شد — هر پست جدید صوتی می‌شود."
            if value
            else "⏸ ربات برای این کانال غیرفعال شد.",
            reply_to=reply_to,
        )
        return

    if command == "limit":
        if not arg.isdigit():
            await _tg().send_message(chat_id, "فرمت: /limit 30   (0 = نامحدود)", reply_to=reply_to)
            return
        await store.put_settings(_settings_target(chat), {"daily_limit": int(arg)}, meta=_meta(chat, payload))
        await _tg().send_message(chat_id, f"✅ سقف روزانه: {arg}", reply_to=reply_to)
        return

    if command == "status":
        await _tg().send_message(
            chat_id,
            await monitor.status_text(chat_id, settings, str(chat.get("title") or "")),
            reply_to=reply_to,
        )
        return

    await _tg().send_message(chat_id, HELP_TEXT, reply_to=reply_to)


def _meta(chat: dict, payload: dict) -> dict:
    meta = {"username": chat.get("username"), "title": chat.get("title")}
    sender = payload.get("from") or {}
    if sender.get("id"):
        meta["added_by"] = sender["id"]
    return meta


# ─────────────────────────────────────────────────────────────
# دکمه‌های شیشه‌ای
# ─────────────────────────────────────────────────────────────

async def _admins(chat_id: int, chat_type: str) -> set[int]:
    if chat_type == "private":
        return set()
    now = time.time()
    cached = _ADMINS_CACHE.get(chat_id)
    if cached and now - cached[1] < 60:
        return cached[0]
    admins = await _tg().chat_admins(chat_id)
    _ADMINS_CACHE[chat_id] = (admins, now)
    return admins


async def handle_callback(payload: dict[str, Any]) -> None:
    data = payload.get("data") or ""
    cb_id = payload.get("callback_id") or ""
    chat = payload.get("chat") or {}
    chat_id = int(chat.get("id", 0))
    message_id = payload.get("message_id")
    sender = (payload.get("from") or {}).get("id")

    if data.startswith("dg:"):
        from . import digest

        await digest.on_callback(payload)
        return

    if data == "listen" and message_id:
        await _tg().answer_callback(cb_id, "🔊 در حال ساخت صدا…")
        listen_settings = payload.get("settings") or await store.get_settings(_settings_target(chat), chat)
        await store.bump_listen(chat_id)
        await _send_listen(chat_id, int(message_id), payload.get("text") or "", listen_settings)
        return

    parsed = parse_callback(data)
    if not parsed or not message_id:
        await _tg().answer_callback(cb_id)
        return

    section, value = parsed
    settings = payload.get("settings") or await store.get_settings(
        _settings_target(chat), chat
    )

    # ── دکمه‌های منو: سطح دسترسی را خودِ دستورِ مربوطه چک می‌کند ──
    if section == "cmd":
        if value == "menu":
            role = await _role(chat, payload)
            await _tg().answer_callback(cb_id)
            await _edit(
                chat_id, int(message_id), settings, chat, kb_menu(role),
                text=menu_text(role),
            )
            return
        await _tg().answer_callback(cb_id)
        await handle_command({**payload, "text": f"/{value}"})
        return

    # فقط مدیر (مالک ربات یا ادمین چت) می‌تواند تنظیمات را عوض کند
    if not await _can_manage(chat, payload):
        await _tg().answer_callback(cb_id, "🔒 فقط مدیر ربات می‌تواند تنظیمات را تغییر دهد.", alert=True)
        return

    if section == "conv":
        new_mode = "auto" if settings.get("convert_mode") == "digest" else "digest"
        settings = await store.put_settings(_settings_target(chat), {"convert_mode": new_mode}, meta=_meta(chat, payload))
        await _tg().answer_callback(cb_id, "حالت: " + ("خلاصه‌ی پرسش" if new_mode == "digest" else "خودکار"))
        await _edit(chat_id, int(message_id), settings, chat, kb_main(settings))
        return

    if section == "close":
        await _tg().answer_callback(cb_id)
        try:
            await _tg().edit_message_text(chat_id, int(message_id), "✅ تنظیمات بسته شد.")
        except TelegramError:
            pass
        return

    if section == "back":
        await _tg().answer_callback(cb_id)
        await _edit(chat_id, int(message_id), settings, chat, kb_main(settings))
        return

    if section == "mode":
        if value == "open":
            await _tg().answer_callback(cb_id)
            await _edit(chat_id, int(message_id), settings, chat, kb_mode(settings))
            return
        settings = await store.put_settings(_settings_target(chat), {"mode": value}, meta=_meta(chat, payload))
        await _tg().answer_callback(cb_id, f"نوع خروجی: {value}")
        await _edit(chat_id, int(message_id), settings, chat, kb_main(settings))
        return

    if section == "voice":
        if value == "open":
            await _tg().answer_callback(cb_id)
            await _edit(chat_id, int(message_id), settings, chat, kb_voice(settings))
            return
        settings = await store.put_settings(_settings_target(chat), {"voice_id": value}, meta=_meta(chat, payload))
        await _tg().answer_callback(cb_id, f"صدا: {value}")
        await _edit(chat_id, int(message_id), settings, chat, kb_main(settings))
        return

    if section == "toggle":
        if value not in {"summarize", "music", "edit_updates", "enabled"}:
            await _tg().answer_callback(cb_id)
            return
        new_val = 0 if settings.get(value) else 1
        settings = await store.put_settings(_settings_target(chat), {value: new_val}, meta=_meta(chat, payload))
        await _tg().answer_callback(cb_id)
        await _edit(chat_id, int(message_id), settings, chat, kb_main(settings))
        return

    await _tg().answer_callback(cb_id)


async def _edit(
    chat_id: int,
    message_id: int,
    settings: dict,
    chat: dict,
    markup: dict,
    text: str | None = None,
) -> None:
    try:
        await _tg().edit_message_text(
            chat_id,
            message_id,
            text if text is not None else settings_text(settings, chat.get("title")),
            reply_markup=markup,
            parse_mode="Markdown" if text is not None else None,
        )
    except TelegramError as exc:
        # «message is not modified» وقتی تغییری نکرده — بی‌اهمیت است
        if "not modified" not in str(exc).lower():
            print(f"[callback] خطا در ویرایش پیام: {exc}")
