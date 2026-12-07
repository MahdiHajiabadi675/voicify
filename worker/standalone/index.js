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
const VERSION = "2026-12-07.3";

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

// ══════════════════════════════════════════════════════════════
//  «دامنه» تنظیمات (Scope)
//
//  ❌ باگ قبلی: تنظیمات در chat_id همان چتی ذخیره می‌شد که دکمه
//     زده شده بود (مثلاً پیام خصوصی شما) ولی پست‌های کانال با
//     chat_id کانال خوانده می‌شدند → تنظیمات هرگز اعمال نمی‌شد!
//
//  ✅ راه‌حل: ردیف شماره‌ی 0  = «تنظیمات سراسری» (پیش‌فرض همه‌ی
//     کانال‌ها و کاربران). پیام خصوصی همیشه سراسری است؛ هر کانال/
//     گروه می‌تواند روی آن «سری» (override) بسازد.
// ══════════════════════════════════════════════════════════════
const GLOBAL_ID = 0;

const FIELD_LABELS = {
  mode: "نوع خروجی",
  voice_id: "صدا",
  summarize: "خلاصه‌سازی",
  music: "موسیقی",
  edit_updates: "ادیت پست",
  daily_limit: "سقف روزانه",
  translate: "ترجمه",
  enabled: "فعال/غیرفعال",
};

function isPrivateChat(chat) {
  return String(chat?.type || "") === "private";
}

/** chat_id ای که تنظیمات باید در آن خوانده/نوشته شود */
function scopeId(chat) {
  return isPrivateChat(chat) ? GLOBAL_ID : Number(chat.id);
}

/** خواندن خامِ یک ردیف (بدون اعمال پیش‌فرض‌ها) */
async function rawSettings(env, chatId) {
  try {
    return (await env.DB.prepare(SELECT_SQL).bind(chatId).first()) || null;
  } catch (e) {
    console.error("rawSettings:", e);
    return null;
  }
}

/**
 * تنظیمات مؤثرِ یک چت = تنظیمات سراسری + سریِ همان کانال.
 *  • پیام خصوصی  → فقط سراسری (پس روی همه‌ی کانال‌ها و کاربران اثر دارد)
 *  • کانال/گروه  → سراسری به‌علاوه‌ی مقادیر اختصاصی همان کانال
 */
async function getSettings(env, chat) {
  const global = withDefaults(await rawSettings(env, GLOBAL_ID), GLOBAL_ID);

  if (isPrivateChat(chat)) {
    const out = { ...global, chat_id: GLOBAL_ID, scope: "global", overridden: [] };
    // ⚠️ کانال‌هایی که مقادیر اختصاصی (قدیمی یا عمدی) دارند، پیش‌فرض
    //    سراسری را «سایه» می‌زنند — مالک باید آن‌ها را ببیند وگرنه
    //    فکر می‌کند تنظیماتش اعمال نمی‌شود!
    out.overrides = await listOverrides(env, global);
    return out;
  }

  const row = await rawSettings(env, chat.id);
  // ⚠️ نکته: نباید fromDefaults استفاده کنیم وگرنه وقتی ردیف کانال
  //    وجود ندارد، «پیش‌فرض سیستم» روی مقادیر سراسری می‌نشیند.
  const own = {};
  if (row) for (const k of Object.keys(row)) if (row[k] !== null && row[k] !== undefined) own[k] = row[k];

  const merged = { ...global, ...own, chat_id: Number(chat.id), scope: "channel" };
  // کلیدهایی که با مقدار سراسری فرق دارند = تنظیم اختصاصیِ همین کانال
  merged.overridden = row
    ? CHANNEL_COLS.filter((k) => row[k] !== undefined && row[k] !== null && row[k] !== global[k])
    : [];
  return merged;
}

/** لیست کانال‌هایی که نسبت به تنظیمات سراسری سری (override) دارند */
async function listOverrides(env, global) {
  const out = [];
  try {
    const rows =
      (
        await env.DB.prepare(
          `SELECT chat_id, title, username, ${CHANNEL_COLS.join(", ")}
           FROM channels WHERE chat_id <> 0`
        ).all()
      ).results ?? [];
    for (const r of rows) {
      const keys = CHANNEL_COLS.filter(
        (k) => r[k] !== undefined && r[k] !== null && r[k] !== global[k]
      );
      if (keys.length) {
        out.push({
          chat_id: Number(r.chat_id),
          title: String(r.title || r.username || "").trim() || String(r.chat_id),
          keys,
        });
      }
    }
  } catch (e) {
    console.error("listOverrides:", e);
  }
  return out;
}

/** نوشتن تنظیمات در دامنه‌ی درست (خصوصی → سراسری) */
async function saveSettings(env, chat, patch, meta = {}) {
  if (isPrivateChat(chat)) await upsertChannel(env, GLOBAL_ID, patch, meta);
  else {
    // ردیف کانال اگر نبود، از مقادیر سراسری پر می‌شود تا چیزی «سری» نشود
    const init = await rawSettings(env, GLOBAL_ID);
    await upsertChannel(env, Number(chat.id), patch, meta, init);
  }
  return getSettings(env, chat);
}

/** بازگشت کانال به تنظیمات سراسری (حذف سری‌ها) */
async function resetSettings(env, chat) {
  if (isPrivateChat(chat)) return null;
  try {
    await env.DB.prepare("DELETE FROM channels WHERE chat_id = ?")
      .bind(Number(chat.id)).run();
  } catch (e) {
    console.error("resetSettings:", e);
  }
  return getSettings(env, chat);
}

/** حذف فیلدهای داخلی از تنظیماتی که به سرویس پایتون/گیت‌هاب می‌رود */
function cleanSettings(s, chatId) {
  const out = {};
  for (const k of CHANNEL_COLS) out[k] = s[k] ?? DEFAULTS[k];
  out.chat_id = chatId ?? s.chat_id ?? null;
  out.username = s.username ?? null;
  out.title = s.title ?? null;
  out.updated_at = s.updated_at ?? null;
  return out;
}

