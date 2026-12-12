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
    "convert_mode": "auto",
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
              convert_mode TEXT NOT NULL DEFAULT 'auto',
              added_by    INTEGER,
              updated_at  TEXT
            );
            CREATE TABLE IF NOT EXISTS usage_daily (
              chat_id INTEGER NOT NULL,
              day     TEXT NOT NULL,
              count   INTEGER NOT NULL DEFAULT 0,
              PRIMARY KEY (chat_id, day)
            );
            CREATE TABLE IF NOT EXISTS pending_posts (
              id         INTEGER PRIMARY KEY AUTOINCREMENT,
              chat_id    INTEGER NOT NULL,
              message_id INTEGER NOT NULL,
              text       TEXT,
              opts       TEXT NOT NULL DEFAULT '{}',
              status     TEXT NOT NULL DEFAULT 'waiting',
              created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS digests (
              id         INTEGER PRIMARY KEY AUTOINCREMENT,
              chat_id    INTEGER NOT NULL,
              owner_id   INTEGER NOT NULL,
              message_id INTEGER,
              ids        TEXT NOT NULL DEFAULT '[]',
              selected   TEXT NOT NULL DEFAULT '[]',
              status     TEXT NOT NULL DEFAULT 'open',
              created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS kv (
              k TEXT PRIMARY KEY,
              v TEXT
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
                "INSERT INTO channels (chat_id, username, title, added_by) VALUES (?, ?, ?, ?)",
                (chat_id, (meta or {}).get("username"), (meta or {}).get("title"), (meta or {}).get("added_by")),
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


# کلید شمارشگر کل سرویس در usage_daily (چون chat_id واقعی هیچ‌وقت منفی نیست)
GLOBAL_KEY = -1


async def _worker_get(path: str) -> Any:
    r = await _client().get(
        f"{CFG.worker_api_url}{path}",
        headers={"x-internal-token": CFG.worker_internal_token},
    )
    r.raise_for_status()
    return r.json()


async def _worker_put(path: str, body: dict[str, Any]) -> Any:
    r = await _client().put(
        f"{CFG.worker_api_url}{path}",
        json=body,
        headers={"x-internal-token": CFG.worker_internal_token},
    )
    r.raise_for_status()
    return r.json()


async def get_kv(key: str, default: Any = None) -> Any:
    """تنظیم زنده‌ی سرویس (سقف‌ها، پیام خصوصی).

    ⚠️ در حالت تولید (Actions) SQLite محلی بین اجراها پاک می‌شود؛ پس
    مقدار باید در D1 (Worker) ذخیره شود، وگرنه تغییرات /admin از دست می‌رفت.
    """
    if PRODUCTION_MODE:
        try:
            data = await _worker_get(f"/api/kv/{key}")
            value = data.get("value")
            return default if value is None else value
        except Exception as exc:  # noqa: BLE001
            print(f"[store] خواندن kv از Worker شکست خورد ({key}): {exc}")
            return default

    conn = _db()
    with _lock:
        row = conn.execute("SELECT v FROM kv WHERE k = ?", (key,)).fetchone()
    if row is None or row["v"] is None:
        return default
    try:
        return json.loads(row["v"])
    except (ValueError, TypeError):
        return default


async def set_kv(key: str, value: Any) -> None:
    if PRODUCTION_MODE:
        try:
            await _worker_put(f"/api/kv/{key}", {"value": value})
            return
        except Exception as exc:  # noqa: BLE001
            print(f"[store] نوشتن kv در Worker شکست خورد ({key}): {exc}")

    conn = _db()
    with _lock:
        conn.execute(
            "INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
            (key, json.dumps(value)),
        )
        conn.commit()


def _used(conn: sqlite3.Connection, key: int) -> int:
    row = conn.execute(
        "SELECT count FROM usage_daily WHERE chat_id = ? AND day = ?", (key, _today())
    ).fetchone()
    return int(row["count"]) if row else 0


async def bump_listen(chat_id: int) -> None:
    """شمارنده‌ی کلیک «🔊 بشنو» برای هر کانال/کاربر (تقریبی: خواندن-نوشتن ساده در kv)."""
    try:
        n = int(await get_kv(f"listens:{chat_id}", 0) or 0)
        await set_kv(f"listens:{chat_id}", n + 1)
    except Exception as exc:  # noqa: BLE001
        print(f"[store] شمارنده‌ی بشنو ذخیره نشد: {exc}")


async def listen_count(chat_id: int) -> int:
    try:
        return int(await get_kv(f"listens:{chat_id}", 0) or 0)
    except Exception:  # noqa: BLE001
        return 0


async def used_today(key: int) -> int:
    """تعداد تبدیل‌های امروزِ یک کلید (chat_id کاربر/کانال یا GLOBAL_KEY)."""
    if PRODUCTION_MODE:
        try:
            data = await _worker_get(f"/api/usage/{key}")
            return int(data.get("count", 0))
        except Exception as exc:  # noqa: BLE001
            print(f"[store] خواندن مصرف از Worker شکست خورد ({key}): {exc}")
            return 0
    conn = _db()
    with _lock:
        return _used(conn, key)


async def reserve(pairs: list[tuple[int, int]]) -> int | None:
    """بررسی سهمیه‌ها قبل از شروع کار.

    برمی‌گرداند: None = جا هست؛ اندیس اولین سقفِ پر (۰ = کاربر/کانال، ۱ = کل سرویس).
    سقف ۰ یعنی نامحدود.

    ⚠️ در حالت تولید مصرف فقط بعد از موفقیت (از طریق reportJob در Worker) ثبت
    می‌شود، پس سقف نرم است: چند پیامِ هم‌زمان ممکن است کمی از سقف رد شوند.
    برای سهمیه‌های سخت‌گیرانه باید رزرو در Worker/Durable Object انجام شود.
    """
    if PRODUCTION_MODE:
        for i, (key, limit) in enumerate(pairs):
            if limit and limit > 0 and await used_today(key) >= limit:
                return i
        return None

    conn = _db()
    with _lock:
        for i, (key, limit) in enumerate(pairs):
            if limit and limit > 0 and _used(conn, key) >= limit:
                return i
        for key, limit in pairs:
            if not (limit and limit > 0):
                continue
            if _used(conn, key):
                conn.execute(
                    "UPDATE usage_daily SET count = count + 1 WHERE chat_id = ? AND day = ?",
                    (key, _today()),
                )
            else:
                conn.execute(
                    "INSERT INTO usage_daily (chat_id, day, count) VALUES (?, ?, 1)",
                    (key, _today()),
                )
        conn.commit()
    return None


async def admin_overview() -> dict[str, Any]:
    """خلاصه‌ی سرویس برای پنل ادمین.

    در حالت تولید، شمارش کانال/کاربر در D1 است و از اینجا در دسترس نیست؛
    مقدارهای ناموجود None برمی‌گردند.
    """
    global_today = await used_today(GLOBAL_KEY)
    if PRODUCTION_MODE:
        return {"global_today": global_today, "channels": None,
                "jobs_total": None, "jobs_failed": None, "users_today": None}

    conn = _db()
    with _lock:
        channels = conn.execute("SELECT COUNT(*) c FROM channels").fetchone()["c"]
        jobs_total = conn.execute("SELECT COUNT(*) c FROM jobs").fetchone()["c"]
        jobs_failed = conn.execute(
            "SELECT COUNT(*) c FROM jobs WHERE status = 'failed'"
        ).fetchone()["c"]
        users_today = conn.execute(
            "SELECT COUNT(*) c FROM usage_daily WHERE day = ? AND chat_id > 0",
            (_today(),),
        ).fetchone()["c"]
    return {
        "channels": int(channels),
        "jobs_total": int(jobs_total),
        "jobs_failed": int(jobs_failed),
        "users_today": int(users_today),
        "global_today": global_today,
    }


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


# ─────────────────────────────────────────────────────────────
# ۳) صف پست‌های منتظر تصمیم و خلاصه‌ی پرسش (حالت convert_mode = digest)
# ─────────────────────────────────────────────────────────────

async def _api(method: str, path: str, body: dict[str, Any] | None = None, params: dict[str, Any] | None = None) -> Any:
    r = await _client().request(
        method,
        f"{CFG.worker_api_url}{path}",
        json=body,
        params=params,
        headers={"x-internal-token": CFG.worker_internal_token},
    )
    r.raise_for_status()
    return r.json()


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = {k: row[k] for k in row.keys()}
    for key in ("ids", "selected", "opts"):
        if key in d and isinstance(d[key], str):
            try:
                d[key] = json.loads(d[key])
            except ValueError:
                d[key] = [] if key != "opts" else {}
    return d


async def queue_add(chat_id: int, message_id: int, text: str, opts: dict[str, Any]) -> None:
    if PRODUCTION_MODE:
        await _api("POST", "/api/pending", {"chat_id": chat_id, "message_id": message_id, "text": text, "opts": opts})
        return
    conn = _db()
    with _lock:
        conn.execute(
            "INSERT INTO pending_posts (chat_id, message_id, text, opts) VALUES (?, ?, ?, ?)",
            (chat_id, message_id, text, json.dumps(opts)),
        )
        conn.commit()


async def queue_list(chat_id: int, status: str = "waiting") -> list[dict[str, Any]]:
    if PRODUCTION_MODE:
        data = await _api("GET", "/api/pending", params={"status": status, "chat": chat_id})
        return [_row_dict(i) for i in data.get("items", [])]
    conn = _db()
    with _lock:
        rows = conn.execute(
            "SELECT * FROM pending_posts WHERE chat_id = ? AND status = ? ORDER BY id", (chat_id, status)
        ).fetchall()
    return [_row(r) for r in rows]  # type: ignore[misc]


async def queue_chats(status: str = "waiting") -> list[int]:
    if PRODUCTION_MODE:
        data = await _api("GET", "/api/pending/chats", params={"status": status})
        return [int(c) for c in data.get("chats", [])]
    conn = _db()
    with _lock:
        rows = conn.execute("SELECT DISTINCT chat_id FROM pending_posts WHERE status = ?", (status,)).fetchall()
    return [int(r["chat_id"]) for r in rows]


async def queue_get(pid: int) -> dict[str, Any] | None:
    if PRODUCTION_MODE:
        data = await _api("GET", f"/api/pending/{pid}")
        return _row_dict(data.get("item")) if data.get("item") else None
    conn = _db()
    with _lock:
        return _row(conn.execute("SELECT * FROM pending_posts WHERE id = ?", (pid,)).fetchone())


async def queue_set(pid: int, status: str) -> None:
    """وضعیت پست را عوض می‌کند؛ برای وضعیت نهایی متن هم پاک می‌شود."""
    if PRODUCTION_MODE:
        await _api("PUT", f"/api/pending/{pid}", {"status": status})
        return
    conn = _db()
    with _lock:
        if status in ("done", "dropped"):
            conn.execute("UPDATE pending_posts SET status = ?, text = NULL WHERE id = ?", (status, pid))
        else:
            conn.execute("UPDATE pending_posts SET status = ? WHERE id = ?", (status, pid))
        conn.commit()


async def queue_schedule(pid: int, run_at: str) -> None:
    """پست را برای ساعت run_at (UTC، قالب YYYY-MM-DD HH:MM:SS) نگه می‌دارد."""
    if PRODUCTION_MODE:
        await _api("PUT", f"/api/pending/{pid}", {"status": "scheduled", "run_at": run_at})
        return
    conn = _db()
    with _lock:
        conn.execute(
            "UPDATE pending_posts SET status = 'scheduled', opts = json_set(opts, '$.run_at', ?) WHERE id = ?",
            (run_at, pid),
        )
        conn.commit()


async def queue_due(now: str) -> list[dict[str, Any]]:
    """پست‌های زمان‌بندی‌شده‌ای که موعدشان رسیده است."""
    if PRODUCTION_MODE:
        data = await _api("GET", "/api/pending/due", params={"now": now})
        return [_row_dict(i) for i in data.get("items", [])]
    conn = _db()
    with _lock:
        rows = conn.execute(
            "SELECT * FROM pending_posts WHERE status = 'scheduled' "
            "AND json_extract(opts, '$.run_at') <= ? ORDER BY id",
            (now,),
        ).fetchall()
    return [_row(r) for r in rows]  # type: ignore[misc]


async def channel_activity(days: int = 7) -> list[dict[str, Any]]:
    """آمار هر کانال: مالک، عنوان، حالت تبدیل، تعداد موفق/ناموفق در days روز اخیر و آخرین فعالیت."""
    if PRODUCTION_MODE:
        data = await _api("GET", "/api/activity", params={"days": days})
        return list(data.get("items", []))
    conn = _db()
    with _lock:
        rows = conn.execute(
            """SELECT c.chat_id, c.title, c.added_by AS owner_id, c.convert_mode,
                 (SELECT COUNT(*) FROM jobs j WHERE j.chat_id = c.chat_id AND j.status = 'done'
                    AND j.created_at >= datetime('now', ?)) AS done,
                 (SELECT COUNT(*) FROM jobs j WHERE j.chat_id = c.chat_id AND j.status = 'failed'
                    AND j.created_at >= datetime('now', ?)) AS failed,
                 (SELECT MAX(created_at) FROM jobs j WHERE j.chat_id = c.chat_id) AS last_at
               FROM channels c""",
            (f"-{days} days", f"-{days} days"),
        ).fetchall()
    return [dict(r) for r in rows]


async def queue_expire(minutes: int) -> None:
    if PRODUCTION_MODE:
        await _api("POST", "/api/pending/expire", params={"min": minutes})
        return
    conn = _db()
    with _lock:
        conn.execute(
            "UPDATE pending_posts SET status = 'dropped', text = NULL WHERE status = 'waiting' "
            "AND created_at < datetime('now', ?)",
            (f"-{minutes} minutes",),
        )
        conn.commit()


async def digest_create(chat_id: int, owner_id: int, ids: list[int]) -> int | None:
    if PRODUCTION_MODE:
        data = await _api("POST", "/api/digests", {"chat_id": chat_id, "owner_id": owner_id, "ids": ids})
        return data.get("id")
    conn = _db()
    with _lock:
        cur = conn.execute(
            "INSERT INTO digests (chat_id, owner_id, ids) VALUES (?, ?, ?)",
            (chat_id, owner_id, json.dumps(ids)),
        )
        conn.commit()
        return int(cur.lastrowid or 0) or None


async def digest_get(did: int) -> dict[str, Any] | None:
    if PRODUCTION_MODE:
        data = await _api("GET", f"/api/digests/{did}")
        return _row_dict(data.get("item")) if data.get("item") else None
    conn = _db()
    with _lock:
        return _row(conn.execute("SELECT * FROM digests WHERE id = ?", (did,)).fetchone())


async def digest_list(status: str = "open") -> list[dict[str, Any]]:
    if PRODUCTION_MODE:
        data = await _api("GET", "/api/digests", params={"status": status})
        return [_row_dict(i) for i in data.get("items", [])]
    conn = _db()
    with _lock:
        rows = conn.execute("SELECT * FROM digests WHERE status = ? ORDER BY id", (status,)).fetchall()
    return [_row(r) for r in rows]  # type: ignore[misc]


async def digest_last_at(chat_id: int) -> str | None:
    if PRODUCTION_MODE:
        data = await _api("GET", "/api/digests/last", params={"chat": chat_id})
        return data.get("created_at")
    conn = _db()
    with _lock:
        row = conn.execute(
            "SELECT created_at FROM digests WHERE chat_id = ? ORDER BY id DESC LIMIT 1", (chat_id,)
        ).fetchone()
    return row["created_at"] if row else None


async def digest_update(did: int, **fields: Any) -> None:
    if PRODUCTION_MODE:
        await _api("PUT", f"/api/digests/{did}", fields)
        return
    conn = _db()
    with _lock:
        for key, value in fields.items():
            if key in ("status", "message_id"):
                conn.execute(f"UPDATE digests SET {key} = ? WHERE id = ?", (value, did))
            elif key == "selected":
                conn.execute("UPDATE digests SET selected = ? WHERE id = ?", (json.dumps(value), did))
        conn.commit()


def _row_dict(d: dict[str, Any] | None) -> dict[str, Any]:
    d = dict(d or {})
    for key in ("ids", "selected"):
        if isinstance(d.get(key), str):
            try:
                d[key] = json.loads(d[key])
            except ValueError:
                d[key] = []
    if isinstance(d.get("opts"), str):
        try:
            d["opts"] = json.loads(d["opts"])
        except ValueError:
            d["opts"] = {}
    return d
