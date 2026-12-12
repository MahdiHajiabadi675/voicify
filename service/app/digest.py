"""حالت «خلاصه‌ی پرسش» (convert_mode = digest).

پست‌های جدیدِ کانال جمع می‌شوند. هر چند ساعت (DIGEST_EVERY_MIN، پیش‌فرض ۱۲۰)
یک پیام خصوصی به مالک کانال می‌رود با فهرست پست‌ها و دکمه‌ی انتخاب.

  • مالک هر پست را انتخاب می‌کند و «تبدیل انتخاب‌ها» را می‌زند؛ پاسخ صوتی
    هر پست به‌عنوان ریپلای به همان پستِ کانال فرستاده می‌شود.
  • اگر تا ۳۰ دقیقه پاسخ داده نشود، پیام خلاصه پاک می‌شود و هیچ تبدیلی انجام
    نمی‌شود (پست‌ها «رها» می‌شوند).
  • متن پست‌ها حداکثر ۳ ساعت نگه داشته می‌شود و بعد پاک می‌شود.

اجرای دوره‌ای: tick() از زمان‌بندی گیت‌هاب (هر ۳۰ دقیقه) صدا زده می‌شود.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import engines, handlers, media, store, textprep
from .config import CFG

EVERY_MIN = int(os.getenv("DIGEST_EVERY_MIN", "120") or 120)
DECIDE_MIN = 30       # مهلت پاسخ مالک
SCHEDULE_HOURS = (1, 3, 6, 24)  # گزینه‌های زمان‌بندی انتشار
REPORT_EVERY_DAYS = 7           # گزارش هفتگی به مالک
SILENCE_HOURS = int(os.getenv("SILENCE_ALERT_HOURS", "72") or 72)  # هشدار اگر این‌همه ساعت پستی نباشد
PENDING_MIN = 180     # حداکثر نگه‌داری متن پست
MAX_ITEMS = 10        # پست‌ها در هر خلاصه


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _preview(text: str | None, n: int = 70) -> str:
    one = " ".join((text or "").split())
    return one if len(one) <= n else one[: n - 1] + "…"


def _render(did: int, items: list[dict[str, Any]], sel: set[int], title: str) -> tuple[str, dict[str, Any]]:
    lines = [f"🗓 پست‌های جدید «{title}»", ""]
    rows: list[list[dict[str, str]]] = []
    buttons: list[dict[str, str]] = []
    for i, it in enumerate(items):
        mark = "✅" if it["id"] in sel else "⬜"
        lines.append(f"{i + 1}. {_preview(it.get('text'))}")
        buttons.append({"text": f"{mark} {i + 1}", "callback_data": f"dg:{did}:t:{i}"})
        if len(buttons) == 5:
            rows.append(buttons)
            buttons = []
    if buttons:
        rows.append(buttons)
    rows.append([
        {"text": "✔️ تبدیل همین حالا", "callback_data": f"dg:{did}:ok"},
    ])
    rows.append([
        {"text": f"⏰ {h} ساعت دیگر" if h < 24 else "⏰ ۲۴ ساعت دیگر", "callback_data": f"dg:{did}:s:{h}"}
        for h in SCHEDULE_HOURS
    ])
    rows.append([
    ])
    rows.append([
        {"text": "همه", "callback_data": f"dg:{did}:all"},
        {"text": "هیچ‌کدام", "callback_data": f"dg:{did}:none"},
    ])
    lines += ["", f"شماره‌ها را انتخاب کنید و «تبدیل انتخاب‌ها» را بزنید.",
              f"بدون پاسخ تا {DECIDE_MIN} دقیقه، این پیام پاک می‌شود و تبدیلی انجام نمی‌شود."]
    return "\n".join(lines), {"inline_keyboard": rows}


async def enqueue(chat_id: int, message_id: int, text: str, opts: dict[str, Any]) -> None:
    await store.queue_add(chat_id, message_id, text, opts)


async def _send_digest(chat_id: int, pend: list[dict[str, Any]]) -> None:
    settings = await store.get_settings(chat_id, None)
    owner = settings.get("added_by")
    if not owner:
        print(f"[digest] مالک کانال {chat_id} ثبت نشده؛ خلاصه فرستاده نشد")
        return
    items = pend[:MAX_ITEMS]
    did = await store.digest_create(chat_id, int(owner), [int(p["id"]) for p in items])
    if not did:
        return
    text, kb = _render(did, items, set(), str(settings.get("title") or chat_id))
    try:
        res = await handlers._tg().send_message(int(owner), text, reply_markup=kb)
    except Exception as exc:  # noqa: BLE001 — مالک هنوز ربات را در خصوصی استارت نکرده
        print(f"[digest] پیام به مالک {owner} نرسید: {exc}")
        await store.digest_update(did, status="expired")
        return
    await store.digest_update(did, message_id=int(res.get("message_id") or 0))


async def _expire(d: dict[str, Any]) -> None:
    if d.get("message_id"):
        await handlers._tg().delete_message(int(d["owner_id"]), int(d["message_id"]))
    await store.digest_update(int(d["id"]), status="expired")
    for pid in d.get("ids", []):
        p = await store.queue_get(int(pid))
        if p and p.get("status") == "waiting":
            await store.queue_set(int(pid), "dropped")


async def _maintenance(now: datetime) -> None:
    """گزارش هفتگی به مالک، و هشدار سکوت کانال (هر ۲۴ ساعت حداکثر یک بار)."""
    tg = handlers._tg()
    stamp = now.strftime("%Y-%m-%d %H:%M:%S")
    for r in await store.channel_activity(REPORT_EVERY_DAYS):
        owner = r.get("owner_id")
        if not owner:
            continue
        chat_id = int(r["chat_id"])
        title = r.get("title") or str(chat_id)

        last_rep = _parse(await store.get_kv(f"weekly:{chat_id}", None))
        if last_rep is None:
            await store.set_kv(f"weekly:{chat_id}", stamp)  # اولین بار: فقط زمان را ثبت می‌کنیم
        elif now - last_rep >= timedelta(days=REPORT_EVERY_DAYS):
            await store.set_kv(f"weekly:{chat_id}", stamp)
            if (r.get("done") or 0) or (r.get("failed") or 0):
                listens = await store.listen_count(chat_id)
                text = (
                    f"📊 گزارش هفتگی «{title}»\n\n"
                    f"پست‌های موفق: {r.get('done') or 0}\n"
                    f"ناموفق: {r.get('failed') or 0}\n"
                    f"کل دفعات «🔊 بشنو» (از ابتدا): {listens}"
                )
                try:
                    await tg.send_message(int(owner), text)
                except Exception as exc:  # noqa: BLE001
                    print(f"[report] گزارش هفتگی به {owner} نرسید: {exc}")

        # هشدار سکوت: فقط برای کانال‌هایی که قبلاً پست داشته‌اند و حالت دیجیست نیستند
        last_at = _parse(r.get("last_at"))
        if last_at is None or r.get("convert_mode") == "digest":
            continue
        if now - last_at < timedelta(hours=SILENCE_HOURS):
            continue
        last_alert = _parse(await store.get_kv(f"silence:{chat_id}", None))
        if last_alert and now - last_alert < timedelta(hours=24):
            continue
        await store.set_kv(f"silence:{chat_id}", stamp)
        text = (
            f"🔕 «{title}» حدود {SILENCE_HOURS} ساعت است پستی برای تبدیل دریافت نکرده است.\n\n"
            "اگر کانال واقعاً خلوت است یا فقط عکس می‌گذارد، این هشدار را نادیده بگیرید. "
            "در غیر این صورت بررسی کنید که ربات هنوز ادمین کانال باشد و /status را بزنید."
        )
        try:
            await tg.send_message(int(owner), text)
        except Exception as exc:  # noqa: BLE001
            print(f"[silence] هشدار به {owner} نرسید: {exc}")


async def tick() -> None:
    """یک نوبت کار دوره‌ای: منقضی‌کردن، و فرستادن خلاصه‌های تازه."""
    now = datetime.now(timezone.utc)
    await store.queue_expire(PENDING_MIN)
    try:
        await _maintenance(now)
    except Exception as exc:  # noqa: BLE001 — خطای گزارش نباید تبدیل پست‌ها را متوقف کند
        print(f"[maintenance] شکست خورد: {exc}")

    for d in await store.digest_list("open"):
        created = _parse(d.get("created_at"))
        if created and now - created >= timedelta(minutes=DECIDE_MIN):
            await _expire(d)

    # ارسال پست‌های زمان‌بندی‌شده که موعدشان رسیده
    for p in await store.queue_due(now.strftime("%Y-%m-%d %H:%M:%S")):
        try:
            opts = p.get("opts") or {}
            chat_id = int(p["chat_id"])
            body = await handlers.alt_text_for(str(p.get("text") or ""), opts.get("photo_file_id"))
            settings = await store.get_settings(chat_id, None)
            await handlers.send_post_audio(chat_id, int(p["message_id"]), body, settings, opts)
            await store.queue_set(int(p["id"]), "done")
        except Exception as exc:  # noqa: BLE001
            print(f"[schedule] ارسال پست زمان‌بندی‌شده {p.get('id')} شکست خورد: {exc}")
            await store.queue_set(int(p["id"]), "dropped")

    open_chats = {int(d["chat_id"]) for d in await store.digest_list("open")}
    for chat_id in await store.queue_chats("waiting"):
        if chat_id in open_chats:
            continue
        last = _parse(await store.digest_last_at(chat_id))
        if last and now - last < timedelta(minutes=EVERY_MIN):
            continue
        pend = await store.queue_list(chat_id, "waiting")
        if pend:
            await _send_digest(chat_id, pend)


async def on_callback(payload: dict[str, Any]) -> None:
    """دکمه‌های خلاصه: dg:<id>:t:<i> · dg:<id>:all · dg:<id>:none · dg:<id>:ok"""
    tg = handlers._tg()
    cb_id = payload.get("callback_id") or ""
    sender = int((payload.get("from") or {}).get("id") or 0)
    parts = (payload.get("data") or "").split(":")
    try:
        did, act = int(parts[1]), parts[2]
    except (IndexError, ValueError):
        await tg.answer_callback(cb_id)
        return

    d = await store.digest_get(did)
    if not d or d.get("status") != "open":
        await tg.answer_callback(cb_id, "این پرسش دیگر فعال نیست.", alert=True)
        return
    if sender != int(d["owner_id"]):
        await tg.answer_callback(cb_id, "🔒 فقط مالک کانال می‌تواند انتخاب کند.", alert=True)
        return

    ids = [int(x) for x in d.get("ids", [])]
    sel = set(int(x) for x in d.get("selected", []))

    if act == "t" and len(parts) > 3 and parts[3].isdigit() and int(parts[3]) < len(ids):
        pid = ids[int(parts[3])]
        sel.symmetric_difference_update({pid})
        await store.digest_update(did, selected=sorted(sel))
        await tg.answer_callback(cb_id)
        await _refresh(d, ids, sel)
        return
    if act == "all":
        sel = set(ids)
        await store.digest_update(did, selected=sorted(sel))
        await tg.answer_callback(cb_id)
        await _refresh(d, ids, sel)
        return
    if act == "none":
        await store.digest_update(did, selected=[])
        await tg.answer_callback(cb_id)
        await _refresh(d, ids, set())
        return
    if act == "ok":
        await tg.answer_callback(cb_id, "در حال ساخت صداها…")
        await _finish(d, ids, sel)
        return
    if act == "s":
        hours = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        if hours not in SCHEDULE_HOURS:
            await tg.answer_callback(cb_id)
            return
        await tg.answer_callback(cb_id, "زمان‌بندی شد.")
        await _finish(d, ids, sel, delay_hours=hours)
        return
    await tg.answer_callback(cb_id)


async def _refresh(d: dict[str, Any], ids: list[int], sel: set[int]) -> None:
    items = []
    for pid in ids:
        p = await store.queue_get(pid)
        items.append({"id": pid, "text": (p or {}).get("text")})
    settings = await store.get_settings(int(d["chat_id"]), None)
    text, kb = _render(int(d["id"]), items, sel, str(settings.get("title") or d["chat_id"]))
    try:
        await handlers._tg().call(
            "editMessageText",
            chat_id=int(d["owner_id"]),
            message_id=int(d["message_id"]),
            text=text,
            reply_markup=kb,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[digest] به‌روزرسانی پیام خلاصه شکست خورد: {exc}")


async def _finish(d: dict[str, Any], ids: list[int], sel: set[int], delay_hours: int = 0) -> None:
    did = int(d["id"])
    chat_id = int(d["chat_id"])
    await store.digest_update(did, status="done", selected=sorted(sel))
    settings = await store.get_settings(chat_id, None)
    run_at = (datetime.now(timezone.utc) + timedelta(hours=delay_hours)).strftime("%Y-%m-%d %H:%M:%S")
    done = 0
    for pid in ids:
        p = await store.queue_get(pid)
        if not p or p.get("status") != "waiting":
            continue
        if pid not in sel or not p.get("text"):
            await store.queue_set(pid, "dropped")
            continue
        if delay_hours:
            # زمان‌بندی: پست تا ساعت مقرر نگه داشته می‌شود و tick() آن را می‌فرستد
            await store.queue_schedule(pid, run_at)
            done += 1
            continue
        try:
            opts = p.get("opts") or {}
            body = await handlers.alt_text_for(str(p["text"]), opts.get("photo_file_id"))
            await handlers.send_post_audio(chat_id, int(p["message_id"]), body, settings, opts)
            await store.queue_set(pid, "done")
            done += 1
        except Exception as exc:  # noqa: BLE001 — یک شکست نباید بقیه‌ی انتخاب‌ها را بخواباند
            print(f"[digest] تبدیل پست {pid} شکست خورد: {exc}")
            await store.queue_set(pid, "dropped")
    summary = (
        f"⏰ {done} پست برای {delay_hours} ساعت دیگر زمان‌بندی شد."
        if delay_hours
        else f"✅ {done} پست از {len(sel)} پست انتخاب‌شده، صوتی شد."
    )
    try:
        await handlers._tg().call(
            "editMessageText",
            chat_id=int(d["owner_id"]),
            message_id=int(d["message_id"]),
            text=summary,
        )
    except Exception:  # noqa: BLE001
        pass