async function upsertChannel(env, chatId, patch, meta = {}, initRow = null) {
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
    // ستون‌هایی که در این نوبت عوض نشدند: از ردیف سراسری پر شوند
    // (نه از پیش‌فرض سیستم) تا کانال تازه، بی‌دلیل «سری» نسازد.
    const init = initRow || {};
    await env.DB.prepare(
      `INSERT INTO channels (chat_id, username, title, added_by, ${CHANNEL_COLS.join(", ")})
       VALUES (?, ?, ?, ?, ${CHANNEL_COLS.map(() => "?").join(", ")})`
    )
      .bind(
        chatId,
        meta.username ?? null,
        meta.title ?? null,
        meta.added_by ?? null,
        ...CHANNEL_COLS.map((k) => (k in patch ? patch[k] : (init[k] ?? DEFAULTS[k])))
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

// ══════════════════════════════════════════════════════════════
//  پردازش دستورها درونِ خودِ ورکر — بدون بیدار کردن GitHub Actions
//
//  ⚠️ قانون طلایی: Actions فقط و فقط برای «تبدیل متن → صدا/ویدیو»
//     بیدار می‌شود. دستورات، دکمه‌ها، آمار و لاگ همه‌ی اینجا
//     و با همان D1 + API تلگرام انجام می‌شوند.
//
//  نیازمندی: Secret با نام TELEGRAM_BOT_TOKEN
//  (اگر نباشد، دستورها به‌صورت خودکار به مسیر قدیمی Actions می‌روند)
// ══════════════════════════════════════════════════════════════

const RESTRICTED = new Set([
  "settings", "mode", "voice", "summarize", "music",
  "translate", "on", "off", "limit", "jobs", "stats",
  "admin",
]);

const MODES = { voice: "🔊 صوت", video: "🎬 ویدیو", both: "🔀 هر دو" };

const VOICES = [
  ["auto", "🤖 خودکار (تشخیص زبان)"],
  ["fa-dilara", "فارسی — دیلرا (مونث)"],
  ["fa-dilara-slow", "فارسی — دیلرا (شمرده)"],
  ["fa-dilara-deep", "فارسی — دیلرا (صمیمی)"],
  ["fa-farid", "فارسی — فرید (مذکر)"],
  ["en-aria", "English — Aria"],
  ["en-guy", "English — Guy"],
];

const ROLE_BADGE = {
  owner: "👑 مدیر ارشد",
  admin: "🛡️ ادمین چت",
  user: "👤 کاربر عادی",
};

const DENY =
  "🔒 *دسترسی محدود*\n\n" +
  "این بخش فقط برای مدیر ربات یا ادمین‌های همین چت است.\n" +
  "دستورات مجاز برای شما: `/help` · `/ping` · `/status` · `/whoami`";

const MANAGE_CMDS = [
  ["/settings", "پنل تنظیمات با دکمه‌های شیشه‌ای"],
  ["/jobs", "آخرین تبدیل‌ها (موفق / ناموفق)"],
  ["/stats", "آمار روزانه"],
  ["/status", "وضعیت و تنظیمات فعلی"],
  ["/mode voice|video|both", "نوع خروجی"],
  ["/voice auto|fa-farid|fa-dilara", "انتخاب صدا (دیلرا، شمرده، صمیمی)"],
  ["/summarize on|off", "خلاصه‌سازی متن‌های بلند"],
  ["/music on|off", "موسیقی پس‌زمینه"],
  ["/limit 0", "سقف روزانه (0 = نامحدود)"],
  ["/on · /off", "فعال / غیرفعال کردن ربات"],
];

const USER_CMDS = [
  ["/start", "شروع و همین منو"],
  ["/help", "نمایش دوباره‌ی منو"],
  ["/ping", "تست اتصال ربات"],
  ["/whoami", "آیدی تلگرام و سطح دسترسی شما"],
  ["/status", "وضعیت این گفتگو"],
];

function parseCommand(text) {
  const t = String(text || "").trim();
  if (!t.startsWith("/")) return null;
  const sp = t.split(/\s+/);
  return {
    name: sp[0].slice(1).split("@")[0].toLowerCase(),
    arg: sp.slice(1).join(" ").trim(),
  };
}

function onoff(v) {
  return Number(v) ? "✅ روشن" : "❌ خاموش";
}

function voiceLabel(id) {
  const found = VOICES.find((v) => v[0] === id);
  return found ? found[1] : String(id);
}

async function tg(env, method, body) {
  const res = await fetch(
    `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`,
    {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "user-agent": "voicify-worker/1.0",
      },
      body: JSON.stringify(body || {}),
    }
  );
  let j;
  try {
    j = await res.json();
  } catch {
    j = { ok: false, error_code: res.status, description: "non-json" };
  }
  if (!j.ok) {
    console.log(`tg ${method} → ${j.error_code || res.status}: ${j.description || ""}`);
  }
  return j;
}

function ownersOf(env) {
  // ⚠️ فقط ارقام را نگه می‌داریم: هنگام copy/paste کاراکترهای نامرئی
  //    (نیم‌فاصله U+200C، فاصله‌ی شکسته، BOM و ...) وارد Variable می‌شوند
  //    و trim() آن‌ها را حذف نمی‌کند → «مالک» شناسایی نمی‌شد.
  return String(env.ADMIN_IDS ?? "")
    .split(/[^0-9-]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

/**
 * سطح دسترسی: owner | admin | user
 * @param {boolean} viaPost آیا از روی پستِ کانال آمده؟ (در کانال فقط ادمین‌ها پست می‌گذارند)
 */
async function roleOf(env, chat, senderId, viaPost) {
  const sid = senderId != null && senderId !== "" ? String(senderId) : "";
  if (sid && ownersOf(env).includes(sid)) return "owner";

  const t = chat?.type;
  if (t === "private") return "user";
  if (t === "channel" && viaPost) return "admin";

  const list = await tg(env, "getChatAdministrators", { chat_id: chat.id });
  if (!list.ok) return "user";
  const ids = new Set((list.result || []).map((m) => String(m.user.id)));
  if (ids.has(sid) || (sid && sid === String(chat.id))) return "admin";
  return "user";
}

async function send(env, chat, text, markup, parseMode) {
  const body = { chat_id: chat.id, text: String(text).slice(0, 4096) };
  if (markup) body.reply_markup = markup;
  if (parseMode) body.parse_mode = parseMode;
  return tg(env, "sendMessage", body);
}

async function editMsg(env, chatId, messageId, text, markup, parseMode) {
  const body = {
    chat_id: chatId,
    message_id: messageId,
    text: String(text).slice(0, 4096),
  };
  if (markup) body.reply_markup = markup;
  if (parseMode) body.parse_mode = parseMode;
  return tg(env, "editMessageText", body);
}

function answer(env, cbId, text, alert) {
  const body = { callback_query_id: cbId };
  if (text) {
    body.text = text;
    body.show_alert = !!alert;
  }
  return tg(env, "answerCallbackQuery", body);
}

// ── منو ─────────────────────────────────────────────────────

function menuText(role) {
  const lines = ["🎙️ *Voicify*", `سطح دسترسی شما: ${ROLE_BADGE[role] || role}`, ""];
  if (role === "owner" || role === "admin") {
    lines.push("دستورات مدیریتی:");
    for (const [c, d] of MANAGE_CMDS) lines.push(`\`${c}\` — ${d}`);
    if (role === "owner") lines.push("`/admin` — 👑 داشبورد مدیر: همه‌ی کانال‌ها، مصرف و سقف روزانه");
    lines.push(
      "",
      role === "owner"
        ? "👑 مدیر ارشد: در همه‌ی چت‌ها و در پیام خصوصی به همه‌چیز دسترسی دارید.\n💡 در پیام خصوصی `/settings` بزنید تا «تنظیمات سراسری» (پیش‌فرض همه‌ی کانال‌ها) را عوض کنید."
        : "🛡️ دسترسی شما به همین چت محدود است.",
      "",
      "در کانال کافیست `/settings` بزنید تا پنل دکمه‌دار باز شود."
    );
  } else {
    lines.push("دستورات در دسترس شما:");
    for (const [c, d] of USER_CMDS) lines.push(`\`${c}\` — ${d}`);
    lines.push(
      "",
      "🔒 تنظیمات، آمار و لاگ تبدیل‌ها فقط برای مدیر ربات است."
    );
  }
  lines.push("", "دکمه‌های زیر سریع‌ترند 👇");
  return lines.join("\n");
}

function kbMenu(role) {
  const full = role === "owner" || role === "admin";
  const rows = [];
  if (full) {
    rows.push([
      { text: "⚙️ تنظیمات", callback_data: "cfg:cmd:settings" },
      { text: "📊 آمار", callback_data: "cfg:cmd:stats" },
    ]);
    rows.push([
      { text: "📋 تبدیل‌ها", callback_data: "cfg:cmd:jobs" },
      { text: "🩺 وضعیت", callback_data: "cfg:cmd:status" },
    ]);
  }
  if (role === "owner") {
    rows.push([{ text: "👑 مدیریت کانال‌ها و مصرف", callback_data: "cfg:cmd:admin" }]);
  }
  rows.push([
    { text: "🆔 آیدی من", callback_data: "cfg:cmd:whoami" },
    { text: "❓ راهنما", callback_data: "cfg:cmd:help" },
  ]);
  if (full) rows.push([{ text: "🔄 به‌روزرسانی منو", callback_data: "cfg:cmd:menu" }]);
  return { inline_keyboard: rows };
}

// ── پنل تنظیمات ────────────────────────────────────────────

function settingsText(s, title) {
  const scope = s.scope === "global" || s.chat_id === GLOBAL_ID;
  const lines = ["⚙️ تنظیمات ربات صوتی"];
  if (title) lines.push(`کانال: ${title}`);
  lines.push(
    scope
      ? "\n🌐 دامنه: تنظیمات سراسری\nاین مقادیر پیش‌فرضِ همه‌ی کانال‌ها و همه‌ی کاربران‌اند."
      : "\n🎯 دامنه: همین کانال/گروه\n(روی تنظیمات سراسری سوار می‌شود)"
  );
  const ov = Array.isArray(s.overridden) ? s.overridden : [];
  if (!scope && ov.length) {
    lines.push("📦 سری‌های اختصاصی: " + ov.map((k) => FIELD_LABELS[k] || k).join(" · "));
  }
  if (!scope && !ov.length) {
    lines.push("📦 هنوز تنظیم اختصاصی‌ای ثبت نشده — از مقادیر سراسری پیروی می‌کند.");
  }
  // ⚠️ در پنل سراسری: کانال‌هایی که مقادیر اختصاصی دارند و تغییرات
  //    سراسری را نادیده می‌گیرند (ریشه‌ی اصلی «تنظیمات اعمال نمی‌شود»)
  const ovr = Array.isArray(s.overrides) ? s.overrides : [];
  if (scope && ovr.length) {
    lines.push(
      "",
      `⚠️ ${ovr.length} کانال تنظیم اختصاصی (سری) دارند و فعلاً این مقادیر را نادیده می‌گیرند:`
    );
    for (const o of ovr.slice(0, 6)) {
      lines.push(`   • ${String(o.title).slice(0, 20)} ← ${o.keys.map((k) => FIELD_LABELS[k] || k).join("، ")}`);
    }
    if (ovr.length > 6) lines.push(`   … و ${ovr.length - 6} کانال دیگر`);
    lines.push("   💡 با دکمه‌ی زیر همه را به مقادیر سراسری برگردانید.");
  }
  lines.push(
    "",
    `🎛️ نوع خروجی: ${MODES[s.mode] || s.mode}`,
    `🗣️ صدا: ${voiceLabel(s.voice_id)}`,
    `✂️ خلاصه‌سازی: ${onoff(s.summarize)}`,
    `🎵 موسیقی پس‌زمینه: ${onoff(s.music)}`,
    `🔁 همگام‌سازی با ادیت پست: ${onoff(s.edit_updates)}`,
    `📊 سقف روزانه: ${Number(s.daily_limit) ? `${s.daily_limit} پست در روز` : "نامحدود"}`,
    `🚦 وضعیت: ${Number(s.enabled) ? "✅ فعال" : "❌ غیرفعال"}`,
    "",
    scope
      ? "هر کانالِ تازه، بلافاصله از همین مقادیر استفاده می‌کند."
      : "هر پست جدیدِ همین کانال، بلافاصله صوتی می‌شود."
  );
  return lines.join("\n");
}

function kbMain(s) {
  const scope = s.scope === "global" || s.chat_id === GLOBAL_ID;
  const rows = [
    [
      { text: `🎛️ خروجی: ${MODES[s.mode] || s.mode}`, callback_data: "cfg:mode:open" },
      { text: `🗣️ ${voiceLabel(s.voice_id)}`, callback_data: "cfg:voice:open" },
    ],
    [
      { text: `✂️ خلاصه: ${s.summarize ? "✅" : "❌"}`, callback_data: "cfg:toggle:summarize" },
      { text: `🎵 موسیقی: ${s.music ? "✅" : "❌"}`, callback_data: "cfg:toggle:music" },
    ],
    [
      { text: `🔁 ادیت پست: ${s.edit_updates ? "✅" : "❌"}`, callback_data: "cfg:toggle:edit_updates" },
      { text: `🚦 ${s.enabled ? "✅ فعال" : "❌ غیرفعال"}`, callback_data: "cfg:toggle:enabled" },
    ],
  ];
  const ovr = Array.isArray(s.overrides) ? s.overrides : [];
  if (scope && ovr.length) {
    // همه‌ی کانال‌ها را به مقادیر سراسری برگردان (فقط مالک اجازه دارد)
    rows.push([{ text: `🧹 برگرداندن ${ovr.length} کانال به سراسری`, callback_data: "cfg:purge" }]);
  }
  if (!scope) {
    // کانال/گروه: امکان بازگشت به مقادیر سراسری
    rows.push([{ text: "↩️ بازگشت به تنظیمات سراسری", callback_data: "cfg:reset" }]);
  }
  rows.push([{ text: "❌ بستن", callback_data: "cfg:close" }]);
  return { inline_keyboard: rows };
}

function kbMode(s) {
  const rows = Object.entries(MODES).map(([k, label]) => [
    { text: (s.mode === k ? "▶️ " : "") + label, callback_data: `cfg:mode:${k}` },
  ]);
  rows.push([{ text: "⬅️ بازگشت", callback_data: "cfg:back" }]);
  return { inline_keyboard: rows };
}

function kbVoice(s) {
  const rows = [];
  let row = [];
  for (const [key, label] of VOICES) {
    row.push({
      text: (s.voice_id === key ? "▶️ " : "") + label,
      callback_data: `cfg:voice:${key}`,
    });
    if (row.length === 2) {
      rows.push(row);
      row = [];
    }
  }
  if (row.length) rows.push(row);
  rows.push([{ text: "⬅️ بازگشت", callback_data: "cfg:back" }]);
  return { inline_keyboard: rows };
}

// ── مانیتورینگ ────────────────────────────────────────────

async function loadStats(env, chatId, days) {
  // chatId === 0 یعنی «همه‌ی کانال‌ها» (مالک در پیام خصوصی)
  const all = !chatId;
  const where = all ? "" : " WHERE chat_id = ?";
  const out = { ok: true, chat: chatId || 0, all };
  try {
    out.totals =
      (await env.DB.prepare(
        `SELECT COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS done,
                COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
         FROM jobs${where}`
      )
        .bind(...(all ? [] : [chatId]))
        .first()) || { total: 0, done: 0, failed: 0 };
  } catch (e) {
    out.totals_error = String(e);
  }
  try {
    out.daily =
      (
        await env.DB.prepare(
          `SELECT chat_id, day, count FROM usage_daily
           WHERE ${all ? "" : "chat_id = ? AND "}day >= date('now', ?)
           ORDER BY day DESC`
        )
        .bind(...(all ? [`-${days} days`] : [chatId, `-${days} days`]))
        .all()
      ).results ?? [];
  } catch (e) {
    out.daily_error = String(e);
  }
  try {
    out.recent =
      (
        await env.DB.prepare(
          `SELECT chat_id, status, mode, engine, chars, seconds, error, message_id,
                  created_at, finished_at
           FROM jobs${where}
           ORDER BY created_at DESC LIMIT 12`
        )
        .bind(...(all ? [] : [chatId]))
        .all()
      ).results ?? [];
  } catch (e) {
    out.recent_error = String(e);
  }
  return out;
}

function whenTs(ts) {
  const s = String(ts || "");
  if (s.length >= 16 && s[4] === "-") {
    return `${s.slice(5, 7)}/${s.slice(8, 10)} ${s.slice(11, 16)}`;
  }
  return s || "—";
}

async function channelTitles(env) {
  try {
    const r = await env.DB.prepare(
      "SELECT chat_id, title, username FROM channels WHERE chat_id <> 0"
    ).all();
    const m = new Map();
    for (const row of r.results ?? []) {
      m.set(Number(row.chat_id), String(row.title || row.username || ""));
    }
    return m;
  } catch {
    return new Map();
  }
}

async function jobsText(env, chatId, title) {
  const d = await loadStats(env, chatId, 14);
  const rows = d.recent || [];
  const titles = d.all ? await channelTitles(env) : null;
  if (!rows.length) {
    return (
      "📋 لاگ تبدیل‌ها\n\n" +
      "هنوز تبدیلی ثبت نشده است.\n" +
      "یک پست در کانال بگذارید تا اینجا نمایش داده شود."
    );
  }
  const EMO = { done: "✅", failed: "❌", queued: "⏳", running: "🔄" };
  const lines = ["📋 آخرین تبدیل‌ها"];
  if (d.all) lines.push("دامنه: همه‌ی کانال‌ها");
  if (title) lines.push(title);
  lines.push("");
  for (const j of rows.slice(0, 10)) {
    const mode = MODES[j.mode] || j.mode || "—";
    let line =
      `${EMO[j.status] || "•"} ${whenTs(j.created_at)} · ${mode} · ` +
      `${Number(j.chars) || 0} نویسه` +
      (j.seconds ? ` · ${Number(j.seconds).toFixed(1)}s` : "");
    if (titles) {
      const t = titles.get(Number(j.chat_id));
      line += ` · ${t || j.chat_id}`;
    }
    const err = String(j.error || "").trim();
    if (err) line += `\n    ↳ ⚠️ ${err.slice(0, 90)}`;
    lines.push(line);
  }
  const t = d.totals || {};
  lines.push(
    "",
    "──────────────",
    `✅ موفق: ${Number(t.done) || 0}`,
    `❌ ناموفق: ${Number(t.failed) || 0}`
  );
  if (Number(t.failed) > 0) {
    lines.push(
      "",
      "💡 خطاها را در تب Actions مخزن گیت‌هاب ببینید:",
      "github.com/MahdiHajiabadi675/voicify/actions"
    );
  }
  return lines.join("\n");
}

async function statsText(env, chatId, days, title) {
  const d = await loadStats(env, chatId, days);
  const t = d.totals || {};
  const lines = [`📊 آمار ${days} روز اخیر`];
  if (d.all) lines.push("دامنه: همه‌ی کانال‌ها");
  if (title) lines.push(title);
  lines.push(
    "",
    `✅ کل تبدیل موفق: ${Number(t.done) || 0}`,
    `❌ کل تبدیل ناموفق: ${Number(t.failed) || 0}`,
    `📦 کل ثبت‌شده: ${Number(t.total) || 0}`
  );
  // روزها (در حالت «همه» چند کانال داریم → جمع می‌زنیم)
  const byDay = new Map();
  for (const row of d.daily || []) {
    byDay.set(row.day, (byDay.get(row.day) || 0) + (Number(row.count) || 0));
  }
  if (byDay.size) {
    lines.push("", "روز به روز:");
    for (const [day, c] of [...byDay.entries()].slice(0, days)) {
      lines.push(`  ${day}  ${"█".repeat(Math.min(c, 20))} ${c}`);
    }
  } else {
    lines.push("", "هنوز آمار روزانه‌ای ثبت نشده است.");
  }
  if (Number(t.failed) === 0 && Number(t.done) > 0) lines.push("", "همه‌چیز سالم است 🎉");
  return lines.join("\n");
}

async function statusText(env, s, title) {
  const d = await loadStats(env, s.chat_id, 14);
  const t = d.totals || {};
  const scope = s.scope === "global" || s.chat_id === GLOBAL_ID;
  const lines = ["🩺 وضعیت ربات"];
  if (title) lines.push(`کانال: ${title}`);
  lines.push(
    "",
    `🌐 دامنه: ${scope ? "تنظیمات سراسری (همه‌ی کانال‌ها)" : "همین کانال"}`,
    `🚦 وضعیت: ${Number(s.enabled) ? "✅ فعال" : "❌ غیرفعال"}`,
    `🎛️ نوع خروجی: ${MODES[s.mode] || s.mode}`,
    `🗣️ صدا: ${voiceLabel(s.voice_id)}`,
    `✂️ خلاصه‌سازی: ${onoff(s.summarize)}`,
    `🎵 موسیقی: ${onoff(s.music)}`,
    `🔁 همگام با ادیت پست: ${onoff(s.edit_updates)}`,
    `📊 سقف روزانه: ${Number(s.daily_limit) ? `${s.daily_limit} پست در روز` : "نامحدود"}`,
    "",
    "── آمار ──",
    `✅ موفق: ${Number(t.done) || 0}`,
    `❌ ناموفق: ${Number(t.failed) || 0}`,
    `🕐 آخرین به‌روزرسانی تنظیمات: ${whenTs(s.updated_at)}`
  );
  return lines.join("\n");
}

// ─────────────────────────────────────────────────────────────
//  👑 داشبورد مدیر: همه‌ی کانال‌ها + مصرف و سقف روزانه
//  (فقط برای مالک ربات — ADMIN_IDS)
// ─────────────────────────────────────────────────────────────

const LIMIT_STEPS = [0, 10, 30, 50, 100];
const ADMIN_PAGE = 5;

function limitLabel(v) {
  return Number(v) ? `${Number(v)}/روز` : "نامحدود";
}

function nextLimit(v) {
  const i = LIMIT_STEPS.indexOf(Number(v) || 0);
  return LIMIT_STEPS[(i + 1) % LIMIT_STEPS.length];
}

async function adminSummary(env) {
  const out = { totals: { total: 0, done: 0, failed: 0 }, todaySum: 0, channels: 0 };
  try {
    out.totals =
      (await env.DB.prepare(
        `SELECT COUNT(*) AS total,
                COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS done,
                COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
         FROM jobs`
      ).first()) || out.totals;
  } catch (e) {
    out.totals_error = String(e);
  }
  try {
    const r = await env.DB.prepare(
      "SELECT COALESCE(SUM(count), 0) AS n FROM usage_daily WHERE day = date('now')"
    ).first();
    out.todaySum = Number(r?.n) || 0;
  } catch (e) {
    out.today_error = String(e);
  }
  try {
    const r = await env.DB.prepare(
      "SELECT COUNT(*) AS n FROM channels WHERE chat_id <> 0"
    ).first();
    out.channels = Number(r?.n) || 0;
  } catch (e) {
    out.channels_error = String(e);
  }
  return out;
}

/** لیست کانال‌ها + مصرف امروز + آمار کلی هر کدام */
async function adminPage(env, page) {
  let rows = [];
  try {
    rows =
      (
        await env.DB.prepare(
          `SELECT chat_id, username, title, mode, voice_id, enabled, daily_limit, updated_at
           FROM channels WHERE chat_id <> 0
           ORDER BY updated_at DESC LIMIT ? OFFSET ?`
        ).bind(ADMIN_PAGE, Math.max(0, page) * ADMIN_PAGE).all()
      ).results ?? [];
  } catch (e) {
    return { error: String(e), rows: [], page: 0, totalPages: 1, used: new Map(), jobs: new Map() };
  }

  let today = [];
  try {
    today =
      (
        await env.DB.prepare(
          "SELECT chat_id, count FROM usage_daily WHERE day = date('now')"
        ).all()
      ).results ?? [];
  } catch { /* بی‌اهمیت */ }

  let jobs = [];
  try {
    jobs =
      (
        await env.DB.prepare(
          `SELECT chat_id,
                  COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS done,
                  COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
           FROM jobs GROUP BY chat_id`
        ).all()
      ).results ?? [];
  } catch { /* بی‌اهمیت */ }

  let totalPages = 1;
  try {
    const c = await env.DB.prepare(
      "SELECT COUNT(*) AS n FROM channels WHERE chat_id <> 0"
    ).first();
    totalPages = Math.max(1, Math.ceil((Number(c?.n) || 0) / ADMIN_PAGE));
  } catch { /* بی‌اهمیت */ }

  return {
    rows,
    used: new Map(today.map((r) => [Number(r.chat_id), Number(r.count) || 0])),
    jobs: new Map(jobs.map((r) => [Number(r.chat_id), r])),
    page: Math.min(Math.max(0, page), totalPages - 1),
    totalPages,
  };
}

function adminRowLabel(r, used, jobs) {
  const title = String(r.title || r.username || "").trim() || String(r.chat_id);
  const u = used.get(Number(r.chat_id)) || 0;
  const j = jobs.get(Number(r.chat_id)) || {};
  const lim = Number(r.daily_limit) ? `/${r.daily_limit}` : "";
  return (
    `${Number(r.enabled) ? "✅" : "❌"} ${title.slice(0, 22)} · ` +
    `امروز ${u}${lim} · ✅${Number(j.done) || 0} ❌${Number(j.failed) || 0}`
  );
}

async function adminListText(env, page) {
  const [sum, p] = await Promise.all([adminSummary(env), adminPage(env, page)]);
  const lines = [
    "👑 داشبورد مدیر",
    "────────────────",
    `📡 کانال‌ها و گروه‌ها: ${sum.channels}`,
    `✅ تبدیل موفق: ${Number(sum.totals.done) || 0}` +
      `   ❌ ناموفق: ${Number(sum.totals.failed) || 0}` +
      `   📦 کل: ${Number(sum.totals.total) || 0}`,
    `🔁 تولید امروز (همه‌ی کانال‌ها): ${sum.todaySum}`,
    "",
  ];
  if (p.error) lines.push("❌ خطا: " + p.error);
  else if (!p.rows.length) {
    lines.push(
      "هنوز کانالی ثبت نشده است.",
      "کافیست ربات را به کانال اضافه کنید یا یک پست بگذارید."
    );
  } else {
    lines.push("کانال‌ها (برای مدیریت لمس کنید):");
    for (const r of p.rows) {
      lines.push(`• ${adminRowLabel(r, p.used, p.jobs)}`);
    }
    lines.push("", `صفحه ${p.page + 1} از ${p.totalPages}`);
  }
  return { text: lines.join("\n"), page: p };
}

async function adminDetailText(env, chatId) {
  const row = await rawSettings(env, chatId);
  const s = withDefaults(row, chatId);
  let used = 0;
  try {
    const r = await env.DB.prepare(
      "SELECT COALESCE(count, 0) AS n FROM usage_daily WHERE chat_id = ? AND day = date('now')"
    ).bind(chatId).first();
    used = Number(r?.n) || 0;
  } catch { /* بی‌اهمیت */ }
  const j =
    (await env.DB.prepare(
      `SELECT COUNT(*) AS total,
              COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS done,
              COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
       FROM jobs WHERE chat_id = ?`
    ).bind(chatId).first().catch(() => null)) || {};
  const title = String(s.title || s.username || "").trim() || String(chatId);
  // سری‌های اختصاصی این کانال نسبت به تنظیمات سراسری
  let ovLine = "";
  try {
    const g = await rawSettings(env, GLOBAL_ID);
    if (g && row) {
      const keys = CHANNEL_COLS.filter(
        (k) => row[k] !== undefined && row[k] !== null && row[k] !== g[k]
      );
      if (keys.length) ovLine = `📦 سری نسبت به سراسری: ${keys.map((k) => FIELD_LABELS[k] || k).join("، ")}`;
      else ovLine = "📦 بدون سری — از تنظیمات سراسری پیروی می‌کند";
    }
  } catch { /* بی‌اهمیت */ }
  return [
    `👑 کانال: ${title}`,
    `🆔 ${chatId}`,
    "",
    `🚦 وضعیت: ${Number(s.enabled) ? "✅ فعال" : "❌ غیرفعال"}`,
    `🎛️ نوع خروجی: ${MODES[s.mode] || s.mode}`,
    `🗣️ صدا: ${voiceLabel(s.voice_id)}`,
    `✂️ خلاصه‌سازی: ${onoff(s.summarize)}`,
    `🎵 موسیقی: ${onoff(s.music)}`,
    ...(ovLine ? [ovLine] : []),
    "",
    `📊 سقف روزانه: ${limitLabel(s.daily_limit)}`,
    `🔁 مصرف امروز: ${used}${Number(s.daily_limit) ? ` از ${s.daily_limit}` : ""}`,
    `✅ کل موفق: ${Number(j.done) || 0}   ❌ ناموفق: ${Number(j.failed) || 0}   📦 کل: ${Number(j.total) || 0}`,
    "",
    `🕒 آخرین تغییر تنظیمات: ${whenTs(s.updated_at)}`,
  ].join("\n");
}

function kbAdminList(pg) {
  const kb = [];
  const rows = (pg && pg.rows) || [];
  for (const r of rows) {
    const label = String(r.title || r.username || "").trim() || String(r.chat_id);
    kb.push([{ text: `⚙️ ${label.slice(0, 24)}`, callback_data: `cfg:admin:open:${r.chat_id}` }]);
  }
  const page = (pg && pg.page) || 0;
  const totalPages = (pg && pg.totalPages) || 1;
  const nav = [];
  if (page > 0) nav.push({ text: "◀️ قبلی", callback_data: `cfg:admin:page:${page - 1}` });
  if (page + 1 < totalPages)
    nav.push({ text: "بعدی ▶️", callback_data: `cfg:admin:page:${page + 1}` });
  if (nav.length) kb.push(nav);
  kb.push([{ text: "🔄 به‌روزرسانی", callback_data: `cfg:admin:page:${page}` }]);
  kb.push([{ text: "⚙️ تنظیمات سراسری", callback_data: "cfg:cmd:settings" }]);
  kb.push([{ text: "❌ بستن", callback_data: "cfg:close" }]);
  return { inline_keyboard: kb };
}

function kbAdminDetail(chatId, limit) {
  return {
    inline_keyboard: [
      [
        { text: "🚦 روشن/خاموش", callback_data: `cfg:admin:toggle:${chatId}` },
        { text: `📊 سقف: ${limitLabel(limit)}`, callback_data: `cfg:admin:limit:${chatId}:${nextLimit(limit)}` },
      ],
      [
        { text: "↩️ بازگشت به سراسری", callback_data: `cfg:admin:reset:${chatId}` },
        { text: "⬅️ لیست کانال‌ها", callback_data: "cfg:admin:list" },
      ],
      [{ text: "❌ بستن", callback_data: "cfg:close" }],
    ],
  };
}

function metaOf(chat, senderId) {
  const meta = {};
  if (typeof chat.username === "string") meta.username = chat.username;
  if (typeof chat.title === "string") meta.title = chat.title;
  if (typeof senderId === "number") meta.added_by = senderId;
  return meta;
}

// ── اجرای دستور ────────────────────────────────────────────

async function handleCommand(env, ctx) {
  const chat = ctx.chat;
  const senderId = ctx.senderId;
  const cmd = parseCommand(ctx.text);
  if (!cmd) return { ok: true, skipped: "not_command" };

  const role = await roleOf(env, chat, senderId, !!ctx.viaPost);
  const canManage = role === "owner" || role === "admin";
  const { name, arg } = cmd;

  if (RESTRICTED.has(name) && !canManage) {
    await send(env, chat, DENY, null, "Markdown");
    return { ok: true, handled: "denied" };
  }

  if (name === "start" || name === "help" || name === "menu") {
    await send(env, chat, menuText(role), kbMenu(role), "Markdown");
    return { ok: true, handled: name };
  }
  if (name === "ping") {
    await send(env, chat, "pong 🏓");
    return { ok: true, handled: "ping" };
  }
  if (name === "whoami") {
    await send(
      env,
      chat,
      `آیدی تلگرام شما: \`${senderId}\`\n` +
        `سطح دسترسی: ${ROLE_BADGE[role]}\n` +
        `چت: \`${chat.id}\` (${chat.type || "—"})`,
      null,
      "Markdown"
    );
    return { ok: true, handled: "whoami" };
  }

  const s = ctx.settings || (await getSettings(env, chat));
  const title = chat.title || "";

  if (name === "settings") {
    await send(env, chat, settingsText(s, title), kbMain(s));
    return { ok: true, handled: "settings" };
  }

  // 👑 داشبورد مدیر — فقط مالک ربات
  if (name === "admin") {
    if (role !== "owner") {
      await send(env, chat, DENY, null, "Markdown");
      return { ok: true, handled: "admin_denied" };
    }
    const { text: listText, page } = await adminListText(env, 0);
    await send(env, chat, listText, kbAdminList(page));
    return { ok: true, handled: "admin" };
  }

  if (name === "jobs") {
    await send(env, chat, await jobsText(env, scopeId(chat), title));
    return { ok: true, handled: "jobs" };
  }
  if (name === "stats") {
    const days = /^\d+$/.test(arg) ? Math.min(Math.max(Number(arg), 1), 90) : 14;
    await send(env, chat, await statsText(env, scopeId(chat), days, title));
    return { ok: true, handled: "stats" };
  }
  if (name === "status") {
    await send(env, chat, await statusText(env, s, title));
    return { ok: true, handled: "status" };
  }

  const meta = metaOf(chat, typeof senderId === "number" ? senderId : undefined);

  if (name === "mode") {
    if (!MODES[arg]) {
      await send(env, chat, "فرمت: /mode voice یا /mode video یا /mode both");
      return { ok: true, handled: "mode_bad" };
    }
    await saveSettings(env, chat, { mode: arg }, meta);
    await send(env, chat, `✅ نوع خروجی: ${MODES[arg]}`);
    return { ok: true, handled: "mode" };
  }

  if (name === "voice") {
    const key = String(arg).toLowerCase();
    if (!VOICES.some((v) => v[0] === key)) {
      await send(env, chat, "فرمت: /voice auto|fa-dilara|fa-dilara-slow|fa-dilara-deep|fa-farid");
      return { ok: true, handled: "voice_bad" };
    }
    await saveSettings(env, chat, { voice_id: key }, meta);
    await send(env, chat, `✅ صدا: ${voiceLabel(key)}`);
    return { ok: true, handled: "voice" };
  }

  if (name === "summarize" || name === "music" || name === "translate") {
    const v = String(arg).trim().toLowerCase();
    const on = ["on", "1", "yes", "روشن", "فعال"].includes(v)
      ? 1
      : ["off", "0", "no", "خاموش", "غیرفعال"].includes(v)
        ? 0
        : null;
    if (on === null) {
      await send(env, chat, `فرمت: /${name} on یا /${name} off`);
      return { ok: true, handled: `${name}_bad` };
    }
    await saveSettings(env, chat, { [name]: on }, meta);
    await send(env, chat, `✅ ${name}: ${on ? "روشن" : "خاموش"}`);
    return { ok: true, handled: name };
  }

  if (name === "on" || name === "off") {
    const v = name === "on" ? 1 : 0;
    await saveSettings(env, chat, { enabled: v }, meta);
    await send(
      env,
      chat,
      v
        ? "✅ ربات برای این کانال فعال شد — هر پست جدید صوتی می‌شود."
        : "⏸ ربات برای این کانال غیرفعال شد."
    );
    return { ok: true, handled: name };
  }

  if (name === "limit") {
    if (!/^\d+$/.test(arg)) {
      await send(env, chat, "فرمت: /limit 30   (0 = نامحدود)");
      return { ok: true, handled: "limit_bad" };
    }
    await saveSettings(env, chat, { daily_limit: Number(arg) }, meta);
    await send(env, chat, `✅ سقف روزانه: ${arg}`);
    return { ok: true, handled: "limit" };
  }

  // دستور ناشناخته → منو
  await send(env, chat, menuText(role), kbMenu(role), "Markdown");
  return { ok: true, handled: "unknown" };
}

// ── کلیک دکمه‌های شیشه‌ای ──────────────────────────────────

async function handleCallback(env, cb) {
  const chat = cb.message?.chat || { id: cb.from?.id, type: "private" };
  const messageId = cb.message?.message_id;
  const parts = String(cb.data || "").split(":");

  // قالب «cfg:<بخش>» (مثلاً cfg:close) یا «cfg:<بخش>:<مقدار>»
  if (parts.length < 2 || parts[0] !== "cfg" || !messageId) {
    await answer(env, cb.id);
    return { ok: true, skipped: "bad_callback" };
  }
  const section = parts[1];
  const value = parts.slice(2).join(":"); // ممقدار ممکن است «:» داشته باشد (مثلاً 123:30)

  const role = await roleOf(env, chat, cb.from?.id, false);
  const canManage = role === "owner" || role === "admin";
  const s = await getSettings(env, chat);
  const title = chat.title || "";

  // ── 👑 داشبورد مدیر (فقط مالک) ──
  if (section === "admin") {
    if (role !== "owner") {
      await answer(env, cb.id, "🔒 این بخش فقط برای مدیر ارشد ربات است.", true);
      return { ok: true, handled: "admin_denied" };
    }
    const sp = value === "" ? [] : value.split(":");
    const action = sp[0] || "list";
    const p = (n) => (Number.isFinite(Number(n)) ? Number(n) : 0);

    if (action === "list" || action === "page") {
      const page = p(sp[1] || 0);
      const { text, page: pg } = await adminListText(env, page);
      await answer(env, cb.id);
      await editMsg(env, chat.id, messageId, text, kbAdminList(pg));
      return { ok: true, handled: "admin_list" };
    }

    if (action === "open") {
      const target = p(sp[1]);
      if (!target) { await answer(env, cb.id); return { ok: true, handled: "admin_bad" }; }
      const row = await rawSettings(env, target);
      const cs = withDefaults(row, target);
      await answer(env, cb.id);
      await editMsg(
        env, chat.id, messageId,
        await adminDetailText(env, target),
        kbAdminDetail(target, cs.daily_limit)
      );
      return { ok: true, handled: "admin_open" };
    }

    if (action === "toggle") {
      const target = p(sp[1]);
      const row = await rawSettings(env, target);
      const cs = withDefaults(row, target);
      const nv = Number(cs.enabled) ? 0 : 1;
      await upsertChannel(env, target, { enabled: nv });
      await answer(env, cb.id, nv ? "✅ کانال فعال شد" : "❌ کانال غیرفعال شد");
      await editMsg(
        env, chat.id, messageId,
        await adminDetailText(env, target),
        kbAdminDetail(target, cs.daily_limit)
      );
      return { ok: true, handled: "admin_toggle" };
    }

    if (action === "limit") {
      const target = p(sp[1]);
      const lim = p(sp[2]);
      await upsertChannel(env, target, { daily_limit: lim });
      await answer(env, cb.id, `📊 سقف روزانه: ${limitLabel(lim)}`);
      await editMsg(
        env, chat.id, messageId,
        await adminDetailText(env, target),
        kbAdminDetail(target, lim)
      );
      return { ok: true, handled: "admin_limit" };
    }

    if (action === "reset") {
      const target = p(sp[1]);
      const row = await rawSettings(env, target);
      if (row) {
        await env.DB.prepare("DELETE FROM channels WHERE chat_id = ?").bind(target).run();
      }
      await answer(env, cb.id, "↩️ تنظیمات اختصاصی کانال پاک شد → از تنظیمات سراسری پیروی می‌کند");
      await editMsg(
        env, chat.id, messageId,
        await adminDetailText(env, target),
        kbAdminDetail(target, 0)
      );
      return { ok: true, handled: "admin_reset" };
    }

    await answer(env, cb.id);
    return { ok: true, handled: "admin_unknown" };
  }

  // دکمه‌های منو → سطح دسترسی را خودِ دستور چک می‌کند
  if (section === "cmd") {
    if (value === "menu") {
      await answer(env, cb.id);
      await editMsg(env, chat.id, messageId, menuText(role), kbMenu(role), "Markdown");
      return { ok: true, handled: "menu" };
    }
    await answer(env, cb.id);
    await handleCommand(env, {
      chat,
      senderId: cb.from?.id,
      text: `/${value}`,
      settings: s,
      viaPost: false,
    });
    return { ok: true, handled: value };
  }

  if (!canManage) {
    await answer(env, cb.id, "🔒 فقط مدیر ربات می‌تواند تنظیمات را تغییر دهد.", true);
    return { ok: true, handled: "denied" };
  }

  if (section === "close") {
    await answer(env, cb.id);
    await editMsg(env, chat.id, messageId, "✅ تنظیمات بسته شد.", null);
    return { ok: true, handled: "close" };
  }

  if (section === "back") {
    await answer(env, cb.id);
    await editMsg(env, chat.id, messageId, settingsText(s, title), kbMain(s));
    return { ok: true, handled: "back" };
  }

  if (section === "mode") {
    if (value === "open") {
      await answer(env, cb.id);
      await editMsg(env, chat.id, messageId, settingsText(s, title), kbMode(s));
      return { ok: true, handled: "mode_open" };
    }
    if (!MODES[value]) {
      await answer(env, cb.id);
      return { ok: true, handled: "mode_bad" };
    }
    const ns = await saveSettings(env, chat, { mode: value }, metaOf(chat, cb.from?.id));
    await answer(env, cb.id, `نوع خروجی: ${MODES[value]}`);
    await editMsg(env, chat.id, messageId, settingsText(ns, title), kbMain(ns));
    return { ok: true, handled: "mode" };
  }

  if (section === "voice") {
    if (value === "open") {
      await answer(env, cb.id);
      await editMsg(env, chat.id, messageId, settingsText(s, title), kbVoice(s));
      return { ok: true, handled: "voice_open" };
    }
    if (!VOICES.some((v) => v[0] === value)) {
      await answer(env, cb.id);
      return { ok: true, handled: "voice_bad" };
    }
    const ns = await saveSettings(env, chat, { voice_id: value }, metaOf(chat, cb.from?.id));
    await answer(env, cb.id, `صدا: ${voiceLabel(value)}`);
    await editMsg(env, chat.id, messageId, settingsText(ns, title), kbMain(ns));
    return { ok: true, handled: "voice" };
  }

  if (section === "purge") {
    // 🧹 همه‌ی کانال‌ها را به تنظیمات سراسری برگردان (فقط مالک)
    if (role !== "owner") {
      await answer(env, cb.id, "🔒 فقط مدیر ارشد ربات.", true);
      return { ok: true, handled: "purge_denied" };
    }
    let n = 0;
    try {
      const r = await env.DB.prepare("DELETE FROM channels WHERE chat_id <> 0").run();
      n = r && r.meta && r.meta.changes != null ? Number(r.meta.changes) : 0;
    } catch (e) {
      console.error("purge:", e);
      await answer(env, cb.id, "❌ خطا در پاک‌سازی", true);
      return { ok: true, handled: "purge_error" };
    }
    const ns = await getSettings(env, chat);
    await answer(env, cb.id, `✅ ${n} کانال به تنظیمات سراسری برگشت`);
    await editMsg(env, chat.id, messageId, settingsText(ns, title), kbMain(ns));
    return { ok: true, handled: "purge" };
  }

  if (section === "reset") {
    // کانال/گروه به تنظیمات سراسری برمی‌گردد
    await answer(env, cb.id, "↩️ تنظیمات اختصاصی پاک شد — از تنظیمات سراسری پیروی می‌کند");
    const ns = await resetSettings(env, chat);
    if (ns) await editMsg(env, chat.id, messageId, settingsText(ns, title), kbMain(ns));
    return { ok: true, handled: "reset" };
  }

  if (section === "toggle") {
    const allowed = ["summarize", "music", "edit_updates", "enabled"];
    if (!allowed.includes(value)) {
      await answer(env, cb.id);
      return { ok: true, handled: "toggle_bad" };
    }
    const ns = await saveSettings(
      env,
      chat,
      { [value]: Number(s[value]) ? 0 : 1 },
      metaOf(chat, cb.from?.id)
    );
    await answer(env, cb.id);
    await editMsg(env, chat.id, messageId, settingsText(ns, title), kbMain(ns));
    return { ok: true, handled: "toggle" };
  }

  await answer(env, cb.id);
  return { ok: true, handled: "unknown" };
}

/** تبدیل آپدیت تلگرام به Job برای سرویس پایتون */
// ── تشخیص پیام‌های خودِ ربات ───────────────────────────────
// ربات ادمین کانال است؛ پیامی که خودش می‌فرستد (کپشن «🎙️ صوتی شد» یا
// متن ویدیو) هم به‌صورت channel_post برمی‌گردد. بدون این چک، ربات
// پستِ خودش را دوباره «صوتی» می‌کند → ویس تکراری / حلقه‌ی بی‌انتها.
let BOT_ID = null;

async function isOwnMessage(env, msg) {
  const from = msg && msg.from;
  if (!from || from.id == null) return false;
  if (!BOT_ID && env.TELEGRAM_BOT_TOKEN) {
    try {
      const me = await tg(env, "getMe", {});
      if (me && me.id) BOT_ID = Number(me.id);
    } catch (e) {
      console.error("getMe:", e);
    }
  }
  if (BOT_ID && Number(from.id) === BOT_ID) return true;
  // پشتیبانِ دوم (اگر getMe در دسترس نبود): کپشن‌های خودِ ربات
  const text = String(bodyOf(msg) || "");
  return text.startsWith("🎙️ صوتی شد");
}

// ── کلید یکتای dispatch + ادعای آن ──────────────────────────
// صف Cloudflare «حداقل-یک-بار» تحویل می‌دهد؛ اگر ack انجام نشود همان
// پیام دوباره می‌آید و Actions دوبار اجرا می‌شود → «دو ویس تکراری».
function fnv1a(str) {
  let h = 0x811c9dc5;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return (h >>> 0).toString(36);
}

function dispatchKey(body) {
  const b = body || {};
  const text = String(b.text || "");
  return `${Number(b.chat?.id) || 0}:${Number(b.message_id) || 0}:${b.edit ? 1 : 0}:${fnv1a(text)}`;
}

/** اگر این پست قبلاً با موفقیت dispatch شده باشد false برمی‌گرداند */
async function claimDispatch(env, key) {
  try {
    const r = await env.DB.prepare(
      "INSERT OR IGNORE INTO dispatch_log (msg_key) VALUES (?)"
    ).bind(key).run();
    const changes = r && r.meta && r.meta.changes != null ? Number(r.meta.changes) : 1;
    return changes !== 0;
  } catch (e) {
    console.error("claimDispatch:", e);
    return true; // جدول نیست → مانع نشو (خودِ dispatch مهم‌تر است)
  }
}

/** آزاد کردن ادعا وقتی dispatch ناموفق بود تا تلاش بعدی بتواند دوباره بفرستد */
async function releaseDispatch(env, key) {
  try {
    await env.DB.prepare("DELETE FROM dispatch_log WHERE msg_key = ?").bind(key).run();
  } catch (e) {
    console.error("releaseDispatch:", e);
  }
}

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
    // فقط فیلدهای تنظیمات — فیلدهای داخلی (scope/overridden) به سرویس نمی‌رود
    settings: cleanSettings(settings, post.chat.id),
  };
  await env.JOBS.send(payload);
}

async function onWebhook(request, env) {
  if (!verifyHeader(request, env, "TELEGRAM_WEBHOOK_SECRET")) {
    return json({ ok: false, error: "unauthorized" }, 401);
  }

  // اگر جدول D1 نبود، همین‌جا می‌سازیم تا ریکوست‌ها 500 نشوند
  await ensureSchema(env);

  let update;
  try {
    update = await request.json();
  } catch {
    return json({ ok: false, error: "bad_json" }, 400);
  }

  // ── جلوگیری از پردازش تکراری ──────────────────────────────
  // ❌ باگ قبلی: فقط INSERT می‌شد ولی هرگز بررسی نمی‌شد که آیا این
  //    آپدیت قبلاً دیده شده؟ تلگرام اگر پاسخ را دیر بگیرد همان آپدیت
  //    را دوباره می‌فرستد → «دو ویس تکراری»!
  try {
    const r = await env.DB.prepare("INSERT OR IGNORE INTO updates (update_id) VALUES (?)")
      .bind(update.update_id)
      .run();
    const changes = r && r.meta && r.meta.changes != null ? Number(r.meta.changes) : 1;
    if (changes === 0) {
      return json({ ok: true, skipped: "duplicate_update" });
    }
  } catch (e) {
    console.error("dedupe:", e);
  }

  const post = update.channel_post ?? update.edited_channel_post;
  const isEdit = !!update.edited_channel_post;

  if (post) {
    // ── پیامِ خودِ ربات را دوباره تبدیل نکن ────────────────
    // ربات در کانال ادمین است و «کپشن خودش» (🎙️ صوتی شد / متن ویدیو)
    // هم به‌صورت channel_post برمی‌گردد → بدون این چک، حلقه‌ی تکرار می‌شد.
    if (await isOwnMessage(env, post)) {
      return json({ ok: true, skipped: "own_message" });
    }

    const settings = await getSettings(env, post.chat);
    const text = bodyOf(post);

    // ── دستورات داخل خودِ ورکر اجرا می‌شوند (Actions بیدار نمی‌شود) ──
    if (looksLikeCommand(text)) {
      if (env.TELEGRAM_BOT_TOKEN) {
        try {
          const out = await handleCommand(env, {
            chat: post.chat,
            senderId: post.from?.id,
            text: String(text),
            settings,
            viaPost: true,
          });
          return json(out);
        } catch (e) {
          console.error("handleCommand:", e);
          return json({ ok: false, error: String(e) }, 200);
        }
      }
      // ⚠️ دستور هرگز به صفِ «تبدیل به صدا» نمی‌رود
      console.error(
        "❌ دستور کانال نادیده گرفته شد: Secret با نام TELEGRAM_BOT_TOKEN تنظیم نشده"
      );
      return json({ ok: true, skipped: "no_bot_token" });
    }
    if (!settings.enabled) return json({ ok: true, skipped: "disabled" });
    if (isEdit && !settings.edit_updates) return json({ ok: true, skipped: "edit_off" });
    if (!String(text).trim()) return json({ ok: true, skipped: "no_text" });

    await enqueuePost(env, post, settings, isEdit);
    return json({ ok: true, queued: "post" });
  }

  // ── پیام‌های متنی (همه‌ی انواع چت: خصوصی، گروه، سوپرگروپ، کانال) ──
  const msg = update.message;
  if (msg) {
    const text = String(msg.text ?? msg.caption ?? "");
    const ctype = String(msg.chat?.type || "");

    // ── دستورات داخل خودِ ورکر اجرا می‌شوند (Actions بیدار نمی‌شود) ──
    if (looksLikeCommand(text)) {
      if (env.TELEGRAM_BOT_TOKEN) {
        try {
          const out = await handleCommand(env, {
            chat: msg.chat,
            senderId: msg.from?.id,
            text,
            viaPost: false,
          });
          return json(out);
        } catch (e) {
          console.error("handleCommand:", e);
          return json({ ok: false, error: String(e) }, 200);
        }
      }
      // بدون توکن ربات نمی‌توان جواب داد — هرگز دستور را به صفِ تبدیل نفرست
      console.error(
        "❌ دستور نادیده گرفته شد: Secret با نام TELEGRAM_BOT_TOKEN تنظیم نشده است"
      );
      return json({ ok: true, skipped: "no_bot_token" });
    }

    // فقط پیام خصوصی می‌تواند «تبدیل متن به صدا» باشد؛
    // در گروه/سوپرگروپ پیام متنی عادی کاری ندارد (پستِ کانال از channel_post می‌آید).
    if (ctype !== "private") {
      return json({ ok: true, skipped: "group_text" });
    }

    // ── کنترل دسترسی در مرحله‌ی Worker (صرفه‌جویی در اجرای Actions) ──
    // GUEST_TTS=0  → فقط آیدی‌های ADMIN_IDS اجازه‌ی تبدیل متن به صدا دارند
    const owners = ownersOf(env);
    const senderId = msg.from?.id != null ? String(msg.from.id) : "";
    const guestOff = ["0", "false", "off", "no"].includes(
      String(env.GUEST_TTS ?? "1").toLowerCase()
    );
    const isOwner = senderId !== "" && owners.includes(senderId);

    if (!isOwner && guestOff) {
      console.log(`پیام خصوصی کاربر غیرمجاز ${senderId} نادیده گرفته شد`);
      return json({ ok: true, skipped: "guest" });
    }

    const settings = await getSettings(env, msg.chat);
    await env.JOBS.send({
      kind: "post",
      edit: false,
      chat: msg.chat,
      from: msg.from,
      message_id: msg.message_id,
      text,
      entities: msg.entities ?? msg.caption_entities ?? [],
      settings: cleanSettings(settings, msg.chat.id),
    });
    return json({ ok: true, queued: "private" });
  }

  // کلیک روی دکمه‌های شیشه‌ای
  const cb = update.callback_query;
  if (cb) {
    // ── دکمه‌ها داخل خودِ ورکر (بدون بیدار کردن Actions) ──
    if (env.TELEGRAM_BOT_TOKEN) {
      try {
        const out = await handleCallback(env, cb);
        return json(out);
      } catch (e) {
        console.error("handleCallback:", e);
        try {
          await answer(env, cb.id, "⚠️ خطای داخلی ربات — دوباره امتحان کنید.", true);
        } catch { /* بی‌اهمیت */ }
        return json({ ok: false, error: String(e) }, 200);
      }
    }

    const chat = cb.message?.chat;
    const settings = chat ? await getSettings(env, chat) : undefined;
    await env.JOBS.send({
      kind: "callback",
      callback_id: cb.id,
      from: cb.from,
      chat: chat ?? { id: cb.from.id, type: "private" },
      message_id: cb.message?.message_id,
      text: cb.message?.text ?? "",
      data: cb.data ?? "",
      settings: settings ? cleanSettings(settings, (chat ?? {}).id) : undefined,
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
  // جلوگیری از «دوبار فرستادنِ» همان پست به GitHub (صف Cloudflare
  // حالت at-least-once دارد: اگر ack انجام نشود، پیام دوباره می‌آید)
  `CREATE TABLE IF NOT EXISTS dispatch_log (
     msg_key TEXT PRIMARY KEY,
     at TEXT NOT NULL DEFAULT (datetime('now')))`,
];

/**
 * 🛠 ساخت خودکار جدول‌ها — اگر جدولی نبود، همین‌جا ساخته می‌شود.
 * (دیگر لازم نیست schema.sql را دستی paste کنید؛ با هر ریکوست خودش را تعمیر می‌کند)
 * یادداشت: وضعیت به «خودِ شیء D1» گره خورده، نه به یک فلگ سراسری.
 */
let schemaCheckedFor = null;

async function ensureSchema(env) {
  if (!env.DB || schemaCheckedFor === env.DB) return;

  let baseOk = true;
  try {
    await env.DB.prepare("SELECT 1 FROM channels LIMIT 1").first();
  } catch {
    baseOk = false; // جدول نیست → می‌سازیم
  }

  if (!baseOk) {
    console.warn("⚠️ جدول D1 نبود — در حال ساخت خودکار...");
    for (const sql of MIGRATE_SQL) {
      try {
        await env.DB.prepare(sql).run();
      } catch (e) {
        console.error("migrate:", e);
      }
    }
    schemaCheckedFor = env.DB;

    try {
      await env.DB.prepare("SELECT 1 FROM channels LIMIT 1").first();
      console.warn("✅ جدول‌ها ساخته شدند");
    } catch (e) {
      console.error("❌ ساخت جدول ناموفق:", e);
      schemaCheckedFor = null; // دفعه‌ی بعد دوباره تلاش کن
      return;
    }
  }

  // جدول‌های «جدید» برای دیتابیس‌های قدیمی که قبلاً ساخته شده‌اند
  for (const t of ["dispatch_log"]) {
    try {
      await env.DB.prepare(`SELECT 1 FROM ${t} LIMIT 1`).first();
    } catch {
      try {
        await env.DB.prepare(
          `CREATE TABLE IF NOT EXISTS ${t} (
             msg_key TEXT PRIMARY KEY,
             at TEXT NOT NULL DEFAULT (datetime('now')))`
        ).run();
      } catch (e) {
        console.error(`migrate ${t}:`, e);
      }
    }
  }
  schemaCheckedFor = env.DB;
}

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

  // اگر جدول نبود، همین‌جا هم می‌سازیم تا گزارش درست باشد
  await ensureSchema(env);

  const parsedOwners = ownersOf(env);
  const maskId = (s) => (s.length > 5 ? `${s.slice(0, 3)}***${s.slice(-2)}` : "***");

  const out = {
    ok: true,
    version: VERSION,
    time: new Date().toISOString(),
    bindings: { DB: !!env.DB, JOBS: !!env.JOBS },
    verdict: [],
    secrets: {
      TELEGRAM_WEBHOOK_SECRET: !!env.TELEGRAM_WEBHOOK_SECRET,
      INTERNAL_TOKEN: !!env.INTERNAL_TOKEN,
      GITHUB_TOKEN: !!env.GITHUB_TOKEN,
      TELEGRAM_BOT_TOKEN: !!env.TELEGRAM_BOT_TOKEN,
    },
    vars: {
      GITHUB_REPO: env.GITHUB_REPO || "(خالی ❌)",
      GITHUB_EVENT: env.GITHUB_EVENT || "(پیش‌فرض: voicify-post)",
      owners_count: parsedOwners.length,
      // آیدی‌ها ماسک می‌شوند تا خروجی را بی‌خطر بتوانید به اشتراک بگذارید
      owners_detected: parsedOwners.map(maskId),
      ADMIN_IDS: parsedOwners.length
        ? "(تنظیم شده ✅)"
        : env.ADMIN_IDS == null
          ? "(این Variable اصلاً وجود ندارد ❌)"
          : "(خالی یا نامعتبر ❌)",
      // فقط وقتی چیزی پارس نشد کاراکترها را نشان بده تا علت دیده شود
      ...(parsedOwners.length
        ? {}
        : {
            ADMIN_IDS_codes: Array.from(String(env.ADMIN_IDS ?? ""))
              .slice(0, 24)
              .map((c) => c.charCodeAt(0)),
          }),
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

      // ── دامنه‌ی تنظیمات: تنظیمات سراسری (chat_id=0) + تعداد کانال‌ها ──
      try {
        const g = await rawSettings(env, GLOBAL_ID);
        out.settings_scope = g
          ? {
              global_row: "✅ ثبت شده",
              voice_id: g.voice_id,
              mode: g.mode,
              summarize: Number(g.summarize) ? "on" : "off",
              music: Number(g.music) ? "on" : "off",
              enabled: Number(g.enabled) ? 1 : 0,
              updated_at: g.updated_at || null,
            }
          : "⚠️ هنوز تنظیمات سراسری ذخیره نشده — یک‌بار در پیام خصوصی /settings بزنید";
        const c = await env.DB.prepare(
          "SELECT COUNT(*) AS n FROM channels WHERE chat_id <> 0"
        ).first();
        out.channels_registered = c ? c.n : null;

        // ⚠️ کانال‌هایی که سری اختصاصی دارند و پیش‌فرض سراسری را نادیده می‌گیرند
        try {
          const ovr = await listOverrides(env, g);
          out.channel_overrides = ovr.length
            ? ovr.map((o) => ({
                chat_id: o.chat_id,
                title: o.title,
                keys: o.keys.map((k) => `${k}=${g[k]}`),
              }))
            : "✅ هیچ کانالی سری اختصاصی ندارد";
        } catch (e) {
          out.channel_overrides = "❌ " + String(e);
        }
      } catch (e) {
        out.settings_scope = "❌ " + String(e);
      }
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
      const ts = (v) =>
        v ? new Date(Number(v) * 1000).toISOString().slice(0, 19).replace("T", " ") + " UTC" : null;
      out.telegram_webhook = j.ok
        ? {
            url: j.result.url || "(هیچ وب‌هوکی ثبت نشده ❌)",
            pending: j.result.pending_update_count,
            max_connections: j.result.max_connections ?? null,
            ip_address: j.result.ip_address || null,
            last_error: j.result.last_error_message || "(بدون خطا ✅)",
            last_error_date: ts(j.result.last_error_date),
          }
        : j;
      if (j.ok) {
        if (!j.result.url) {
          out.verdict.push("❌ هیچ وب‌هوکی ثبت نشده → تلگرام اصلاً به ورکر نمی‌فرستد");
        } else if (j.result.last_error_message) {
          const fresh =
            j.result.last_error_date &&
            Date.now() / 1000 - Number(j.result.last_error_date) < 600;
          out.verdict.push(
            (fresh ? "❌ " : "⚠️ (خطای قدیمی) ") +
              "آخرین خطای وب‌هوک تلگرام: " +
              j.result.last_error_message +
              (j.result.last_error_date ? `  @${ts(j.result.last_error_date)}` : "")
          );
        }
        if (j.result.pending_update_count > 10) {
          out.verdict.push(
            `⚠️ ${j.result.pending_update_count} آپدیت در صف تلگرام مانده (پردازش کند/خطا)`
          );
        }
      }
    } catch (e) {
      out.telegram_webhook = "❌ خطا: " + String(e);
      out.verdict.push("❌ اتصال به api.telegram.org ناموفق: " + String(e));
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
        // آیا GitHub Actions واقعاً فعال است؟ (تبدیل صدا بدون آن ممکن نیست)
        try {
          const aw = await fetch(
            `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows?per_page=1`,
            {
              headers: {
                "user-agent": "voicify-worker/1.0",
                authorization: `Bearer ${env.GITHUB_TOKEN}`,
                accept: "application/vnd.github+json",
                "x-github-api-version": "2022-11-28",
              },
            }
          );
          if (aw.status === 200) {
            const w = await aw.json().catch(() => ({}));
            out.github.actions = `✅ فعال — ${w.total_count ?? "?"} workflow ثبت شده`;
          } else if (aw.status === 404) {
            out.github.actions = "❌ Actions برای این مخزن در دسترس نیست (خاموش است)";
            out.verdict.push("❌ GitHub Actions غیرفعال است → تبدیل صدا/ویدیو کار نمی‌کند");
          } else {
            out.github.actions = `⚠️ HTTP ${aw.status} — scope توکن یا وضعیت Actions را چک کن`;
            out.verdict.push(`⚠️ بررسی Actions ممکن نشد (HTTP ${aw.status})`);
          }
        } catch (e) {
          out.github.actions = "❌ " + String(e);
        }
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

  // ── جمع‌بندی سریع: کدام قطعه قطع است ──
  if (!env.TELEGRAM_BOT_TOKEN) {
    out.verdict.push(
      "❌ TELEGRAM_BOT_TOKEN (Secret) تنظیم نشده → دستورات و دکمه‌ها اصلاً جواب نمی‌دهند"
    );
  }
  if (!env.TELEGRAM_WEBHOOK_SECRET) {
    out.verdict.push("❌ TELEGRAM_WEBHOOK_SECRET تنظیم نشده → وب‌هوک همه را 401 رد می‌کند");
  }
  if (!env.DB) out.verdict.push("❌ BINDING با نام DB وجود ندارد");
  if (!env.JOBS) out.verdict.push("❌ BINDING با نام JOBS وجود ندارد");
  if (!parsedOwners.length) {
    out.verdict.push(
      "❌ Variable با نام ADMIN_IDS خالی است → هیچ‌کس «مدیر ارشد» نیست و " +
        "دکمه‌های تنظیمات پاسخ 🔒 می‌دهند. مقدار: آیدی عددی خودتان (مثلاً 123456789)"
    );
  }
  if (out.tables) {
    for (const [t, st] of Object.entries(out.tables)) {
      if (st !== "✅") {
        out.verdict.push(
          `❌ جدول ${t} ساخته نشد (ساخت خودکار هم نگرفت) → /migrate?key=... را باز کن`
        );
      }
    }
  }
  if (!out.verdict.length) out.verdict.push("✅ همه‌ی قطعات پایه سالم است");

  return json(out, 200);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    try {
      if (request.method === "GET" && (url.pathname === "/" || url.pathname === "/healthz")) {
        return json({ ok: true, service: "voicify-worker", version: VERSION });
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
        await ensureSchema(env);

        if (request.method === "POST" && url.pathname === "/internal/reports") {
          await reportJob(env, await request.json());
          return json({ ok: true });
        }

        const m = url.pathname.match(/^\/api\/channels\/(-?\d+)$/);
        if (m) {
          const chatId = Number(m[1]);
          const scopeChat = { id: chatId, type: chatId === GLOBAL_ID ? "private" : "channel" };
          if (request.method === "GET") return json(await getSettings(env, scopeChat));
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
            const init = chatId === GLOBAL_ID ? null : await rawSettings(env, GLOBAL_ID);
            await upsertChannel(env, chatId, patch, meta, init);
            return json(await getSettings(env, scopeChat));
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
        const key = dispatchKey(msg.body);
        try {
          // ⛔ جلوگیری از dispatch دوباره (ریشه‌ی «دو ویس تکراری»)
          if (!(await claimDispatch(env, key))) {
            console.log("dispatch تکراری نادیده گرفته شد:", key);
            msg.ack();
            continue;
          }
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
          // ادعا را آزاد کن تا تلاش بعدی بتواند واقعاً بفرستد
          await releaseDispatch(env, key);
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
