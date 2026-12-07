# 🚀 راهنمای کامل استقرار Voicify (رایگان)

> ✅ **مسیر نهایی و پیشنهادی:** [`DEPLOY_FA.md`](DEPLOY_FA.md)
> — **GitHub Actions + Cloudflare Worker** (رایگان، بدون کارت، بدون سرور شخصی)
>
> این سند برای حالت‌های **جایگزین** (VPS / Docker) و جزئیات داخلی است.

---

## گام ۰ — پیش‌نیازها

| چیز | از کجا |
|---|---|
| توکن ربات | [@BotFather](https://t.me/BotFather) → `/newbot` |
| حساب Cloudflare (رایگان، بدون کارت) | https://dash.cloudflare.com/sign-up |
| حساب GitHub (رایگان، بدون کارت) | https://github.com/signup |
| کلید Gemini (اختیاری، رایگان) | https://aistudio.google.com/apikey |

---

## گام ۱ — دیتابیس D1 و صف در Cloudflare

```bash
cd worker
npm install

# ساخت D1 — آیدی برگشتی را در wrangler.toml جایگذاری کنید
npx wrangler d1 create voicify
# سپس schema را اجرا کنید
npx wrangler d1 execute voicify --remote --file=./schema.sql
```

ساخت صف:
1. در داشبورد Cloudflare → **Workers & Pages → Queues**
2. ساخت صف `voicify-jobs` و `voicify-dlq`
3. یا فقط `npx wrangler deploy` بزنید — با تعریف‌های `wrangler.toml` صف‌ها ساخته می‌شوند.

---

## گام ۲ — اسرار Worker

```bash
cd worker
npx wrangler secret put TELEGRAM_BOT_TOKEN        # توکن BotFather
npx wrangler secret put TELEGRAM_WEBHOOK_SECRET   # یک رشته تصادفی، مثلاً:  %openssl rand -hex 24%
npx wrangler secret put INTERNAL_TOKEN            # یک رشته تصادفی مشترک با سرویس پایتون
```

در `wrangler.toml` مقدار `SERVICE_URL` را بعد از استقرار سرویس پایتون (گام ۴) پر کنید.

---

## گام ۳ — استقرار Worker

```bash
cd worker
npx wrangler deploy
```

آدرسی مثل `https://voicify-worker.<account>.workers.dev` می‌گیرید.

تست:
```bash
curl https://voicify-worker.<account>.workers.dev/healthz
```

---

## گام ۴ — اجرای منطق

### گزینه A) GitHub Actions (پیشنهادی — رایگان، بدون کارت) ✅

مسیر نهایی همین است و راهنمای کامل‌اش در [`DEPLOY_FA.md`](DEPLOY_FA.md) است:

- مخزن **عمومی** در گیت‌هاب + فایل `.github/workflows/bot.yml`
- اسرار: `BOT_TOKEN`، `WORKER_API_URL`، `WORKER_INTERNAL_TOKEN`، `TELEGRAM_WEBHOOK_SECRET`
- هر پست → Worker → `repository_dispatch` → اجرای اکشن
- هر ساعت → اجرای پشتیبان (سلامت وب‌هوک + فعال نگه‌داشتن مخزن)

> ⚠ سرویس‌های Docker/Gradio روی Hugging Face Spaces **دیگر رایگان نیستند**
> (طبق مستندات HF، ساخت Space روی compute نیازمند پلن پولی است).

### گزینه B) هر VPS رایگان (Oracle Cloud Always Free)

```bash
# روی سرور
git clone <repo> && cd voicify/service
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# ffmpeg: sudo apt install -y ffmpeg
# اجرا با systemd یا:
nohup uvicorn app.main:app --host 0.0.0.0 --port 8000 &
```

### گزینه C) Docker (هر جا)

```bash
cd voicify
docker compose up --build -d
```

تست:
```bash
curl https://<your-service>/health
```

---

## گام ۵ — ثبت Webhook

```bash
# تولید: وب‌هوک روی Worker
python scripts/set_webhook.py \
  --url https://voicify-worker.<account>.workers.dev/telegram/webhook \
  --secret <همان TELEGRAM_WEBHOOK_SECRET>

# یا از خط فرمان تلگرام:
curl "https://api.telegram.org/bot<TOKEN>/setWebhook" \
  -d "url=https://voicify-worker.<account>.workers.dev/telegram/webhook" \
  -d "secret_token=<SECRET>"
```

---

## گام ۶ — اتصال به کانال

1. ربات را به کانال اضافه کنید و **Admin** کنید
   (اختیارها: Post Messages، Delete Messages — برای ادیت پست)
2. در کانال: `/settings`
3. نوع خروجی را انتخاب کنید: `🔊 صوت` / `🎬 ویدیو` / `هر دو`
4. یک پست بگذارید → چند ثانیه بعد خروجی می‌آید ✅

---

## 🩺 عیب‌یابی

| مشکل | بررسی |
|---|---|
| هیچ اتفاقی نمی‌افتد | `curl .../healthz` روی Worker — وب‌هوک ثبت است؟ `getWebhookInfo` را ببینید |
| `unauthorized` | `TELEGRAM_WEBHOOK_SECRET` در Worker با `--secret` یکی نیست |
| `service responded 502` | `SERVICE_URL` در wrangler.toml اشتباه است یا سرویس خواب است |
| پست عکس بدون کپشن | طبیعی است — متنی برای خواندن نیست |
| کیفیت صدای فارسی بد است | یکی از سه حالت دیلرا را امتحان کنید: `/voice fa-dilara` · `/voice fa-dilara-slow` · `/voice fa-dilara-deep` — یا متغیر `EDGE_RATE` (مثل `-15%`) را در Actions عوض کنید |
| خطای ffmpeg | `apt install ffmpeg` / `winget install ffmpeg` |
| ویدیو بدون متن فارسی / حروف پراکنده | در لاگ Actions چهار خط `[preflight]` را ببینید (شکل‌دهی + فونت). فونت با `python scripts/get_font.py` ساخته می‌شود |

### لاگ‌ها
```bash
# Worker
npx wrangler tail

# سرویس
docker compose logs -f     # یا خروجی uvicorn
```

---

## 🔐 نکات امنیتی

- `TELEGRAM_WEBHOOK_SECRET` و `INTERNAL_TOKEN` را هرگز در گیت نگذارید (در `.gitignore` هستند).
- endpoint داخلی `/internal/job` فقط با هدر `x-internal-token` باز می‌شود.
- Worker فقط دستورات داخل کانال را می‌پذیرد؛ در کانال فقط ادمین‌ها می‌توانند پست بگذارند.
- دکمه‌های شیشه‌ای هم با `getChatAdministrator` کنترل می‌شوند.

## 💰 هزینه

| مورد | هزینه |
|---|---|
| Cloudflare Worker + D1 + Queue | ۰ (پلن Free) |
| Hugging Face Space / VPS رایگان | ۰ |
| TTS (edge-tts / gTTS / Piper) | ۰ |
| Gemini (اختیاری) | ۰ (تیر رایگان) |
| Bot API تلگرام | نامحدود و رایگان |
| **جمع** | **۰ ریال** 🎉 |
