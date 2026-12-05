/**
 * ══════════════════════════════════════════════════════════════
 *  Voicify Worker — نسخه تک‌فایل (بدون npm / بدون build)
 *
 *  این فایل را در داشبورد Cloudflare → Workers & Pages → Create
 *  → Edit code، مستقیم paste کنید.
 *
 *  کارها:
 *   ۱) دریافت وب‌هوک تلگرام + اعتبارسنجی secret
 *   ۲) خواندن/نوشتن تنظیمات کانال در D1
 *   ۳) صف کردن Job و فرستادن به سرویس پایتون
 *
 *  نیازمندی‌ها (در داشبورد ساخته شوند):
 *   • D1 database به نام voicify   → binding با نام: DB
 *   • Queue به نام voicify-jobs    → binding با نام: JOBS
 *   • Variable : SERVICE_URL       = آدرس سرویس پایتون (حالت جایگزین)
 *   • Variable : GITHUB_REPO       = "کاربر/مخزن"   ← مسیر اصلی
 *   • Secret   : GITHUB_TOKEN      = توکن GitHub با دسترسی Actions dispatch
 *   • Secret   : TELEGRAM_WEBHOOK_SECRET
 *   • Secret   : INTERNAL_TOKEN
 * ══════════════════════════════════════════════════════════════
 */

// پیش‌فرض تنظیمات هر کانال (باید با service/app/store.py هماهنگ بماند)
const DEFAULTS = {
  mode: "voice",
  voice_id: "auto",
  summarize: 0,
  music: 0,
  edit_updates: 1,
  daily_limit: 0,
  translate: 0,
  enabled: 1,
};

const CHANNEL_COLS = [
  "mode",
  "voice_id",
  "summarize",
  "music",
  "edit_updates",
  "daily_limit",
  "translate",
  "enabled",
];

const SELECT_SQL = `SELECT chat_id, username, title, mode, voice_id, summarize, music,
  edit_updates, daily_limit, translate, enabled, added_by, created_at, updated_at
  FROM channels WHERE chat_id = ?`;

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

function verifyHeader(request, env, name) {
  const expected = env[name];
  if (!expected) return false; // اگر تنظیم نشده، بسته است (ایمن)
  return request.headers.get(name === "TELEGRAM_WEBHOOK_SECRET"
    ? "x-telegram-bot-api-secret-token"
    : "x-internal-token") === expected;
}

function withDefaults(row, chatId) {
  const base = {
    chat_id: chatId,
    username: null,
    title: null,
    added_by: null,
    ...DEFAULTS,
  };
  if (row) Object.assign(base, row);
  return base;
}

async function getChannel(env, chatId) {
  try {
    const row = await env.DB.prepare(SELECT_SQL).bind(chatId).first();
    return withDefaults(row, chatId);
  } catch (e) {
    // اگر جدول هنوز ساخته نشده، کل وب‌هوک 500 نشود — با پیش‌فرض‌ها ادامه بده
    console.error("getChannel:", e);
    return withDefaults(null, chatId);
  }
}

async function upsertChannel(env, chatId, patch, meta = {}) {
  const sets = [];
  const binds = [];

  for (const key of CHANNEL_COLS) {
    if (key in patch) {
      sets.push(`${key} = ?`);
      binds.push(typeof patch[key] === "boolean" ? (patch[key] ? 1 : 0) : patch[key]);
    }
  }
  if (typeof meta.username === "string") {
    sets.push("username = ?");
    binds.push(meta.username);
  }
  if (typeof meta.title === "string") {
    sets.push("title = ?");
    binds.push(meta.title);
  }
  if (typeof meta.added_by === "number") {
    sets.push("added_by = ?");
    binds.push(meta.added_by);
  }

  const exists = await env.DB.prepare("SELECT 1 AS x FROM channels WHERE chat_id = ?")
    .bind(chatId)
    .first();

  if (!exists) {
    await env.DB.prepare(
      `INSERT INTO channels (chat_id, username, title, added_by, ${CHANNEL_COLS.join(", ")})
       VALUES (?, ?, ?, ?, ${CHANNEL_COLS.map(() => "?").join(", ")})`
    )
      .bind(
        chatId,
        meta.username ?? null,
        meta.title ?? null,
        meta.added_by ?? null,
        ...CHANNEL_COLS.map((k) => (k in patch ? patch[k] : DEFAULTS[k]))
      )
      .run();
  } else if (sets.length) {
    sets.push("updated_at = datetime('now')");
    await env.DB.prepare(`UPDATE channels SET ${sets.join(", ")} WHERE chat_id = ?`)
      .bind(...binds, chatId)
      .run();
  }

  return getChannel(env, chatId);
}

