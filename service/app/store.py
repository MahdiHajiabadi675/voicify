"""
لایه ذخیره‌سازی سرویس.

دو بخش کاملاً جدا:

  ۱) تنظیمات کانال → در حالت تولید از D1 (از طریق Worker API) خوانده/نوشته می‌شود.
     در حالت محلی، در SQLite خود سرویس.
  ۲) وضعیت عملیاتی (کووتا، پیام‌های ارسال‌شده، لاگ Job ها) → همیشه SQLite محلی،
     چون داده‌ی در حال اجرای سرویس است و به Worker ربطی ندارد.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx

from .config import CFG, PRODUCTION_MODE

# ─────────────────────────────────────────────────────────────
# پیش‌فرض تنظیمات (باید با DEFAULTS در worker/src/settings.ts هماهنگ بماند)
# ─────────────────────────────────────────────────────────────
DEFAULTS: dict[str, Any] = {
    "mode": "voice",
    "voice_id": "auto",
    "summarize": 0,
    "music": 0,
    "edit_updates": 1,
    "daily_limit": 0,
    "translate": 0,
    "enabled": 1,
}

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        CFG.data_dir.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(CFG.data_dir / "voicify.db", check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS channels (
              chat_id     INTEGER PRIMARY KEY,
              username    TEXT,
              title       TEXT,
              mode        TEXT NOT NULL DEFAULT 'voice',
              voice_id    TEXT NOT NULL DEFAULT 'auto',
              summarize   INTEGER NOT NULL DEFAULT 0,
              music       INTEGER NOT NULL DEFAULT 0,
              edit_updates INTEGER NOT NULL DEFAULT 1,
              daily_limit INTEGER NOT NULL DEFAULT 0,
              translate   INTEGER NOT NULL DEFAULT 0,
              enabled     INTEGER NOT NULL DEFAULT 1,
              updated_at  TEXT
            );
            CREATE TABLE IF NOT EXISTS usage_daily (
              chat_id INTEGER NOT NULL,
              day     TEXT NOT NULL,
              count   INTEGER NOT NULL DEFAULT 0,
              PRIMARY KEY (chat_id, day)
            );
            CREATE TABLE IF NOT EXISTS renders (
              chat_id    INTEGER NOT NULL,
              message_id INTEGER NOT NULL,
              sent_ids   TEXT NOT NULL DEFAULT '[]',
              updated_at TEXT,
              PRIMARY KEY (chat_id, message_id)
            );
            CREATE TABLE IF NOT EXISTS jobs (
              id            TEXT PRIMARY KEY,
              chat_id       INTEGER,
              message_id    INTEGER,
              status        TEXT,
              engine        TEXT,
              mode          TEXT,
              voice_file_id TEXT,
              video_file_id TEXT,
              chars         INTEGER,
              seconds       REAL,
              error         TEXT,
              created_at    TEXT,
              finished_at   TEXT
            );
            """
        )
        _conn.commit()
    return _conn


# ─────────────────────────────────────────────────────────────
# ۱) تنظیمات کانال
# ─────────────────────────────────────────────────────────────

_http: httpx.AsyncClient | None = None


def _client() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(timeout=15)
    return _http


def _merge(row: sqlite3.Row | None, chat_id: int) -> dict[str, Any]:
    out: dict[str, Any] = {"chat_id": chat_id, "username": None, "title": None, **DEFAULTS}
    if row:
        out.update({k: row[k] for k in row.keys()})
    return out


