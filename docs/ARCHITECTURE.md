# 🧠 معماری Voicify

## چرا دو لایه؟

| لایه | زبان | مسئولیت |
|---|---|---|
| **Cloudflare Worker** | TypeScript | لبه‌ی اینترنت: اعتبارسنجی وب‌هوک، تشخیص آپدیت تکراری، خواندن تنظیمات از D1، صف کردن با retry، ارسال آمار |
| **سرویس پایتون** | Python/FastAPI | پردازش واقعی: پاک‌سازی متن، خلاصه‌سازی، TTS، ffmpeg، ارسال پیام به تلگرام |

دلیل: Worker فقط جاوااسکریپت اجرا می‌کند و موتورهای TTS پایتونی‌اند؛
از طرفی محاسبات سنگین (TTS/ویدیو) باید بیرون از محدودیت‌های CPU ورکر باشد.

---

## جریان یک پست

```
1. ادمین پست می‌گذارد
2. تلگرام → POST {WORKER}/telegram/webhook
3. Worker:
     a. هدر X-Telegram-Bot-Api-Secret-Token را چک می‌کند
     b. update_id را در جدول updates ثبت می‌کند (dedupe)
     c. اگر متن با "/" شروع شد → دستور است
     d. تنظیمات کانال را از D1 می‌خواند
     e. payload را در صف voicify-jobs می‌گذارد و 200 برمی‌گرداند
4. مصرف‌کننده صف → POST {SERVICE}/internal/job  (با هدر x-internal-token)
5. سرویس 202 برمی‌گرداند و Job را در صف داخلی می‌گذارد
6. مصرف‌کننده صف داخلی (سریال، حفظ rate-limit):
     - parse → اگر "/" بود → handle_command
     - textprep.prepare: پاک‌سازی + تشخیص زبان
     - quota_ok: سقف روزانه
     - summarize (اگر روشن و متن > 1600 کاراکتر)
     - split_long → قطعه‌ها
     - برای هر قطعه:
         engines.synthesize:  edge-tts → gTTS → Piper
         media.to_voice:      loudnorm + opus/ogg (+ موزیقی)
         mode=video|both:     Pillow(poster) → ffmpeg → mp4
         sendVoice / sendVideo (به‌عنوان reply پست اصلی)
     - ذخیره message_id ها (برای ادیت بعدی) + finish_job
     - report → Worker /internal/reports → D1.jobs + usage_daily
```

## جریان «ادیت پست»

1. ادمین پست را ویرایش می‌کند → `edited_channel_post`
2. Worker چک می‌کند `edit_updates` روشن باشد
3. سرویس پیام‌های قبلی همان پست را با `deleteMessage` پاک می‌کند
4. خروجی جدید تولید و ارسال می‌شود

## جریان «دکمه شیشه‌ای»

1. ادمین `/settings` می‌زند → پیام با `InlineKeyboardMarkup`
2. کلیک → `callback_query` → Worker → سرویس
3. کنترل دسترسی با `getChatAdministrator` (کش ۶۰ ثانیه)
4. `PUT /api/channels/{id}` در Worker → D1
5. ویرایش پیام تنظیمات با کیبورد به‌روز

---

## مدل داده

**D1 ( Worker ):**
- `channels` — تنظیمات هر کانال (مصدر حقیقت)
- `jobs` — لاگ وضعیت تبدیل‌ها (آمار/دیباگ)
- `updates` — جلوگیری از پردازش تکراری
- `usage_daily` — شمارنده روزانه

**SQLite ( سرویس ):**
- `channels` — فقط در حالت مستقل (بدون Worker)
- `usage_daily` — سقف روزانه در نقطه‌ی اجرا
- `renders` — آیدی پیام‌های ارسال‌شده برای هر پست (برای ادیت)
- `jobs` — وضعیت اجرای در حال جریان

---

## زنجیره پشتیبان موتورها

```
edge-tts (Microsoft Neural — فارسی/انگلیسی، بدون کلید)
   ↓ خطا/محدودیت نرخ
gTTS (Google Translate — بدون کلید)
   ↓ خطا
Piper (محلی و آفلاین — اگر نصب باشد)
   ↓
AllEnginesFailed → ثبت خطا در jobs، بدون شکستن صف
```

---

## تصمیم‌های طراحی مهم

1. **پاسخ ۲۰۰ فوری به تلگرام** — اگر پردازش طول بکشد تلگرام webhook را قطع می‌کند؛ به همین دلیل صف.
2. **پردازش سریال داخل سرویس** — از rate-limit تلگرام (۳۰ پیام/ثانیه) محافظت می‌کند.
3. **تنظیمات داخل payload** — سرویس برای هر پست نیاز به فراخوانی مجدد D1 ندارد.
4. **دو DB با مالکیت جدا** — D1 برای تنظیمات (مالک Worker)، SQLite برای وضعیت اجرا (مالک سرویس).
5. **piper** به‌عنوان آخرین لایه تا ربات در بدترین شرایط هم صدا تولید کند.