async function reportJob(env, body) {
  if (!body || !body.id || !body.chat_id) throw new Error("id و chat_id الزامی است");
  await env.DB.prepare(
    `INSERT INTO jobs (id, chat_id, message_id, status, engine, mode, voice_file_id,
       video_file_id, chars, seconds, error, finished_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
     ON CONFLICT(id) DO UPDATE SET
       status = excluded.status,
       engine = COALESCE(excluded.engine, jobs.engine),
       voice_file_id = COALESCE(excluded.voice_file_id, jobs.voice_file_id),
       video_file_id = COALESCE(excluded.video_file_id, jobs.video_file_id),
       seconds = COALESCE(excluded.seconds, jobs.seconds),
       error = excluded.error,
       finished_at = datetime('now')`
  ).bind(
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
  ).run();

  if (body.status === "done") {
    const day = new Date().toISOString().slice(0, 10);
    await env.DB.prepare(
      `INSERT INTO usage_daily (chat_id, day, count) VALUES (?, ?, 1)
       ON CONFLICT(chat_id, day) DO UPDATE SET count = count + 1`
    ).bind(body.chat_id, day).run();
  }
}

function bodyOf(post) {
  return post.text ?? post.caption ?? "";
}

function entitiesOf(post) {
  return post.text !== undefined ? (post.entities ?? []) : (post.caption_entities ?? []);
}

function looksLikeCommand(text) {
  return String(text || "").trimStart().startsWith("/");
}

/** تبدیل آپدیت تلگرام به Job برای سرویس پایتون */
async function enqueuePost(env, post, settings, edit) {
  const text = bodyOf(post);
  const payload = {
    kind: "post",
    edit: !!edit,
    chat: post.chat,
    from: post.from,
    message_id: post.message_id,
    text,
    entities: entitiesOf(post),
    settings,
  };
  await env.JOBS.send(payload);
}

async function onWebhook(request, env) {
  if (!verifyHeader(request, env, "TELEGRAM_WEBHOOK_SECRET")) {
    return json({ ok: false, error: "unauthorized" }, 401);
  }

  let update;
  try {
    update = await request.json();
  } catch {
    return json({ ok: false, error: "bad_json" }, 400);
  }

  // جلوگیری از پردازش تکراری
  try {
    await env.DB.prepare("INSERT OR IGNORE INTO updates (update_id) VALUES (?)")
      .bind(update.update_id)
      .run();
  } catch (e) {
    console.error("dedupe:", e);
  }

  const post = update.channel_post ?? update.edited_channel_post;
  const isEdit = !!update.edited_channel_post;

  if (post) {
    const settings = await getChannel(env, post.chat.id);
    const text = bodyOf(post);

    // دستورات (مثل /settings) همیشه فوروارد می‌شوند
    if (looksLikeCommand(text)) {
      await enqueuePost(env, post, settings, isEdit);
      return json({ ok: true, queued: "command" });
    }
    if (!settings.enabled) return json({ ok: true, skipped: "disabled" });
    if (isEdit && !settings.edit_updates) return json({ ok: true, skipped: "edit_off" });
    if (!String(text).trim()) return json({ ok: true, skipped: "no_text" });

    await enqueuePost(env, post, settings, isEdit);
    return json({ ok: true, queued: "post" });
  }

  // پیام خصوصی (راهنما/پشتیبانی)
  const msg = update.message;
  if (msg && msg.chat?.type === "private") {
    // ── کنترل دسترسی در مرحله‌ی Worker (صرفه‌جویی در اجرای Actions) ──
    // GUEST_TTS=0  → فقط آیدی‌های ADMIN_IDS اجازه‌ی تبدیل متن به صدا دارند
    const owners = String(env.ADMIN_IDS || "")
      .split(",").map((s) => s.trim()).filter(Boolean);
    const senderId = msg.from?.id != null ? String(msg.from.id) : "";
    const guestOff = ["0", "false", "off", "no"].includes(
      String(env.GUEST_TTS ?? "1").toLowerCase()
    );
    const isOwner = senderId !== "" && owners.includes(senderId);

    // دستورات همیشه فوروارد می‌شوند تا سرویس پاسخ «دسترسی محدود» بفرستد
    // (کنترل دقیق دستورات داخل سرویس انجام می‌شود)
    if (!isOwner && guestOff && !/^\s*\//.test(String(msg.text ?? msg.caption ?? ""))) {
      console.log(`پیام خصوصی کاربر غیرمجاز ${senderId} نادیده گرفته شد`);
      return json({ ok: true, skipped: "guest" });
    }

    const settings = await getChannel(env, msg.chat.id);
    await env.JOBS.send({
      kind: "post",
      edit: false,
      chat: msg.chat,
      from: msg.from,
      message_id: msg.message_id,
      text: msg.text ?? msg.caption ?? "",
      entities: msg.entities ?? msg.caption_entities ?? [],
      settings,
    });
    return json({ ok: true, queued: "private" });
  }

  // کلیک روی دکمه‌های شیشه‌ای
  const cb = update.callback_query;
  if (cb) {
    const chat = cb.message?.chat;
    const settings = chat ? await getChannel(env, chat.id) : undefined;
    await env.JOBS.send({
      kind: "callback",
      callback_id: cb.id,
      from: cb.from,
      chat: chat ?? { id: cb.from.id, type: "private" },
      message_id: cb.message?.message_id,
      text: cb.message?.text ?? "",
      data: cb.data ?? "",
      settings,
    });
    return json({ ok: true, queued: "callback" });
  }

  return json({ ok: true, skipped: "ignored" });
}