async def get_settings(chat_id: int, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """تنظیمات کانال: از D1 در حالت تولید، از SQLite در حالت محلی."""
    if PRODUCTION_MODE:
        try:
            r = await _client().get(
                f"{CFG.worker_api_url}/api/channels/{chat_id}",
                headers={"x-internal-token": CFG.worker_internal_token},
            )
            if r.status_code == 200:
                return {**DEFAULTS, **r.json()}
        except Exception as exc:  # noqa: BLE001
            print(f"[store] خطا در خواندن تنظیمات از Worker: {exc}")
        return {**DEFAULTS, **(meta or {})}

    conn = _db()
    with _lock:
        row = conn.execute("SELECT * FROM channels WHERE chat_id = ?", (chat_id,)).fetchone()
        data = _merge(row, chat_id)
        if row is None and meta:
            data.update({k: v for k, v in meta.items() if k in ("username", "title")})
    return data


async def put_settings(
    chat_id: int,
    patch: dict[str, Any],
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """به‌روزرسانی (merge) تنظیمات کانال."""
    patch = {k: v for k, v in patch.items() if k in DEFAULTS}
    patch = {k: (1 if v is True else 0 if v is False else v) for k, v in patch.items()}

    if PRODUCTION_MODE:
        body = {**patch, **{f"__{k}": v for k, v in (meta or {}).items()}}
        try:
            r = await _client().put(
                f"{CFG.worker_api_url}/api/channels/{chat_id}",
                json=body,
                headers={"x-internal-token": CFG.worker_internal_token},
            )
            if r.status_code == 200:
                return {**DEFAULTS, **r.json()}
        except Exception as exc:  # noqa: BLE001
            print(f"[store] خطا در نوشتن تنظیمات در Worker: {exc}")

    conn = _db()
    with _lock:
        row = conn.execute("SELECT 1 FROM channels WHERE chat_id = ?", (chat_id,)).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO channels (chat_id, username, title) VALUES (?, ?, ?)",
                (chat_id, (meta or {}).get("username"), (meta or {}).get("title")),
            )
        if patch:
            sets = ", ".join(f"{k} = ?" for k in patch)
            conn.execute(
                f"UPDATE channels SET {sets}, updated_at = ? WHERE chat_id = ?",
                (*patch.values(), _now(), chat_id),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM channels WHERE chat_id = ?", (chat_id,)).fetchone()
    return _merge(row, chat_id)


async def report_job(payload: dict[str, Any]) -> None:
    """گزارش وضعیت Job به Worker (در حالت تولید) — فقط برای آمار/دیباگ."""
    if not PRODUCTION_MODE:
        return
    try:
        await _client().post(
            f"{CFG.worker_api_url}/internal/reports",
            json=payload,
            headers={"x-internal-token": CFG.worker_internal_token},
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[store] خطا در گزارش Job: {exc}")


# ─────────────────────────────────────────────────────────────
# ۲) وضعیت عملیاتی (همیشه محلی)
# ─────────────────────────────────────────────────────────────


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def quota_ok(chat_id: int, limit: int) -> bool:
    """سقف روزانه تبدیل هر کانال. limit=0 یعنی نامحدود."""
    if not limit or limit <= 0:
        return True
    conn = _db()
    with _lock:
        row = conn.execute(
            "SELECT count FROM usage_daily WHERE chat_id = ? AND day = ?",
            (chat_id, _today()),
        ).fetchone()
        used = int(row["count"]) if row else 0
        if used >= limit:
            return False
        if row:
            conn.execute(
                "UPDATE usage_daily SET count = count + 1 WHERE chat_id = ? AND day = ?",
                (chat_id, _today()),
            )
        else:
            conn.execute(
                "INSERT INTO usage_daily (chat_id, day, count) VALUES (?, ?, 1)",
                (chat_id, _today()),
            )
        conn.commit()
    return True


def get_render(chat_id: int, message_id: int) -> list[int]:
    """آیدی پیام‌هایی که قبلاً برای این پست فرستاده‌ایم (برای ادیت پست)."""
    conn = _db()
    with _lock:
        row = conn.execute(
            "SELECT sent_ids FROM renders WHERE chat_id = ? AND message_id = ?",
            (chat_id, message_id),
        ).fetchone()
    if not row:
        return []
    try:
        return [int(x) for x in json.loads(row["sent_ids"])]
    except (ValueError, TypeError):
        return []


def save_render(chat_id: int, message_id: int, sent_ids: list[int]) -> None:
    conn = _db()
    with _lock:
        conn.execute(
            "INSERT INTO renders (chat_id, message_id, sent_ids, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(chat_id, message_id) DO UPDATE SET sent_ids = excluded.sent_ids, "
            "updated_at = excluded.updated_at",
            (chat_id, message_id, json.dumps(sent_ids), _now()),
        )
        conn.commit()


def start_job(chat_id: int, message_id: int | None, chars: int, mode: str) -> str:
    job_id = uuid.uuid4().hex
    conn = _db()
    with _lock:
        conn.execute(
            "INSERT INTO jobs (id, chat_id, message_id, status, chars, mode, created_at) "
            "VALUES (?, ?, ?, 'running', ?, ?, ?)",
            (job_id, chat_id, message_id, chars, mode, _now()),
        )
        conn.commit()
    return job_id


def finish_job(
    job_id: str,
    *,
    status: str,
    engine: str | None = None,
    seconds: float | None = None,
    error: str | None = None,
    voice_file_id: str | None = None,
    video_file_id: str | None = None,
) -> None:
    conn = _db()
    with _lock:
        conn.execute(
            "UPDATE jobs SET status = ?, engine = COALESCE(?, engine), "
            "seconds = COALESCE(?, seconds), error = ?, "
            "voice_file_id = COALESCE(?, voice_file_id), "
            "video_file_id = COALESCE(?, video_file_id), finished_at = ? WHERE id = ?",
            (status, engine, seconds, error, voice_file_id, video_file_id, _now(), job_id),
        )
        conn.commit()


def stats(chat_id: int) -> dict[str, Any]:
    conn = _db()
    with _lock:
        total = conn.execute(
            "SELECT COUNT(*) c FROM jobs WHERE chat_id = ? AND status = 'done'", (chat_id,)
        ).fetchone()["c"]
        failed = conn.execute(
            "SELECT COUNT(*) c FROM jobs WHERE chat_id = ? AND status = 'failed'", (chat_id,)
        ).fetchone()["c"]
        today_row = conn.execute(
            "SELECT count c FROM usage_daily WHERE chat_id = ? AND day = ?",
            (chat_id, _today()),
        ).fetchone()
    return {
        "done": int(total),
        "failed": int(failed),
        "today": int(today_row["c"]) if today_row else 0,
    }


async def fetch_stats(chat_id: int, days: int = 14) -> dict[str, Any]:
    """آمار واقعی تبدیل‌ها: از D1 در حالت تولید، از SQLite محلی در حالت توسعه."""
    if PRODUCTION_MODE:
        try:
            r = await _client().get(
                f"{CFG.worker_api_url}/api/stats",
                params={"chat": chat_id, "days": days},
                headers={"x-internal-token": CFG.worker_internal_token},
            )
            if r.status_code == 200:
                return r.json()
            return {"ok": False, "error": f"HTTP {r.status_code}"}
        except Exception as exc:  # noqa: BLE001
            print(f"[store] خطا در خواندن آمار از Worker: {exc}")
            return {"ok": False, "error": str(exc)}

    conn = _db()
    with _lock:
        totals = dict(
            conn.execute(
                """SELECT COUNT(*) AS total,
                          COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS done,
                          COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
                   FROM jobs WHERE chat_id = ?""",
                (chat_id,),
            ).fetchone()
        )
        daily = [
            dict(r)
            for r in conn.execute(
                "SELECT day, count FROM usage_daily WHERE chat_id = ? ORDER BY day DESC LIMIT ?",
                (chat_id, days),
            ).fetchall()
        ]
        recent = [
            dict(r)
            for r in conn.execute(
                """SELECT status, mode, engine, chars, seconds, error, message_id,
                          created_at, finished_at
                   FROM jobs WHERE chat_id = ? ORDER BY created_at DESC LIMIT 12""",
                (chat_id,),
            ).fetchall()
        ]
    return {"ok": True, "chat": chat_id, "totals": totals, "daily": daily, "recent": recent}


async def close() -> None:
    if _http is not None:
        await _http.aclose()
