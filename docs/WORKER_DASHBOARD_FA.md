# 🧩 راهنمای نصب Worker در داشبورد Cloudflare (بدون npm)

این نسخه **تک‌فایل** است و بدون هیچ دستور فرمان، مستقیم در داشبورد paste می‌شود.

---

## گام ۱ — ساخت D1 (دیتابیس رایگان)

1. داشبورد Cloudflare → **Workers & Pages → Create → D1 SQL database**
2. نام: `voicify`
3. بعد از ساخت، سربرگ **Console** را باز کنید
4. محتوای فایل [`../worker/schema.sql`](../worker/schema.sql) را عیناً paste و **Execute** کنید
   (تعداد کمی CREATE TABLE است؛ یک‌بار کافی است)

---

## گام ۲ — ساخت Queue (صف)

1. داشبورد → **Workers & Pages → Queues → Create queue**
2. ساخت دو صف:
   - `voicify-jobs`
   - `voicify-dlq`
3. در صف `voicify-jobs`: تب **Settings** → **Consumer** → حداکثر تلاش مجدد `3` و DLQ را `voicify-dlq` بگذارید

---

## گام ۳ — ساخت Worker

1. **Workers & Pages → Create → Create Worker → Start with code**
2. نام: `voicify-worker`
3. کل کد [`../worker/standalone/index.js`](../worker/standalone/index.js) را جایگزین کنید
4. **Settings → Bindings → Add:**
   - `D1 database` → Variable name: `DB` → پایگاه‌داده: `voicify`
   - `Queue` → Variable name: `JOBS` → queue: `voicify-jobs`

---

## گام ۴ — متغیرها و اسرار

**Variables (تنظیمات عمومی):**

| نام | مقدار |
|---|---|
| `GITHUB_REPO` | `کاربر/مخزن` — مثلاً `mahdi/voicify` (مسیر اصلی اجرا) |
| `GITHUB_EVENT` | خالی بگذارید (پیش‌فرض: `voicify-post`) |
| `ADMIN_IDS` | آیدی تلگرام شما (عدد) — فیلتر زودهنگام پیام‌های خصوصی |
| `GUEST_TTS` | `1` (پیش‌فرض) یا `0` = فقط مالک بتواند تبدیل کند |
| `SERVICE_URL` | فقط حالت جایگزین (سرویس پایتون مستقل) — خالی بگذارید |

**Secrets (سری):**

| نام | مقدار |
|---|---|
| `TELEGRAM_WEBHOOK_SECRET` | یک رشته تصادفی، مثلاً `openssl rand -hex 24` |
| `INTERNAL_TOKEN` | یک رشته تصادفی دیگر (باید با `WORKER_INTERNAL_TOKEN` در Actions یکسان باشد) |
| `GITHUB_TOKEN` | توکن GitHub کلاسیک با تیک **`repo`** — از Developer settings بسازید |

> `TELEGRAM_BOT_TOKEN` در این ورکر **لازم نیست** — همه‌ی ارسال‌ها با GitHub Actions انجام می‌شود.

---

## گام ۴.۵ — زمان‌بندی پشتیبان (رایگان)

زمان‌بندی **در خود گیت‌هاب** است، نه ورکر:

- فایل `.github/workflows/bot.yml` هر ساعت (`7 * * * *`) اجرا می‌شود
- کارش: بررسی سلامت وب‌هوک، ترمیم آن در صورت خرابی، و **فعال نگه‌داشتن مخزن**
  تا گیت‌هاب زمان‌بندی را غیرفعال نکند

> اگر خواستید، می‌توانید به ورکر هم یک Cron Trigger بدهید (Settings → Triggers → `*/20 * * * *`)
> ولی **لازم نیست.**

---

## گام ۵ — استقرار

**Deploy** را بزنید. آدرسی شبیه این می‌گیرید:

```
https://voicify-worker.YOUR.workers.dev
```

تست:
```bash
curl https://voicify-worker.YOUR.workers.dev/healthz
# → {"ok":true,"service":"voicify-worker"}
```

> این آدرس را در Secret `WORKER_API_URL` مخزن گیت‌هاب (گام ۲ از [`DEPLOY_FA.md`](DEPLOY_FA.md)) بگذارید.

---

## گام ۶ — ثبت وب‌هوک تلگرام

```bash
python scripts/set_webhook.py \
  --url https://voicify-worker.YOUR.workers.dev/telegram/webhook \
  --secret <همان TELEGRAM_WEBHOOK_SECRET>
```

یا دستی:
```bash
curl "https://api.telegram.org/bot<TOKEN>/setWebhook" \
  -d "url=https://voicify-worker.YOUR.workers.dev/telegram/webhook" \
  -d "secret_token=<SECRET>" \
  -d "allowed_updates=[\"channel_post\",\"edited_channel_post\",\"message\",\"callback_query\"]"
```

---

## 🩺 عیب‌یابی

| خطا | دلیل |
|---|---|
| `unauthorized` (401) | `TELEGRAM_WEBHOOK_SECRET` با مقدار `setWebhook` یکی نیست |
| `not found` (404) | مسیر اشتباه است — باید `/telegram/webhook` باشد |
| `no such table: channels` | schema.sql اجرا نشده (گام ۱) |
| در لاگ: `نه GITHUB_REPO و نه SERVICE_URL تنظیم شده` | متغیر `GITHUB_REPO` خالی است |
| در لاگ: `github 401/404` | `GITHUB_TOKEN` نامعتبر است یا `GITHUB_REPO` اشتباه |
| پست‌ها نمی‌آیند | `curl .../healthz` و سپس `getWebhookInfo` را چک کنید |

لاگ زنده:
```bash
# از خط فرمان (اگر wrangler دارید)
npx wrangler tail
# یا از تب Logs در داشبورد ورکر
```

---

## 🔄 جایگزین: استقرار با wrangler (برای توسعه‌دهنده‌ها)

اگر Node.js دارید، نسخه‌ی چند-فایل TypeScript هم هست:

```bash
cd worker
npm install
npx wrangler d1 create voicify        # آیدی را در wrangler.toml بگذارید
npx wrangler d1 execute voicify --remote --file=./schema.sql
npx wrangler secret put TELEGRAM_WEBHOOK_SECRET
npx wrangler secret put INTERNAL_TOKEN
npx wrangler deploy
```