/**
 * 🛠 ساخت خودکار جدول‌ها — GET /migrate?key=INTERNAL_TOKEN
 * جایگزین paste دستی schema.sql در کنسول D1 (که ممکن است نیمه‌کاره اجرا شود).
 */
const MIGRATE_SQL = [
  `CREATE TABLE IF NOT EXISTS channels (
     chat_id INTEGER PRIMARY KEY, username TEXT, title TEXT,
     mode TEXT NOT NULL DEFAULT 'voice', voice_id TEXT NOT NULL DEFAULT 'auto',
     summarize INTEGER NOT NULL DEFAULT 0, music INTEGER NOT NULL DEFAULT 0,
     edit_updates INTEGER NOT NULL DEFAULT 1, daily_limit INTEGER NOT NULL DEFAULT 0,
     translate INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1,
     added_by INTEGER,
     created_at TEXT NOT NULL DEFAULT (datetime('now')),
     updated_at TEXT NOT NULL DEFAULT (datetime('now')))`,
  `CREATE TABLE IF NOT EXISTS jobs (
     id TEXT PRIMARY KEY, chat_id INTEGER, message_id INTEGER, status TEXT,
     engine TEXT, mode TEXT, voice_file_id TEXT, video_file_id TEXT,
     chars INTEGER, seconds REAL, error TEXT,
     created_at TEXT NOT NULL DEFAULT (datetime('now')), finished_at TEXT)`,
  `CREATE INDEX IF NOT EXISTS idx_jobs_chat ON jobs(chat_id, created_at DESC)`,
  `CREATE TABLE IF NOT EXISTS updates (
     update_id INTEGER PRIMARY KEY,
     seen_at TEXT NOT NULL DEFAULT (datetime('now')))`,
  `CREATE TABLE IF NOT EXISTS usage_daily (
     chat_id INTEGER NOT NULL, day TEXT NOT NULL,
     count INTEGER NOT NULL DEFAULT 0,
     PRIMARY KEY (chat_id, day))`,
];

async function runMigrate(request, env) {
  const url = new URL(request.url);
  const key = url.searchParams.get("key") || "";
  if (!env.INTERNAL_TOKEN || key !== env.INTERNAL_TOKEN) {
    return json({ ok: false, error: "unauthorized" }, 401);
  }
  if (!env.DB) return json({ ok: false, error: "BINDING DB وجود ندارد" }, 500);

  const steps = [];
  for (const sql of MIGRATE_SQL) {
    const name = (sql.match(/(TABLE|INDEX) IF NOT EXISTS\s+(\w+)/i) || [])[2] || "?";
    try {
      await env.DB.prepare(sql).run();
      steps.push({ name, result: "✅ اجرا شد" });
    } catch (e) {
      steps.push({ name, result: "❌ " + String(e) });
    }
  }

  // بررسی نهایی
  const tables = {};
  for (const t of ["channels", "jobs", "updates", "usage_daily"]) {
    try {
      await env.DB.prepare(`SELECT 1 FROM ${t} LIMIT 1`).first();
      tables[t] = "✅";
    } catch {
      tables[t] = "❌";
    }
  }
  return json({ ok: true, steps, tables }, 200);
}

