import { handlePublic } from "./public";
import type { Env, JobPayload, Update } from "./env";
import { getChannel, upsertChannel, reportJob } from "./settings";
import { bodyOf, looksLikeCommand } from "./telegram";
import { forwardBatch } from "./queue";

/**
 * Voicify Worker — لایه ترافیک
 *
 * جریان:
 *   تلگرام → POST /telegram/webhook (اعتبارسنجی + dedupe)
 *          → صف (Queue) با تنظیمات کانال از D1
 *          → سرویس پایتون (/internal/job)
 *
 * همچنین API داخلی برای سرویس پایتون:
 *   GET/PUT /api/channels/:chatId  → تنظیمات کانال
 *   POST /internal/reports          → گزارش وضعیت Job
 */

function json(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

/** اعتبارسنجی secret_token تلگرام */
function verifyTelegram(request: Request, env: Env): boolean {
  const expected = env.TELEGRAM_WEBHOOK_SECRET;
  if (!expected) return false; // اگر تنظیم نشده، وب‌هوک بسته است
  const got = request.headers.get("x-telegram-bot-api-secret-token");
  return !!got && got === expected;
}

/** اعتبارسنجی توکن داخلی (سرویس پایتون → Worker) */
function verifyInternal(request: Request, env: Env): boolean {
  const expected = env.INTERNAL_TOKEN;
  if (!expected) return false;
  const got = request.headers.get("x-internal-token");
  return !!got && got === expected;
}

/** دریافت آپدیت تلگرام و تبدیل به Job */
async function onWebhook(request: Request, env: Env): Promise<Response> {
  if (!verifyTelegram(request, env)) {
    return json({ ok: false, error: "unauthorized" }, 401);
  }

  let update: Update;
  try {
    update = (await request.json()) as Update;
  } catch {
    return json({ ok: false, error: "bad_json" }, 400);
  }

  // ── جلوگیری از پردازش تکراری (تلگرام در صورت کندی webhook را دوباره می‌فرستد) ──
  try {
    await env.DB.prepare("INSERT OR IGNORE INTO updates (update_id) VALUES (?)")
      .bind(update.update_id)
      .run();
  } catch (err) {
    console.error("dedupe insert failed:", err);
  }

  const post = update.channel_post ?? update.edited_channel_post;
  const isEdit = !!update.edited_channel_post;

  // ── پست کانال (یا ادیت آن) ──
  if (post) {
    const chat = post.chat;
    const settings = await getChannel(env.DB, chat.id);
    const text = bodyOf(post);

    // دستورات ربات (مثل /settings) همیشه فوروارد می‌شوند، حتی اگر ربات برای کانال غیرفعال باشد
    if (looksLikeCommand(text)) {
      const payload: JobPayload = {
        kind: "post",
        edit: isEdit,
        chat,
        from: post.from,
        message_id: post.message_id,
        text,
        entities: post.entities ?? post.caption_entities ?? [],
        settings: settings as unknown as Record<string, unknown>,
      };
      await env.JOBS.send(payload);
      return json({ ok: true, queued: "command" });
    }

    if (!settings.enabled) return json({ ok: true, skipped: "disabled" });
    if (isEdit && !settings.edit_updates) return json({ ok: true, skipped: "edit_updates_off" });
    if (!text.trim()) return json({ ok: true, skipped: "no_text" }); // مثلاً عکس بدون کپشن

    const payload: JobPayload = {
      kind: "post",
      edit: isEdit,
      chat,
      from: post.from,
      message_id: post.message_id,
      text,
      photo_file_id: post.photo?.length ? post.photo[post.photo.length - 1].file_id : undefined,
      entities: post.entities ?? post.caption_entities ?? [],
      settings: settings as unknown as Record<string, unknown>,
    };
    await env.JOBS.send(payload);
    return json({ ok: true, queued: "post" });
  }

  // ── بات به کانال/گروه اضافه یا ادمین شد → چک‌لیست راه‌اندازی برای مالک ──
  const mcm = (update as { my_chat_member?: { chat: { id: number; type: string; title?: string }; from: { id: number }; new_chat_member: { status: string } } }).my_chat_member;
  if (mcm) {
    if (["administrator", "member"].includes(mcm.new_chat_member.status)) {
      const payload: JobPayload = {
        kind: "setup",
        chat: mcm.chat,
        from: mcm.from,
        message_id: undefined,
        text: "",
        entities: [],
        settings: {},
      };
      await env.JOBS.send(payload);
      return json({ ok: true, queued: "setup" });
    }
    return json({ ok: true, skipped: "membership_left" });
  }

  // ── پیام خصوصی به ربات (راهنما و پشتیبانی) ──
  const msg = update.message;
  if (msg && msg.chat.type === "private") {
    const settings = await getChannel(env.DB, msg.chat.id);
    const payload: JobPayload = {
      kind: "post",
      edit: false,
      chat: msg.chat,
      from: msg.from,
      message_id: msg.message_id,
      text: msg.text ?? msg.caption ?? "",
      entities: msg.entities ?? msg.caption_entities ?? [],
      settings: settings as unknown as Record<string, unknown>,
    };
    await env.JOBS.send(payload);
    return json({ ok: true, queued: "private" });
  }

  // ── کلیک روی دکمه‌های شیشه‌ای پنل تنظیمات ──
  const cb = update.callback_query;
  if (cb) {
    const chat = cb.message?.chat;
    const settings = chat ? await getChannel(env.DB, chat.id) : undefined;
    const payload: JobPayload = {
      kind: "callback",
      callback_id: cb.id,
      from: cb.from,
      chat: chat ?? { id: cb.from.id, type: "private" },
      message_id: cb.message?.message_id,
      text: cb.message?.text ?? "",
      data: cb.data ?? "",
      settings: settings as unknown as Record<string, unknown>,
    };
    await env.JOBS.send(payload);
    return json({ ok: true, queued: "callback" });
  }

  // آپدیت‌های دیگر (عضویت، پیام گروه و…) نادیده گرفته می‌شوند
  return json({ ok: true, skipped: "ignored_update" });
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    try {
      // ── سلامت‌سنجی ──
      if (request.method === "GET" && (url.pathname === "/" || url.pathname === "/healthz")) {
        return json({ ok: true, service: "voicify-worker" });
      }

      // ── مسیرهای عمومی: صدا، فید RSS، صفحه‌ی پخش ──
      const pub = await handlePublic(request, env, url);
      if (pub) return pub;

      // ── وب‌هوک تلگرام ──
      if (request.method === "POST" && url.pathname === "/telegram/webhook") {
        return await onWebhook(request, env);
      }

      // ── API داخلی (فقط با INTERNAL_TOKEN) ──
      if (verifyInternal(request, env)) {
        if (request.method === "POST" && url.pathname === "/internal/reports") {
          const body = (await request.json()) as Parameters<typeof reportJob>[1];
          await reportJob(env.DB, body);
          return json({ ok: true });
        }

        // ── صف پست‌ها و خلاصه‌ی پرسش (حالت convert_mode = digest) ──
        if (url.pathname === "/api/pending" && request.method === "POST") {
          const b = (await request.json()) as { chat_id: number; message_id: number; text: string; opts?: unknown };
          const r = await env.DB.prepare(
            "INSERT INTO pending_posts (chat_id, message_id, text, opts) VALUES (?, ?, ?, ?) RETURNING id"
          )
            .bind(b.chat_id, b.message_id, b.text, JSON.stringify(b.opts ?? {}))
            .first<{ id: number }>();
          return json({ ok: true, id: r?.id ?? null });
        }
        if (url.pathname === "/api/pending/chats" && request.method === "GET") {
          const status = url.searchParams.get("status") ?? "waiting";
          const rows = await env.DB.prepare("SELECT DISTINCT chat_id FROM pending_posts WHERE status = ?")
            .bind(status)
            .all<{ chat_id: number }>();
          return json({ chats: (rows.results ?? []).map((r) => r.chat_id) });
        }
        if (url.pathname === "/api/pending/expire" && request.method === "POST") {
          const minutes = Number(url.searchParams.get("min") ?? "180");
          await env.DB.prepare(
            "UPDATE pending_posts SET status = 'dropped', text = NULL WHERE status = 'waiting' AND created_at < datetime('now', ?)"
          )
            .bind(`-${minutes} minutes`)
            .run();
          return json({ ok: true });
        }
        // فعالیت کانال‌ها برای گزارش هفتگی و هشدار سکوت (مالک، آمار اخیر، آخرین فعالیت)
        if (url.pathname === "/api/activity" && request.method === "GET") {
          const days = Math.min(90, Math.max(1, Number(url.searchParams.get("days") ?? "7")));
          const win = `-${days} days`;
          const rows = await env.DB.prepare(
            `SELECT c.chat_id, c.title, c.added_by AS owner_id, c.convert_mode,
               (SELECT COUNT(*) FROM jobs j WHERE j.chat_id = c.chat_id AND j.status = 'done' AND j.created_at >= datetime('now', ?)) AS done,
               (SELECT COUNT(*) FROM jobs j WHERE j.chat_id = c.chat_id AND j.status = 'failed' AND j.created_at >= datetime('now', ?)) AS failed,
               (SELECT MAX(created_at) FROM jobs j WHERE j.chat_id = c.chat_id) AS last_at
             FROM channels c`
          )
            .bind(win, win)
            .all();
          return json({ items: rows.results ?? [] });
        }
        if (url.pathname === "/api/pending/due" && request.method === "GET") {
          const now = url.searchParams.get("now") ?? "";
          const rows = await env.DB.prepare(
            "SELECT id, chat_id, message_id, text, opts, status FROM pending_posts WHERE status = 'scheduled' AND json_extract(opts, '$.run_at') <= ? ORDER BY id"
          )
            .bind(now)
            .all();
          return json({ items: rows.results ?? [] });
        }
        const pm = url.pathname.match(/^\/api\/pending\/(\d+)$/);
        if (pm) {
          const id = Number(pm[1]);
          if (request.method === "GET") {
            const row = await env.DB.prepare(
              "SELECT id, chat_id, message_id, text, opts, status FROM pending_posts WHERE id = ?"
            )
              .bind(id)
              .first();
            return json({ item: row ?? null });
          }
          if (request.method === "PUT") {
            const b = (await request.json()) as { status: string; run_at?: string };
            if (b.status === "scheduled" && b.run_at) {
              await env.DB.prepare("UPDATE pending_posts SET status = 'scheduled', opts = json_set(opts, '$.run_at', ?) WHERE id = ?")
                .bind(b.run_at, id)
                .run();
              return json({ ok: true });
            }
            const final = b.status === "done" || b.status === "dropped";
            await env.DB.prepare(
              `UPDATE pending_posts SET status = ?${final ? ", text = NULL" : ""} WHERE id = ?`
            )
              .bind(b.status, id)
              .run();
            return json({ ok: true });
          }
        }
        if (url.pathname === "/api/pending" && request.method === "GET") {
          const status = url.searchParams.get("status") ?? "waiting";
          const chat = Number(url.searchParams.get("chat") ?? "0");
          const rows = await env.DB.prepare(
            "SELECT id, chat_id, message_id, text, opts, status, created_at FROM pending_posts WHERE status = ? AND chat_id = ? ORDER BY id"
          )
            .bind(status, chat)
            .all();
          return json({ items: rows.results ?? [] });
        }

        if (url.pathname === "/api/digests" && request.method === "POST") {
          const b = (await request.json()) as { chat_id: number; owner_id: number; ids: number[] };
          const r = await env.DB.prepare(
            "INSERT INTO digests (chat_id, owner_id, ids) VALUES (?, ?, ?) RETURNING id"
          )
            .bind(b.chat_id, b.owner_id, JSON.stringify(b.ids))
            .first<{ id: number }>();
          return json({ ok: true, id: r?.id ?? null });
        }
        if (url.pathname === "/api/digests" && request.method === "GET") {
          const status = url.searchParams.get("status") ?? "open";
          const rows = await env.DB.prepare("SELECT * FROM digests WHERE status = ? ORDER BY id")
            .bind(status)
            .all();
          return json({ items: rows.results ?? [] });
        }
        if (url.pathname === "/api/digests/last" && request.method === "GET") {
          const chat = Number(url.searchParams.get("chat") ?? "0");
          const row = await env.DB.prepare(
            "SELECT created_at FROM digests WHERE chat_id = ? ORDER BY id DESC LIMIT 1"
          )
            .bind(chat)
            .first<{ created_at: string }>();
          return json({ created_at: row?.created_at ?? null });
        }
        const dm = url.pathname.match(/^\/api\/digests\/(\d+)$/);
        if (dm) {
          const id = Number(dm[1]);
          if (request.method === "GET") {
            const row = await env.DB.prepare("SELECT * FROM digests WHERE id = ?").bind(id).first();
            return json({ item: row ?? null });
          }
          if (request.method === "PUT") {
            const b = (await request.json()) as {
              status?: string;
              message_id?: number;
              selected?: number[];
            };
            const sets: string[] = [];
            const binds: unknown[] = [];
            if (b.status !== undefined) { sets.push("status = ?"); binds.push(b.status); }
            if (b.message_id !== undefined) { sets.push("message_id = ?"); binds.push(b.message_id); }
            if (b.selected !== undefined) { sets.push("selected = ?"); binds.push(JSON.stringify(b.selected)); }
            if (sets.length) {
              await env.DB.prepare(`UPDATE digests SET ${sets.join(", ")} WHERE id = ?`)
                .bind(...binds, id)
                .run();
            }
            return json({ ok: true });
          }
        }

        // تنظیمات زنده (مثلاً سقف‌ها و پیام خصوصی از پنل /admin)
        const kvm = url.pathname.match(/^\/api\/kv\/([\w-]{1,64})$/);
        if (kvm) {
          const key = kvm[1];
          if (request.method === "GET") {
            const row = await env.DB.prepare("SELECT v FROM kv WHERE k = ?")
              .bind(key)
              .first<{ v: string }>();
            return json({ value: row ? JSON.parse(row.v) : null });
          }
          if (request.method === "PUT" || request.method === "POST") {
            const body = (await request.json()) as { value: unknown };
            const v = JSON.stringify(body.value ?? null);
            await env.DB.prepare(
              `INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v`
            )
              .bind(key, v)
              .run();
            return json({ ok: true, value: body.value ?? null });
          }
        }

        // مصرف امروز یک کلید (chat_id کاربر/کانال، یا -1 برای کل سرویس)
        const um = url.pathname.match(/^\/api\/usage\/(-?\d+)$/);
        if (um && request.method === "GET") {
          const day = new Date().toISOString().slice(0, 10);
          const row = await env.DB.prepare(
            "SELECT count FROM usage_daily WHERE chat_id = ? AND day = ?"
          )
            .bind(Number(um[1]), day)
            .first<{ count: number }>();
          return json({ count: row?.count ?? 0 });
        }

        // آمار: مجموع، روزانه، و آخرین تبدیل‌ها (-1 یا 0 = کل سرویس)
        if (url.pathname === "/api/stats" && request.method === "GET") {
          const chat = Number(url.searchParams.get("chat") ?? "0");
          const days = Math.min(90, Math.max(1, Number(url.searchParams.get("days") ?? "14")));
          const where = chat > 0 ? "WHERE chat_id = ?" : "";
          const bind = chat > 0 ? [chat] : [];
          const totals = await env.DB.prepare(
            `SELECT COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS done,
                    COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
             FROM jobs ${where}`
          )
            .bind(...bind)
            .first();
          const daily = await env.DB.prepare(
            `SELECT day, count FROM usage_daily ${chat > 0 ? "WHERE chat_id = ?" : "WHERE chat_id = -1"}
             ORDER BY day DESC LIMIT ?`
          )
            .bind(...(chat > 0 ? [chat, days] : [days]))
            .all();
          const recent = await env.DB.prepare(
            `SELECT status, mode, engine, chars, seconds, error, message_id, created_at, finished_at
             FROM jobs ${where} ORDER BY created_at DESC LIMIT 12`
          )
            .bind(...bind)
            .all();
          return json({
            ok: true,
            chat,
            totals,
            daily: daily.results ?? [],
            recent: recent.results ?? [],
          });
        }

        const m = url.pathname.match(/^\/api\/channels\/(-?\d+)$/);
        if (m) {
          const chatId = Number(m[1]);
          if (request.method === "GET") {
            return json(await getChannel(env.DB, chatId));
          }
          if (request.method === "PUT" || request.method === "POST") {
            const patch = (await request.json()) as Record<string, unknown>;
            const meta = {
              username: typeof patch.__username === "string" ? patch.__username : undefined,
              title: typeof patch.__title === "string" ? patch.__title : undefined,
              added_by: typeof patch.__added_by === "number" ? patch.__added_by : undefined,
            };
            delete patch.__username;
            delete patch.__title;
            delete patch.__added_by;
            const result = await upsertChannel(env.DB, chatId, patch, meta);
            return json(result);
          }
        }
      }

      return json({ ok: false, error: "not_found" }, 404);
    } catch (err) {
      console.error("worker error:", err);
      return json({ ok: false, error: String(err) }, 500);
    }
  },

  /** مصرف‌کننده صف → فوروارد به سرویس پایتون */
  async queue(batch: MessageBatch<JobPayload>, env: Env): Promise<void> {
    await forwardBatch(batch, env);
  },
};
