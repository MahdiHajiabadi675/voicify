"""کلاینت کوچک و سبک Telegram Bot API (رایگان و بدون واسط)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx


class TelegramError(RuntimeError):
    pass


class Telegram:
    def __init__(self, token: str) -> None:
        self.token = token
        self.base = f"https://api.telegram.org/bot{token}"
        self._client = httpx.AsyncClient(timeout=60)

    @property
    def configured(self) -> bool:
        return bool(self.token)

    async def call(self, method: str, **payload: Any) -> Any:
        """فراخوانی sync یا multipart — خطا را استثنا می‌کند."""
        files = None
        raw = payload.pop("_files", None)
        if raw:
            files = {}
            for key, spec in raw.items():
                path: Path = spec if isinstance(spec, Path) else Path(spec)
                suffix = path.suffix or ".bin"
                mime = {
                    ".ogg": "audio/ogg",
                    ".mp3": "audio/mpeg",
                    ".mp4": "video/mp4",
                    ".wav": "audio/wav",
                }.get(suffix, "application/octet-stream")
                files[key] = (path.name, path.read_bytes(), mime)

        data: dict[str, str] = {}
        for k, v in payload.items():
            if v is None:
                continue
            data[k] = v if isinstance(v, str) else (
                json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
            )

        if files:
            resp = await self._client.post(f"{self.base}/{method}", data=data, files=files)
        else:
            resp = await self._client.post(f"{self.base}/{method}", data=data)

        try:
            body = resp.json()
        except Exception as exc:  # noqa: BLE001
            raise TelegramError(f"{method}: پاسخ نامعتبر ({resp.status_code})") from exc

        if not body.get("ok"):
            raise TelegramError(f"{method}: {body.get('description')} [{body.get('error_code')}]")
        return body["result"]

    # ── ارسال ────────────────────────────────────────────────

    async def send_message(
        self,
        chat_id: int,
        text: str,
        reply_to: int | None = None,
        reply_markup: dict | None = None,
        parse_mode: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
        if reply_to:
            payload["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        if reply_markup:
            payload["reply_markup"] = reply_markup
        if parse_mode:
            payload["parse_mode"] = parse_mode
        return await self.call("sendMessage", **payload)

    async def send_voice(
        self,
        chat_id: int,
        path: Path,
        caption: str | None = None,
        reply_to: int | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"chat_id": chat_id, "_files": {"voice": path}}
        if caption:
            payload["caption"] = caption[:1024]
        if reply_to:
            payload["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        try:
            return await self.call("sendVoice", **payload)
        except TelegramError as exc:
            # بعضی نسخه‌های قدیمی API پارامتر reply را قبول نمی‌کنند
            if reply_to and "reply" in str(exc).lower():
                payload.pop("reply_parameters", None)
                return await self.call("sendVoice", **payload)
            raise

    async def send_document(
        self,
        chat_id: int,
        path: Path,
        caption: str | None = None,
        reply_to: int | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"chat_id": chat_id, "_files": {"document": path}}
        if caption:
            payload["caption"] = caption[:1024]
        if reply_to:
            payload["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        try:
            return await self.call("sendDocument", **payload)
        except TelegramError as exc:
            if reply_to and "reply" in str(exc).lower():
                payload.pop("reply_parameters", None)
                return await self.call("sendDocument", **payload)
            raise

    async def send_video(
        self,
        chat_id: int,
        path: Path,
        caption: str | None = None,
        reply_to: int | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"chat_id": chat_id, "_files": {"video": path}}
        if caption:
            payload["caption"] = caption[:1024]
        if reply_to:
            payload["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        try:
            return await self.call("sendVideo", **payload)
        except TelegramError as exc:
            if reply_to and "reply" in str(exc).lower():
                payload.pop("reply_parameters", None)
                return await self.call("sendVideo", **payload)
            raise

    async def delete_message(self, chat_id: int, message_id: int) -> bool:
        try:
            await self.call("deleteMessage", chat_id=chat_id, message_id=message_id)
            return True
        except TelegramError:
            return False

    async def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: dict | None = None,
        parse_mode: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        if parse_mode:
            payload["parse_mode"] = parse_mode
        return await self.call("editMessageText", **payload)

    async def answer_callback(self, callback_id: str, text: str | None = None, alert: bool = False) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_id}
        if text:
            payload["text"] = text
            payload["show_alert"] = alert
        try:
            await self.call("answerCallbackQuery", **payload)
        except TelegramError:
            pass  # پاسخ تکراری/منقضی مهم نیست

    # ── اطلاعات ─────────────────────────────────────────────

    async def me(self) -> dict[str, Any]:
        return await self.call("getMe")

    async def download(self, file_id: str) -> bytes | None:
        """دانلود یک فایل تلگرام (عکس پست، آواتار کانال) با Bot API رایگان."""
        try:
            info = await self.call("getFile", file_id=file_id)
            path = info.get("file_path")
            if not path:
                return None
            r = await self._client.get(f"https://api.telegram.org/file/bot{self.token}/{path}")
            r.raise_for_status()
            return r.content
        except Exception as exc:  # noqa: BLE001
            print(f"[tg] دانلود فایل شکست خورد: {exc}")
            return None

    async def channel_avatar(self, chat_id: int) -> bytes | None:
        """آواتار کوچک کانال/گروه (اگر ربات دسترسی دیدن آن را داشته باشد)."""
        try:
            chat = await self.call("getChat", chat_id=chat_id)
            photo = chat.get("photo") or {}
            file_id = photo.get("small_file_id") or photo.get("big_file_id")
            return await self.download(file_id) if file_id else None
        except Exception as exc:  # noqa: BLE001
            print(f"[tg] آواتار کانال گرفته نشد: {exc}")
            return None

    async def member(self, chat_id: int, user_id: int) -> dict[str, Any]:
        """وضعیت و دسترسی‌های یک کاربر در چت (مثلاً خود ربات)."""
        try:
            return await self.call("getChatMember", chat_id=chat_id, user_id=user_id)
        except TelegramError:
            return {}

    async def chat_admins(self, chat_id: int) -> set[int]:
        """آیدی ادمین‌های کانال/گروه (برای کنترل دسترسی دکمه‌ها)."""
        try:
            result = await self.call("getChatAdministrators", chat_id=chat_id)
            return {m["user"]["id"] for m in result}
        except TelegramError:
            return set()

    async def close(self) -> None:
        await self._client.aclose()
