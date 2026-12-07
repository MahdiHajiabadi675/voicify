import type { Env } from "./env";

/** پیش‌فرض تنظیمات یک کانال تازه */
export const DEFAULTS = {
  mode: "voice",
  voice_id: "auto",
  summarize: 0,
  music: 0,
  edit_updates: 1,
  daily_limit: 0,
  translate: 0,
  enabled: 1,
  convert_mode: "auto",
} as const;

export type ChannelSettings = typeof DEFAULTS & {
  chat_id: number;
  username: string | null;
  title: string | null;
  added_by: number | null;
  created_at?: string;
  updated_at?: string;
};

const SELECT = `SELECT chat_id, username, title, mode, voice_id, summarize, music,
  edit_updates, daily_limit, translate, enabled, convert_mode, added_by, created_at, updated_at
  FROM channels WHERE chat_id = ?`;

function withDefaults(row: Record<string, unknown> | null, chatId: number): ChannelSettings {
  const base: Record<string, unknown> = { chat_id: chatId, username: null, title: null, added_by: null, ...DEFAULTS };
  if (row) Object.assign(base, row);
  return base as ChannelSettings;
}

/** خواندن تنظیمات کانال (در صورت نبود، پیش‌فرض‌ها) */
export async function getChannel(db: D1Database, chatId: number): Promise<ChannelSettings> {
  const row = await db.prepare(SELECT).bind(chatId).first<Record<string, unknown>>();
  return withDefaults(row, chatId);
}

/**
 * ایجاد/به‌روزرسانی تنظیمات کانال.
 * patch فقط کلیدهای مجاز را اعمال می‌کند (لایه امنیتی در برابر ورودی غیرمنتظره).
 */
export async function upsertChannel(
  db: D1Database,
  chatId: number,
  patch: Record<string, unknown>,
  meta: { username?: string | null; title?: string | null; added_by?: number | null } = {}
): Promise<ChannelSettings> {
  const allowed = Object.keys(DEFAULTS);
  const sets: string[] = [];
  const binds: unknown[] = [];

  for (const key of allowed) {
    if (key in patch) {
      sets.push(`${key} = ?`);
      binds.push(typeof patch[key] === "boolean" ? (patch[key] ? 1 : 0) : patch[key]);
    }
  }
  if (meta.username !== undefined) {
    sets.push("username = ?");
    binds.push(meta.username);
  }
  if (meta.title !== undefined) {
    sets.push("title = ?");
    binds.push(meta.title);
  }
  if (meta.added_by !== undefined && meta.added_by !== null) {
    sets.push("added_by = ?");
    binds.push(meta.added_by);
  }

  const exists = await db.prepare("SELECT 1 AS x FROM channels WHERE chat_id = ?").bind(chatId).first();

  if (!exists) {
    await db
      .prepare(
        `INSERT INTO channels (chat_id, username, title, added_by, ${allowed.join(", ")})
         VALUES (?, ?, ?, ?, ${allowed.map(() => "?").join(", ")})`
      )
      .bind(
        chatId,
        meta.username ?? null,
        meta.title ?? null,
        meta.added_by ?? null,
        ...allowed.map((k) => {
          const v = k in patch ? patch[k] : DEFAULTS[k as keyof typeof DEFAULTS];
          return typeof v === "boolean" ? (v ? 1 : 0) : v;
        })
      )
      .run();
  } else if (sets.length) {
    sets.push("updated_at = datetime('now')");
    await db
      .prepare(`UPDATE channels SET ${sets.join(", ")} WHERE chat_id = ?`)
      .bind(...binds, chatId)
      .run();
  }

  return getChannel(db, chatId);
}

/** گزارش وضعیت اجرای یک Job از سمت سرویس پایتون */
export async function reportJob(
  db: D1Database,
  body: {
    id?: string;
    chat_id?: number;
    message_id?: number;
    status?: string;
    engine?: string | null;
    mode?: string;
    voice_file_id?: string | null;
    video_file_id?: string | null;
    chars?: number;
    seconds?: number;
    error?: string | null;
  }
): Promise<void> {
  if (!body.id || !body.chat_id) throw new Error("id و chat_id الزامی است");
  await db
    .prepare(
      `INSERT INTO jobs (id, chat_id, message_id, status, engine, mode, voice_file_id, video_file_id, chars, seconds, error, finished_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
       ON CONFLICT(id) DO UPDATE SET
         status = excluded.status,
         engine = COALESCE(excluded.engine, jobs.engine),
         voice_file_id = COALESCE(excluded.voice_file_id, jobs.voice_file_id),
         video_file_id = COALESCE(excluded.video_file_id, jobs.video_file_id),
         seconds = COALESCE(excluded.seconds, jobs.seconds),
         error = excluded.error,
         finished_at = datetime('now')`
    )
    .bind(
      body.id,
      body.chat_id,
      body.message_id ?? null,
      body.status ?? "done",
      body.engine ?? null,
      body.mode ?? null,
      body.voice_file_id ?? null,
      body.video_file_id ?? null,
      body.chars ?? null,
      body.seconds ?? null,
      body.error ?? null
    )
    .run();

  if (body.status === "done") {
    const day = new Date().toISOString().slice(0, 10);
    await db
      .prepare(
        `INSERT INTO usage_daily (chat_id, day, count) VALUES (?, ?, 1)
         ON CONFLICT(chat_id, day) DO UPDATE SET count = count + 1`
      )
      .bind(body.chat_id, day)
      .run();
    // شمارنده‌ی کل سرویس (برای سقف GLOBAL_DAILY_CAP)
    await db
      .prepare(
        `INSERT INTO usage_daily (chat_id, day, count) VALUES (-1, ?, 1)
         ON CONFLICT(chat_id, day) DO UPDATE SET count = count + 1`
      )
      .bind(day)
      .run();
  }
}

export type { Env };
