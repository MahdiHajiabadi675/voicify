#!/usr/bin/env python3
"""
ثبت Webhook تلگرام.

حالت تولید (پیشنهادی):
    WORKER وب‌هوک را می‌گیرد:
    python scripts/set_webhook.py --url https://voicify-worker.<you>.workers.dev/telegram/webhook

حالت محلی (توسعه):
    python scripts/set_webhook.py --url https://my-tunnel.example.com/telegram/webhook --local

secret_token باید با TELEGRAM_WEBHOOK_SECRET در Worker/.env یکی باشد.
"""

from __future__ import annotations

import argparse
import os
import sys

import httpx

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--url", required=True, help="آدرس کامل وب‌هوک (باید https باشد)")
    p.add_argument("--token", default=os.getenv("BOT_TOKEN", ""), help="توکن ربات")
    p.add_argument(
        "--secret",
        default=os.getenv("TELEGRAM_WEBHOOK_SECRET", "voicify-secret"),
        help="secret_token (باید با مقدار سمت Worker یکی باشد)",
    )
    p.add_argument("--drop", action="store_true", help="فقط حذف وب‌هوک")
    args = p.parse_args()

    if not args.token:
        print("BOT_TOKEN خالی است (از .env یا --token بدهید)")
        return 1

    base = f"https://api.telegram.org/bot{args.token}"
    if args.drop:
        r = httpx.get(f"{base}/deleteWebhook", timeout=30)
        print(r.json())
        return 0

    r = httpx.post(
        f"{base}/setWebhook",
        json={
            "url": args.url,
            "secret_token": args.secret,
            "allowed_updates": [
                "channel_post",
                "edited_channel_post",
                "message",
                "callback_query",
                "my_chat_member",
            ],
            "drop_pending_updates": True,
            "max_connections": 4,
        },
        timeout=30,
    )
    body = r.json()
    if not body.get("ok"):
        print("خطا:", body)
        return 1
    print("✅ Webhook ثبت شد:")
    print("  url:", args.url)
    print("  secret_token:", args.secret[:6] + "…")
    return 0


if __name__ == "__main__":
    sys.exit(main())
