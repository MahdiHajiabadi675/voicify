"""
Voicify — سرویس تبدیل خودکار پست‌های کانال تلگرام به صدا.

دو حالت اجرا:

  ۱) حالت محلی/توسعه  (WORKER_API_URL خالی)
       مستقیماً webhook تلگرام را می‌گیرد و تنظیمات در SQLite محلی است.

  ۲) حالت تولید (WORKER_API_URL تنظیم شده)
       Worker وب‌هوک را می‌گیرد، به صف می‌اندازد و اینجا POST /internal/job می‌زند.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from . import handlers, store, textprep
from .config import CFG, PRODUCTION_MODE, ensure_dirs
from .engines import health as engines_health
from .tg import Telegram

QUEUE: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=CFG.queue_size)


# ─────────────────────────────────────────────────────────────
# صف داخلی سرویس: پردازش سریال و پایدار (جلوگیری از rate-limit تلگرام)
# ─────────────────────────────────────────────────────────────

async def _consumer() -> None:
    print("[queue] مصرف‌کننده صف روشن شد")
    while True:
        payload = await QUEUE.get()
        try:
            kind = payload.get("kind", "post")
            if kind == "callback":
                await handlers.handle_callback(payload)
            elif kind == "setup":
                await handlers.handle_setup(payload)
            elif (payload.get("text") or "").lstrip().startswith("/"):
                await handlers.handle_command(payload)
            else:
                await handlers.handle_post(payload)
        except Exception as exc:  # noqa: BLE001 — یک شکست نباید صف را بکشد
            print(f"[queue] خطا در پردازش: {type(exc).__name__}: {exc}")
        finally:
            QUEUE.task_done()


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    if not CFG.bot_token:
        print("[warn] BOT_TOKEN تنظیم نشده — ربات نمی‌تواند پیام بفرستد")
    else:
        handlers.TG = Telegram(CFG.bot_token)
        try:
            me = await handlers.TG.me()
            print(f"[tg] متصل به ربات @{me.get('username')} ({me.get('first_name')})")
        except Exception as exc:  # noqa: BLE001
            print(f"[tg] اتصال ناموفق: {exc}")
    task = asyncio.create_task(_consumer())
    yield
    task.cancel()
    await store.close()
    if handlers.TG:
        await handlers.TG.close()


app = FastAPI(title="Voicify Service", version="0.1.0", lifespan=lifespan)


# ─────────────────────────────────────────────────────────────
# endpoint ها
# ─────────────────────────────────────────────────────────────

@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "ok": True,
        "mode": "production" if PRODUCTION_MODE else "standalone",
        "queue": QUEUE.qsize(),
        "engines": engines_health(),
    }


@app.post("/internal/job")
async def internal_job(request: Request) -> JSONResponse:
    """دریافت Job از Cloudflare Worker (صف) — پاسخ فوری 202 و پردازش در پس‌زمینه."""
    token = request.headers.get("x-internal-token", "")
    if CFG.internal_token and token != CFG.internal_token:
        raise HTTPException(status_code=401, detail="invalid internal token")
    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"bad json: {exc}") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="payload must be an object")

    try:
        QUEUE.put_nowait(payload)
    except asyncio.QueueFull:
        raise HTTPException(status_code=429, detail="queue full") from None

    return JSONResponse({"ok": True, "queued": True}, status_code=202)


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request) -> JSONResponse:
    """فقط حالت مستقل/توسعه: تلگرام مستقیماً اینجا را صدا می‌زند."""
    if CFG.webhook_secret:
        got = request.headers.get("x-telegram-bot-api-secret-token", "")
        if got != CFG.webhook_secret:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)

    update = await request.json()

    # callback_query
    cb = update.get("callback_query")
    if cb:
        message = cb.get("message") or {}
        chat = message.get("chat") or {"id": cb["from"]["id"], "type": "private"}
        settings = await store.get_settings(chat["id"], chat)
        QUEUE.put_nowait(
            {
                "kind": "callback",
                "callback_id": cb.get("id"),
                "from": cb.get("from"),
                "chat": chat,
                "message_id": message.get("message_id"),
                "text": message.get("text") or "",
                "data": cb.get("data") or "",
                "settings": settings,
            }
        )
        return JSONResponse({"ok": True})

    post = update.get("channel_post") or update.get("edited_channel_post")
    is_edit = bool(update.get("edited_channel_post"))
    message = post or update.get("message")

    if not message:
        return JSONResponse({"ok": True, "skipped": "ignored"})

    chat = message.get("chat") or {}
    if not chat.get("id"):
        return JSONResponse({"ok": True, "skipped": "no_chat"})

    settings = await store.get_settings(chat["id"], chat)
    text = message.get("text") or message.get("caption") or ""

    # دستورات همیشه پذیرفته می‌شوند
    if not textprep.looks_like_command(text):
        if post is None:
            return JSONResponse({"ok": True, "skipped": "not_channel"})
        if not settings.get("enabled", 1):
            return JSONResponse({"ok": True, "skipped": "disabled"})
        if is_edit and not settings.get("edit_updates", 1):
            return JSONResponse({"ok": True, "skipped": "edit_off"})
        if not text.strip():
            return JSONResponse({"ok": True, "skipped": "no_text"})

    QUEUE.put_nowait(
        {
            "kind": "post",
            "edit": is_edit,
            "chat": chat,
            "from": message.get("from"),
            "message_id": message.get("message_id"),
            "text": text,
            "entities": message.get("entities") or message.get("caption_entities") or [],
            "settings": settings,
        }
    )
    return JSONResponse({"ok": True, "queued": True})


@app.get("/")
async def root() -> dict[str, Any]:
    return {
        "service": "voicify",
        "docs": "/docs",
        "endpoints": ["/health", "/internal/job", "/telegram/webhook"],
    }
