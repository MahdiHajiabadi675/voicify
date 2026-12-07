#!/usr/bin/env python3
"""
نقطه‌ی شروع اجرا در GitHub Actions.

دو حالت:

  ۱) repository_dispatch  (رویدادمحور — مسیر اصلی)
        Cloudflare Worker بعد از دریافت پست از تلگرام، یک رویداد
        می‌فرستد و این اسکریپت فقط همان یک پست را پردازش می‌کند.

  ۲) schedule (پشتیبان — هر یک ساعت)
        سلامت وب‌هوک و Worker را بررسی می‌کند و در صورت نبود/خرابی،
        وب‌هوک را دوباره ثبت می‌کند. اجرای دوره‌ای، مخزن را هم «فعال»
        نگه می‌دارد تا گیت‌هاب زمان‌بندی را غیرفعال نکند.

نکته: تلگرام همزمان هم webhook و هم getUpdates نمی‌دهد،
بنابراین پشتیبان «poll» نیست؛ «ترمیم‌کننده» است.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service"))
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from app import handlers, store  # noqa: E402
from app.config import CFG, ensure_dirs  # noqa: E402
from app.tg import Telegram  # noqa: E402

ALLOWED_UPDATES = ["channel_post", "edited_channel_post", "message", "callback_query"]


def _preflight() -> None:
    """لاگِ محیط — برای پیدا کردن علت متنِ نادرستِ ویدیو در لاگ Actions.

    اگر متن ویدیو فارسیِ «پراکنده» بود، این چهار خط را در لاگ چک کنید.
    """
    import shutil

    from app import media

    print(f"[preflight] python={sys.version.split()[0]} cwd={os.getcwd()}")
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        sample = get_display(arabic_reshaper.reshape("سلام دنیا"))
        ok = sample != "سلام دنیا"
        print(f"[preflight] شکل‌دهی حروف فارسی: {'✅' if ok else '⚠ تغییری نداد'}")
    except Exception as exc:  # noqa: BLE001
        print(f"[preflight] ❌ شکل‌دهی حروف فارسی در دسترس نیست: {exc}")
    for cand in media._font_candidates():
        if Path(cand).exists():
            print(f"[preflight] فونت فارسی: ✅ {cand}")
            break
    else:
        print("[preflight] ❌ فونت فارسی پیدا نشد — متن ویدیو مربع می‌شود")
    print(f"[preflight] ffmpeg={shutil.which('ffmpeg')} ffprobe={shutil.which('ffprobe')}")


def _event() -> dict:
    path = os.getenv("GITHUB_EVENT_PATH", "")
    if not path or not Path(path).exists():
        return {}
    try:
        # utf-8-sig → در برابر BOM که بعضی ابزارها اضافه می‌کنند
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001
        print(f"[event] خواندن رویداد شکست خورد: {exc}")
        return {}


# ─────────────────────────────────────────────────────────────
# حالت ۱ — پردازش یک پستِ رویدادمحور
# ─────────────────────────────────────────────────────────────

async def run_dispatch(payload: dict) -> int:
    body = payload.get("client_payload") or payload.get("payload") or payload
    if not isinstance(body, dict):
        print("[dispatch] payload نامعتبر است")
        return 1

    kind = body.get("kind", "post")
    chat = body.get("chat") or {}
    print(f"[dispatch] kind={kind} chat={chat.get('id')} msg={body.get('message_id')}")

    if kind == "callback":
        await handlers.handle_callback(body)
    elif (body.get("text") or "").lstrip().startswith("/"):
        await handlers.handle_command(body)
    else:
        await handlers.handle_post(body)
    return 0


# ─────────────────────────────────────────────────────────────
# حالت ۲ — پشتیبان ساعتی: سلامت وب‌هوک + Worker
# ─────────────────────────────────────────────────────────────

async def run_keepalive() -> int:
    import httpx

    ok = True

    # ۰) حالت «خلاصه‌ی پرسش»: پست‌های جمع‌شده را بررسی و خلاصه‌ی تازه می‌فرستد
    try:
        from app import digest

        await digest.tick()
    except Exception as exc:  # noqa: BLE001 — خطای خلاصه نباید پشتیبان سلامت را بخواباند
        print(f"[digest] tick شکست خورد: {type(exc).__name__}: {exc}")

    # ۱) سلامت Worker
    if CFG.worker_api_url:
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                r = await client.get(f"{CFG.worker_api_url}/healthz")
                print(f"[keepalive] Worker /healthz → {r.status_code}")
                ok = ok and r.status_code == 200
        except Exception as exc:  # noqa: BLE001
            print(f"[keepalive] ❌ Worker در دسترس نیست: {exc}")
            ok = False
    else:
        print("[keepalive] ⚠ WORKER_API_URL تنظیم نشده")
        ok = False

    if not CFG.bot_token:
        print("[keepalive] ⚠ BOT_TOKEN تنظیم نشده")
        return 1

    tg = Telegram(CFG.bot_token)
    try:
        # ۲) وضعیت وب‌هوک
        info = await tg.call("getWebhookInfo")
        current = str(info.get("url") or "")
        pending = int(info.get("pending_update_count") or 0)
        print(f"[keepalive] webhook={current or '(بدون)'} pending={pending}")

        # ۳) اگر وب‌هوک نیست یا آدرس اشتباه است → دوباره ثبتش کن
        want = f"{CFG.worker_api_url}/telegram/webhook" if CFG.worker_api_url else ""
        if want and current != want:
            await tg.call(
                "setWebhook",
                url=want,
                secret_token=CFG.webhook_secret or "",
                allowed_updates=ALLOWED_UPDATES,
                drop_pending_updates=False,
            )
            print(f"[keepalive] ✅ وب‌هوک دوباره ثبت شد → {want}")
        elif pending > 50:
            print("[keepalive] ⚠ آپدیت‌های معلق زیاد است — وب‌هوک درست کار نمی‌کند")
            ok = False

        me = await tg.call("getMe")
        print(f"[keepalive] ربات @{me.get('username')} ✅")
    except Exception as exc:  # noqa: BLE001
        print(f"[keepalive] ❌ خطا: {exc}")
        ok = False
    finally:
        await tg.close()

    return 0 if ok else 1


# ─────────────────────────────────────────────────────────────

async def main() -> int:
    ensure_dirs()
    _preflight()
    mode = os.getenv("VOICIFY_MODE", "").strip().lower()
    event_name = os.getenv("GITHUB_EVENT_NAME", "")

    if not CFG.bot_token:
        print("[fatal] BOT_TOKEN تنظیم نشده (GitHub Secret)")
        return 1

    handlers.TG = Telegram(CFG.bot_token)

    if mode == "dispatch" or (not mode and event_name == "repository_dispatch"):
        return await run_dispatch(_event())

    # پشتیبان ساعتی / اجرای دستی
    return await run_keepalive()


if __name__ == "__main__":
    t0 = time.time()
    try:
        code = asyncio.run(main())
    except Exception as exc:  # noqa: BLE001
        print(f"[fatal] {type(exc).__name__}: {exc}")
        code = 1
    print(f"[done] exit={code} در {time.time() - t0:.1f}s")
    sys.exit(code)
