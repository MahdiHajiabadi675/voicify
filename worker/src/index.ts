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
      entities: post.entities ?? post.caption_entities ?? [],
      settings: settings as unknown as Record<string, unknown>,
    };
    await env.JOBS.send(payload);
    return json({ ok: true, queued: "post" });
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
