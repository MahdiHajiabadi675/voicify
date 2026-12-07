-- Voicify - D1 schema
-- اجرا: wrangler d1 execute voicify --remote --file=./schema.sql

-- تنظیمات هر کانال (مصدر حقیقت برای تنظیمات = D1)
CREATE TABLE IF NOT EXISTS channels (
  chat_id      INTEGER PRIMARY KEY,          -- آیدی عددی کانال
  username     TEXT,                         -- @username (ممکن نباشد)
  title        TEXT,                         -- عنوان کانال
  mode         TEXT    NOT NULL DEFAULT 'voice',   -- voice | video | both
  voice_id     TEXT    NOT NULL DEFAULT 'auto',    -- auto | fa-dilara | fa-dilara-slow | fa-dilara-deep | fa-farid | en-aria | en-guy
  summarize    INTEGER NOT NULL DEFAULT 0,   -- 0/1 خلاصه‌سازی متن بلند
  music        INTEGER NOT NULL DEFAULT 0,    -- 0/1 موسیقی پس‌زمینه
  edit_updates INTEGER NOT NULL DEFAULT 1,    -- 0/1 بازتولید صدا هنگام ادیت پست
  daily_limit  INTEGER NOT NULL DEFAULT 0,   -- 0 = نامحدود
  translate    INTEGER NOT NULL DEFAULT 0,   -- 0/1 نسخه انگلیسی (فاز بعدی)
  enabled      INTEGER NOT NULL DEFAULT 1,   -- 0/1 فعال بودن ربات برای کانال
  added_by     INTEGER,                      -- آیدی ادمینی که ربات را اضافه کرد
  created_at   TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- گزارش وضعیت Job ها از سمت سرویس پایتون (برای آمار و دیباگ)
CREATE TABLE IF NOT EXISTS jobs (
  id             TEXT PRIMARY KEY,
  chat_id        INTEGER,
  message_id     INTEGER,
  status         TEXT,                       -- queued | running | done | failed
  engine         TEXT,                       -- edge | gtts | piper
  mode           TEXT,
  voice_file_id  TEXT,
  video_file_id  TEXT,
  chars          INTEGER,
  seconds        REAL,
  error          TEXT,
  created_at     TEXT NOT NULL DEFAULT (datetime('now')),
  finished_at    TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_chat ON jobs(chat_id, created_at DESC);

-- جلوگیری از پردازش دوباره آپدیت‌های تکراری (تلگرام در صورت timeout دوباره می‌فرستد)
CREATE TABLE IF NOT EXISTS updates (
  update_id INTEGER PRIMARY KEY,
  seen_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- آمار روزانه هر کانال (تعداد تبدیل‌ها)
CREATE TABLE IF NOT EXISTS usage_daily (
  chat_id INTEGER NOT NULL,
  day     TEXT    NOT NULL,                  -- YYYY-MM-DD
  count   INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (chat_id, day)
);

-- حالت «خلاصه‌ی پرسش»: پست‌های جدیدِ منتظرِ تصمیم مالک
-- (هر متن فقط تا ۳ ساعت نگه داشته می‌شود و بعد پاک می‌شود)
ALTER TABLE channels ADD COLUMN convert_mode TEXT NOT NULL DEFAULT 'auto';

CREATE TABLE IF NOT EXISTS pending_posts (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id     INTEGER NOT NULL,
  message_id  INTEGER NOT NULL,
  text        TEXT,
  opts        TEXT NOT NULL DEFAULT '{}',
  status      TEXT NOT NULL DEFAULT 'waiting',   -- waiting | done | dropped
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_pending_status ON pending_posts(status, chat_id);

CREATE TABLE IF NOT EXISTS digests (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  chat_id     INTEGER NOT NULL,
  owner_id    INTEGER NOT NULL,
  message_id  INTEGER,                            -- پیام خصوصی خلاصه در چت مالک
  ids         TEXT NOT NULL DEFAULT '[]',         -- شناسه‌ی پست‌های منتظر
  selected    TEXT NOT NULL DEFAULT '[]',         -- انتخاب فعلی مالک
  status      TEXT NOT NULL DEFAULT 'open',       -- open | done | expired
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- تنظیمات زنده‌ی سرویس (سقف‌ها، پیام خصوصی) — از پنل /admin تغییر می‌کند
CREATE TABLE IF NOT EXISTS kv (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL
);
