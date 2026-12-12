/**
 * مسیرهای عمومی (بدون INTERNAL_TOKEN) — رایگان و بدون میزبان جدا:
 *   /audio/<file_id>        پروکسی صدای پست‌های ارسال‌شده (فقط file_idهایی که خود ربات فرستاده)
 *   /rss/<chat>.xml?t=...   فید پادکست صوتی هر کانال (امضاشده)
 *   /player/<chat>?t=...    صفحه‌ی پخش‌کننده‌ی صداها با کنترل سرعت (امضاشده)
 *
 * توکن ربات هیچ‌وقت به مرورگر نمی‌رسد: Worker فایل را از تلگرام می‌گیرد و استریم می‌کند.
 */
import type { Env } from "./env";

const enc = new TextEncoder();

/** توکن امضاشده‌ی یک کانال (۳۲ نویسه‌ی hex از HMAC-SHA256) */
export async function tokenFor(secret: string, chatId: number): Promise<string> {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(String(chatId)));
  return [...new Uint8Array(sig)].slice(0, 16).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function authorized(env: Env, chatId: number, token: string | null): Promise<boolean> {
  if (!env.RSS_SECRET || !token) return false;
  return token === (await tokenFor(env.RSS_SECRET, chatId));
}

function xml(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

async function streamAudio(env: Env, fileId: string): Promise<Response> {
  const known = await env.DB.prepare("SELECT 1 AS x FROM jobs WHERE voice_file_id = ? LIMIT 1")
    .bind(fileId)
    .first();
  if (!known || !env.TELEGRAM_BOT_TOKEN) return new Response("not found", { status: 404 });

  const info = await fetch(
    `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/getFile?file_id=${encodeURIComponent(fileId)}`
  ).then((r) => r.json<{ ok: boolean; result?: { file_path?: string } }>());
  const path = info.result?.file_path;
  if (!info.ok || !path) return new Response("gone", { status: 410 });

  const file = await fetch(`https://api.telegram.org/file/bot${env.TELEGRAM_BOT_TOKEN}/${path}`);
  return new Response(file.body, {
    status: file.status,
    headers: { "content-type": "audio/ogg", "cache-control": "public, max-age=3600" },
  });
}

async function voiceRows(env: Env, chat: number) {
  const rows = await env.DB.prepare(
    `SELECT voice_file_id, created_at FROM jobs
     WHERE chat_id = ? AND voice_file_id IS NOT NULL AND status = 'done'
     ORDER BY created_at DESC LIMIT 50`
  )
    .bind(chat)
    .all<{ voice_file_id: string; created_at: string }>();
  return rows.results ?? [];
}

async function feed(env: Env, url: URL, chat: number): Promise<Response> {
  if (!(await authorized(env, chat, url.searchParams.get("t")))) return new Response("forbidden", { status: 403 });
  const items = (await voiceRows(env, chat))
    .map((r) => {
      const pub = new Date(r.created_at.replace(" ", "T") + "Z").toUTCString();
      return `<item><title>${xml(r.created_at)}</title><guid isPermaLink="false">${xml(r.voice_file_id)}</guid>` +
        `<pubDate>${pub}</pubDate><enclosure url="${xml(url.origin)}/audio/${xml(r.voice_file_id)}" type="audio/ogg"/></item>`;
    })
    .join("");
  const body = `<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>` +
    `<title>Voicify — کانال ${chat}</title><description>پست‌های صوتی کانال</description>` +
    `<link>${xml(url.origin)}</link>${items}</channel></rss>`;
  return new Response(body, { headers: { "content-type": "application/rss+xml; charset=utf-8" } });
}

async function player(env: Env, url: URL, chat: number): Promise<Response> {
  const token = url.searchParams.get("t");
  if (!(await authorized(env, chat, token))) return new Response("forbidden", { status: 403 });
  const rows = await voiceRows(env, chat);
  const list = rows
    .map((r) => `<li><span>${xml(r.created_at)}</span><audio controls preload="none" src="/audio/${xml(r.voice_file_id)}"></audio></li>`)
    .join("");
  const html = `<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Voicify — پخش</title>
<style>body{font-family:system-ui,sans-serif;background:#14162b;color:#eee;margin:0;padding:16px}
h1{font-size:20px}li{list-style:none;background:#1f2243;border-radius:12px;padding:12px;margin:10px 0;display:flex;flex-direction:column;gap:8px}
audio{width:100%}span{font-size:13px;opacity:.8}.speed{margin:8px 0}</style></head><body>
<h1>🎙️ Voicify — پست‌های صوتی</h1>
<div class="speed">سرعت پخش: <select id="rate"><option value="0.75">۰٫۷۵</option><option value="1" selected>۱</option><option value="1.25">۱٫۲۵</option><option value="1.5">۱٫۵</option><option value="2">۲</option></select></div>
<ul>${list || "<li>هنوز صدایی نیست.</li>"}</ul>
<script>const r=document.getElementById('rate');r.onchange=()=>document.querySelectorAll('audio').forEach(a=>a.playbackRate=+r.value);
document.querySelectorAll('audio').forEach(a=>a.addEventListener('play',()=>a.playbackRate=+r.value));</script>
</body></html>`;
  return new Response(html, { headers: { "content-type": "text/html; charset=utf-8" } });
}

/** اگر مسیر عمومی باشد پاسخ می‌دهد؛ در غیر این صورت null. */
export async function handlePublic(request: Request, env: Env, url: URL): Promise<Response | null> {
  if (request.method !== "GET") return null;
  const audio = url.pathname.match(/^\/audio\/([\w-]{8,200})$/);
  if (audio) return streamAudio(env, audio[1]);
  const rss = url.pathname.match(/^\/rss\/(-?\d+)\.xml$/);
  if (rss) return feed(env, url, Number(rss[1]));
  const pl = url.pathname.match(/^\/player\/(-?\d+)$/);
  if (pl) return player(env, url, Number(pl[1]));
  return null;
}