/**
 * 🔍 عیب‌یاب — GET /debug?key=INTERNAL_TOKEN
 * با یک لینک در مرورگر می‌گوید کدام قطعه قطع است:
 * D1 · جدول‌ها · صف (JOBS) · توکن گیت‌هاب · وب‌هوک تلگرام
 */
async function debugInfo(request, env) {
  const url = new URL(request.url);
  const key = url.searchParams.get("key") || "";
  if (!env.INTERNAL_TOKEN || key !== env.INTERNAL_TOKEN) {
    return json({ ok: false, error: "unauthorized" }, 401);
  }

  const out = {
    ok: true,
    time: new Date().toISOString(),
    bindings: { DB: !!env.DB, JOBS: !!env.JOBS },
    secrets: {
      TELEGRAM_WEBHOOK_SECRET: !!env.TELEGRAM_WEBHOOK_SECRET,
      INTERNAL_TOKEN: !!env.INTERNAL_TOKEN,
      GITHUB_TOKEN: !!env.GITHUB_TOKEN,
      TELEGRAM_BOT_TOKEN: !!env.TELEGRAM_BOT_TOKEN,
    },
    vars: {
      GITHUB_REPO: env.GITHUB_REPO || "(خالی ❌)",
      GITHUB_EVENT: env.GITHUB_EVENT || "(پیش‌فرض: voicify-post)",
      ADMIN_IDS: env.ADMIN_IDS || "(خالی ⚠️)",
      GUEST_TTS: env.GUEST_TTS ?? "1 (پیش‌فرض)",
      SERVICE_URL: env.SERVICE_URL || "(خالی — طبیعی است)",
    },
  };

  // ── D1 ──
  if (env.DB) {
    try {
      await env.DB.prepare("SELECT 1").first();
      out.d1 = "✅ متصل";
      out.tables = {};
      for (const t of ["channels", "jobs", "updates", "usage_daily"]) {
        try {
          await env.DB.prepare(`SELECT 1 FROM ${t} LIMIT 1`).first();
          out.tables[t] = "✅";
        } catch {
          out.tables[t] = "❌ جدول ساخته نشده — schema.sql اجرا نشده";
        }
      }
      try {
        const r = await env.DB.prepare("SELECT COUNT(*) AS n FROM updates").first();
        out.updates_received = r ? r.n : null;
      } catch { /* بی‌اهمیت */ }
    } catch (e) {
      out.d1 = "❌ خطا: " + String(e);
    }
  } else {
    out.d1 = "❌ BINDING با نام DB وجود ندارد";
  }

  // ── صف ──
  if (env.JOBS) {
    out.queue_binding =
      typeof env.JOBS.send === "function"
        ? "✅ producer آماده (env.JOBS.send)"
        : "❌ send() ندارد";
    out.queue_consumer =
      "⚠️ اگر پیام‌ها در صف جمع می‌شوند یعنی Consumer وصل نیست: " +
      "Worker → Settings → Bindings → JOBS → Consumer باید فعال باشد";
  } else {
    out.queue_binding = "❌ BINDING با نام JOBS وجود ندارد";
  }

  // ── وضعیت وب‌هوک تلگرام (فقط اگر TELEGRAM_BOT_TOKEN به‌عنوان Secret گذاشته شده) ──
  if (env.TELEGRAM_BOT_TOKEN) {
    try {
      const r = await fetch(
        `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/getWebhookInfo`
      );
      const j = await r.json();
      out.telegram_webhook = j.ok
        ? {
            url: j.result.url || "(هیچ وب‌هوکی ثبت نشده ❌)",
            pending: j.result.pending_update_count,
            last_error: j.result.last_error_message || "(بدون خطا ✅)",
          }
        : j;
    } catch (e) {
      out.telegram_webhook = "❌ خطا: " + String(e);
    }
  } else {
    out.telegram_webhook = "(برای دیدن وضعیت وب‌هوک، توکن ربات را به‌عنوان Secret با نام TELEGRAM_BOT_TOKEN بگذار)";
  }

  // ── سلامت گیت‌هاب (بدون اجرای workflow — فقط خواندن مخزن) ──
  if (env.GITHUB_REPO && env.GITHUB_TOKEN) {
    try {
      const r = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}`, {
        headers: {
          // ⚠️ GitHub API بدون User-Agent درخواست را رد می‌کند (403)
          "user-agent": "voicify-worker/1.0",
          authorization: `Bearer ${env.GITHUB_TOKEN}`,
          accept: "application/vnd.github+json",
          "x-github-api-version": "2022-11-28",
        },
      });
      const raw = await r.text();
      let j;
      try {
        j = JSON.parse(raw);
      } catch {
        out.github = {
          http: r.status,
          verdict:
            "❌ گیت‌هاب جواب غیر-JSON داد (معمولاً 403 = مشکل User-Agent یا مسدودی): " +
            raw.slice(0, 160),
        };
        return json(out, 200);
      }
      out.github = {
        http: r.status,
        repo: j.full_name || null,
        private: j.private ?? null,
        actions_enabled: j.has_actions ?? null,
        error: j.message || null,
      };
      if (r.status === 200) {
        out.github.verdict =
          j.private === true
            ? "⚠️ مخزن خصوصی است — Actions سهمیه محدود دارد. عمومی‌اش کن."
            : "✅ مخزن عمومی و در دسترس";
      } else if (r.status === 401) {
        out.github.verdict = "❌ GITHUB_TOKEN نامعتبر است یا scope ندارد (repo لازم است)";
      } else if (r.status === 404) {
        out.github.verdict = "❌ GITHUB_REPO اشتباه است یا توکن به این مخزن دسترسی ندارد";
      }
    } catch (e) {
      out.github = "❌ خطا: " + String(e);
    }
  } else {
    out.github = "❌ GITHUB_REPO یا GITHUB_TOKEN تنظیم نشده";
  }

  return json(out, 200);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    try {
      if (request.method === "GET" && (url.pathname === "/" || url.pathname === "/healthz")) {
        return json({ ok: true, service: "voicify-worker" });
      }

      if (request.method === "GET" && url.pathname === "/debug") {
        return await debugInfo(request, env);
      }

      if (request.method === "GET" && url.pathname === "/migrate") {
        return await runMigrate(request, env);
      }

      if (request.method === "POST" && url.pathname === "/telegram/webhook") {
        return await onWebhook(request, env);
      }

      if (verifyHeader(request, env, "INTERNAL_TOKEN")) {
        if (request.method === "POST" && url.pathname === "/internal/reports") {
          await reportJob(env, await request.json());
          return json({ ok: true });
        }

        const m = url.pathname.match(/^\/api\/channels\/(-?\d+)$/);
        if (m) {
          const chatId = Number(m[1]);
          if (request.method === "GET") return json(await getChannel(env, chatId));
          if (request.method === "PUT" || request.method === "POST") {
            const patch = await request.json();
            const meta = {
              username: typeof patch.__username === "string" ? patch.__username : undefined,
              title: typeof patch.__title === "string" ? patch.__title : undefined,
              added_by: typeof patch.__added_by === "number" ? patch.__added_by : undefined,
            };
            delete patch.__username;
            delete patch.__title;
            delete patch.__added_by;
            return json(await upsertChannel(env, chatId, patch, meta));
          }
        }

        // ── آمار و لاگ تبدیل‌ها (برای دستورهای /jobs و /stats در ربات) ──
        if (request.method === "GET" && url.pathname === "/api/stats") {
          const chat = Number(url.searchParams.get("chat") || 0);
          const days = Math.min(Math.max(Number(url.searchParams.get("days") || 14), 1), 90);
          const out = { ok: true, chat };

          try {
            const t = await env.DB.prepare(
              `SELECT COUNT(*) AS total,
                      COALESCE(SUM(CASE WHEN status = 'done'   THEN 1 ELSE 0 END), 0) AS done,
                      COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
               FROM jobs WHERE chat_id = ?`
            ).bind(chat).first();
            out.totals = t || { total: 0, done: 0, failed: 0 };
          } catch (e) {
            out.totals_error = String(e);
          }

          try {
            const d = await env.DB.prepare(
              `SELECT day, count FROM usage_daily
               WHERE chat_id = ? AND day >= date('now', ?)
               ORDER BY day DESC`
            ).bind(chat, `-${days} days`).all();
            out.daily = d.results ?? [];
          } catch (e) {
            out.daily_error = String(e);
          }

          try {
            const j = await env.DB.prepare(
              `SELECT status, mode, engine, chars, seconds, error, message_id,
                      created_at, finished_at
               FROM jobs WHERE chat_id = ?
               ORDER BY created_at DESC LIMIT 12`
            ).bind(chat).all();
            out.recent = j.results ?? [];
          } catch (e) {
            out.recent_error = String(e);
          }

          return json(out);
        }
      }

      return json({ ok: false, error: "not_found" }, 404);
    } catch (err) {
      console.error("worker error:", err);
      return json({ ok: false, error: String(err) }, 500);
    }
  },

  /** مصرف‌کننده صف → بیدار کردن GitHub Actions (یا سرویس پایتون، اگر تنظیم شده باشد) */
  async queue(batch, env) {
    const repo = (env.GITHUB_REPO || "").trim();
    const event = (env.GITHUB_EVENT || "voicify-post").trim();

    // ── مسیر اصلی: GitHub repository_dispatch ──
    if (repo) {
      for (const msg of batch.messages) {
        try {
          const res = await fetch(`https://api.github.com/repos/${repo}/dispatches`, {
            method: "POST",
            headers: {
              // ⚠️ GitHub API بدون User-Agent درخواست را رد می‌کند (403)
              "user-agent": "voicify-worker/1.0",
              "content-type": "application/json",
              accept: "application/vnd.github+json",
              authorization: `Bearer ${env.GITHUB_TOKEN || ""}`,
              "x-github-api-version": "2022-11-28",
            },
            body: JSON.stringify({ event_type: event, client_payload: msg.body }),
          });
          if (!res.ok) {
            const detail = (await res.text()).slice(0, 300);
            throw new Error(`github ${res.status}: ${detail}`);
          }
          msg.ack();
        } catch (err) {
          console.error(`dispatch ناموفق (${msg.attempts}):`, err);
          if (msg.attempts >= 3) msg.ack();
          else msg.retry();
        }
      }
      return;
    }

    // ── مسیر جایگزین: سرویس پایتونِ مستقل (حالت قدیمی) ──
    const base = (env.SERVICE_URL || "").replace(/\/+$/, "");
    if (!base) {
      console.error("نه GITHUB_REPO و نه SERVICE_URL تنظیم شده");
      await batch.ackAll();
      return;
    }
    const url = `${base}/internal/job`;

    for (const msg of batch.messages) {
      try {
        const res = await fetch(url, {
          method: "POST",
          headers: {
            "content-type": "application/json",
            "x-internal-token": env.INTERNAL_TOKEN || "",
          },
          body: JSON.stringify(msg.body),
        });
        if (!res.ok) {
          throw new Error(`service ${res.status}: ${(await res.text()).slice(0, 200)}`);
        }
        msg.ack();
      } catch (err) {
        console.error(`forward failed (${msg.attempts}):`, err);
        if (msg.attempts >= 3) msg.ack();
        else msg.retry();
      }
    }
  },

  /** بیدار نگه‌داشتن سرویس Hugging Face (Space رایگان بعد از بی‌کاری می‌خوابد)
   *  → در داشبورد ورکر: Settings → Triggers → Cron → مثلاً هر ۲۰ دقیقه
   *
   *  ⚠️ دقت کنید: داخل کامنت هرگز نباید دنباله‌ی ستاره-اسلش بیاید،
   *     وگرنه کامنت زودتر بسته می‌شود و کل فایل SyntaxError می‌دهد.
   */
  async scheduled(_event, env, ctx) {
    const base = (env.SERVICE_URL || "").replace(/\/+$/, "");
    if (!base) return;
    ctx.waitUntil(
      fetch(`${base}/health`, { headers: { "x-internal-token": env.INTERNAL_TOKEN || "" } })
        .then((r) => console.log(`keepalive /health → ${r.status}`))
        .catch((e) => console.error("keepalive خطا:", e))
    );
  },
};
