# 🚀 استقرار کامل Voicify — رایگان، بدون کارت بانکی، بدون سرور شخصی

> **معماری نهایی:** تلگرام → **Cloudflare Worker** (همیشه‌آنلاین) → **GitHub Actions** (اجرای رایگان)

---

## تصویر کلی

```
📱 پست در کانال تلگرام
      │  وب‌هوک (چند میلی‌ثانیه)
      ▼
☁️  Cloudflare Worker  ──  اعتبارسنجی secret، جلوگیری از تکرار،
   (D1: تنظیمات کانال)      خواندن تنظیمات از D1، صف (Queue)
      │  repository_dispatch
      ▼
🐙  GitHub Actions      ──  نصب سریع پکیج‌ها → edge-tts → صدا
   (رایگان، هر پست یک‌بار)   → رندر ویدیوی متحرک → ارسال به کانال
      │
      ▼
📱  پیام صوتی / ویدیو در کانال
```

| لایه | سرویس | هزینه | شرط |
|---|---|---|---|
| وب‌هوک + صف + دیتابیس تنظیمات | Cloudflare Worker + D1 + Queues | ۰ | بدون کارت |
| اجرای منطق (TTS/ویدیو/ارسال) | GitHub Actions | ۰ | مخزن **عمومی** |
| TTS | edge-tts (مایکروسافت) | ۰ | — |
| زمان‌بندی پشتیبان (ساعتی) | GitHub `schedule` | ۰ | — |

**نکته:** سیستم خودت درگیر نمی‌شود و از آنجا که Actions خارج از ایران است،
`api.telegram.org` مستقیم در دسترس است.

---

## گام ۰ — پیش‌نیازها (۵ دقیقه)

- [ ] ربات بسازید: [@BotFather](https://t.me/BotFather) → `/newbot` → توکن را یادداشت کنید
- [ ] حساب **Cloudflare** (رایگان، بدون کارت) → dash.cloudflare.com
- [ ] حساب **GitHub** (رایگان) → github.com
- [ ] دو رشته‌ی تصادفی بسازید (`openssl rand -hex 24` یا هر تولیدکننده‌ای):
      - یکی برای `TELEGRAM_WEBHOOK_SECRET`
      - یکی برای `INTERNAL_TOKEN`

---

## گام ۱ — مخزن گیت‌هاب

1. github.com → **New repository**
   - Name: `voicify`
   - Visibility: **Public** ← مهم (اجرای نامحدود Actions فقط برای مخزن عمومی)
   - با README خالی ساخته نشود یا شود، فرقی ندارد
2. کد پروژه را push کنید (روی این سیستم `git` نصب است)

---

## گام ۲ — اسرار Actions

مخزن → **Settings → Secrets and variables → Actions → New repository secret**

| نام (Secret) | مقدار |
|---|---|
| `BOT_TOKEN` | توکن @BotFather |
| `WORKER_API_URL` | آدرس ورکر — مثل `https://voicify.xxx.workers.dev` (بدون `/` انتهایی) |
| `WORKER_INTERNAL_TOKEN` | همان `INTERNAL_TOKEN` |
| `TELEGRAM_WEBHOOK_SECRET` | همان secret مرحله‌ی ۰ |
| `ADMIN_IDS` | **آیدی تلگرام خودت** (عدد) — از `/whoami` در ربات بگیرید |

و در تب **Variables**:

| نام (Variable) | مقدار |
|---|---|
| `VIDEO_STYLE` | `karaoke` (پیش‌فرض) یا `static` |
| `GUEST_TTS` | `1` = کاربران عادی هم در پیام خصوصی صدا بگیرند · `0` = فقط تو |

> اسرار پس از ایجاد قابل ویرایش نیستند (باید Delete و دوباره ساخت) — پس مقادیر را درست نگه دارید.

---

## گام ۳ — Cloudflare Worker (بدون npm، paste دستی)

راهنمای تصویری: [`WORKER_DASHBOARD_FA.md`](WORKER_DASHBOARD_FA.md)

1. **D1** بسازید (نام: `voicify`) → در Console محتوای `worker/schema.sql` را Execute کنید
2. **Queues** بسازید: `voicify-jobs` + `voicify-dlq` (مصرف‌کننده‌ی `voicify-jobs` ← DLQ)
3. **Create Worker** → کل `worker/standalone/index.js` را paste کنید
4. **Bindings**: D1 با نام `DB` · Queue با نام `JOBS`
5. **Variables**: `GITHUB_REPO` = `کاربر/voicify`
6. **Secrets**:

   | نام | مقدار |
   |---|---|
   | `TELEGRAM_WEBHOOK_SECRET` | همان مرحله ۰ |
   | `INTERNAL_TOKEN` | همان مرحله ۰ |
   | `TELEGRAM_BOT_TOKEN` | **توکن ربات** — ⚠️ **اجباری**: بدون این Secret دستورها و دکمه‌ها از مسیر قدیمی و GitHub Actions عبور می‌کنند و با هر `/start` یک اجرای Actions می‌سوزد |
   | `GITHUB_TOKEN` | توکن GitHub — **Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate** با تیک **`repo`** |

   **Variables** (بخش Settings → Variables):
   `GITHUB_REPO` = `کاربر/voicify` · `ADMIN_IDS` = آیدی عددی شما · `GUEST_TTS` = `1`

> **قانون طلایی:** GitHub Actions **فقط و فقط** برای «تبدیل متن → صدا/ویدیو» بیدار می‌شود.
> همه‌ی دستورها، دکمه‌ها، آمار و لاگ‌ها داخل خودِ ورکر با D1 انجام می‌شوند → مصرف سهمیه‌ی رایگان صفر.

7. **Deploy** → آدرس `https://voicify-worker.YOUR.workers.dev` را یادداشت کنید
8. آدرس را در Secret `WORKER_API_URL` گام ۲ هم بگذارید

---

## گام ۴ — ثبت وب‌هوک تلگرام

### روش ۱ — پاورشل (روی ویندوز، فوری) ⭐

اسکریپت آماده است: [`scripts/set_webhook.ps1`](../scripts/set_webhook.ps1)

```powershell
cd "C:\Users\m hajiabadi\Documents\Default Project\voicify"

.\scripts\set_webhook.ps1 `
  -BotToken "123456:AAH..." `
  -WebhookUrl "https://voicify-worker.YOUR.workers.dev/telegram/webhook" `
  -Secret "YOUR_TELEGRAM_WEBHOOK_SECRET"
```

فقط وضعیت را ببینید:
```powershell
.\scripts\set_webhook.ps1 -BotToken "123456:AAH..." -Info
```

اگر اتصال برقرار نشد (پیام «اتصال برقرار نشد»)، پراکسی بدهید:
```powershell
.\scripts\set_webhook.ps1 -BotToken "..." -WebhookUrl "..." -Secret "..." -Proxy "http://127.0.0.1:10808"
```

> اجرای فایل‌های ps1 اگر با خطای ExecutionPolicy مواجه شد:
> ```powershell
> powershell -ExecutionPolicy Bypass -File .\scripts\set_webhook.ps1 -BotToken "..." -WebhookUrl "..." -Secret "..."
> ```

### روش ۲ — خودکار از GitHub Actions (بدون نیاز به ویندوز)

تب **Actions** مخزن → **Run workflow** → در لاگ دنبال `[keepalive] ✅ وب‌هوک دوباره ثبت شد` بگردید.

### تست

```powershell
.\scripts\set_webhook.ps1 -BotToken "..." -Info
curl https://voicify-worker.YOUR.workers.dev/healthz      # {"ok":true,...}
```

---

## گام ۵ — اتصال کانال (هیچ دستوری لازم نیست)

1. ربات را در کانال **Admin** کنید (همه‌ی دسترسی‌ها)
2. یک پست بگذارید → حدود ۱ تا ۲ دقیقه بعد:
   - حالت `voice` → پیام صوتی
   - حالت `video` → ویدیوی عمودی متحرک (کاراوکه)
   - حالت `both` → هر دو
3. در کانال `/settings` بزنید تا پنل تنظیمات باز شود

---

## 🔐 سطوح دسترسی

| سطح | چه کسی | چه می‌تواند بکند |
|---|---|---|
| 👑 **مالک** | آیدی‌های داخل Secret `ADMIN_IDS` | همه‌چیز، در هر چت و در پیام خصوصی |
| 🛡️ **ادمین چت** | ادمین‌های کانال/گروه (از خود تلگرام) | تنظیمات، `/jobs` و `/stats` همان کانال |
| 👤 **کاربر عادی** | بقیه | فقط `/start` `/help` `/ping` `/status` `/whoami` (+ تبدیل متن به صدا در خصوصی اگر `GUEST_TTS=1`) |

### 📟 منوی `/start`

با `/start` (یا `/help` یا `/menu`) یک منوی دکمه‌دار باز می‌شود که **متناسب با سطح دسترسی شما تغییر می‌کند:**

| دکمه | دستور | چه می‌کند | چه کسی |
|---|---|---|---|
| ⚙️ تنظیمات | `/settings` | پنل دکمه‌های شیشه‌ای | 👑🛡️ |
| 📊 آمار | `/stats [روز]` | آمار روزانه‌ی تبدیل‌ها | 👑🛡️ |
| 📋 تبدیل‌ها | `/jobs` | **لاگ ۱۰ تبدیل آخر** (✅/❌، خطا، زمان، مدت) | 👑🛡️ |
| 🩺 وضعیت | `/status` | تنظیمات فعلی + آمار | 👑🛡️ |
| 🆔 آیدی من | `/whoami` | آیدی عددی + سطح دسترسی + آیدی چت | همه |
| ❓ راهنما | `/help` | همین منو | همه |
| 🔄 به‌روزرسانی | `/menu` | رفرش منو | 👑🛡️ |

**مثال `/jobs`:**
```
📋 آخرین تبدیل‌ها
کانال: کانال من

✅ 12/06 01:23 · 🔊 صوت · 480 نویسه · 4.2s
❌ 12/06 01:10 · 🎬 ویدیو · 92 نویسه
    ↳ ⚠️ خطای ارسال به تلگرام

──────────────
✅ موفق: 42
❌ ناموفق: 1
```

### 📌 گرفتن آیدی خودتان
1. راحت‌ترین راه: به [@userinfobot](https://t.me/userinfobot) پیام بدهید → عدد آیدی‌تان را نشان می‌دهد
   (یا بعد از راه‌اندازی، در ربات خودمان `/whoami` بزنید)
2. همان عدد را در Secret `ADMIN_IDS` بگذارید (برای چند نفر با کاما: `111,222`)

> ⚠️ اگر `ADMIN_IDS` خالی باشد، در پیام خصوصی **هیچ‌کس** به پنل دسترسی ندارد
> (فقط ادمین‌های هر کانال می‌توانند تنظیمات همان کانال را عوض کنند). پس حتماً پرش کنید.

---

## ⏱ زمان‌بندی

| رویداد | زمان | کار |
|---|---|---|
| هر پست | ~۱–۲ دقیقه بعد | اجرای رویدادمحور (مسیر اصلی) |
| هر ساعت (`7 * * * *`) | ساعت‌های ۱:۰۷، ۲:۰۷ … | بررسی سلامت وب‌هوک + ترمیم + **فعال نگه‌داشتن مخزن** |

> اجرای دوره‌ای از غیرفعال‌شدن زمان‌بندی توسط گیت‌هاب (پس از ۶۰ روز بی‌کاری) جلوگیری می‌کند.

---

## ⚠ محدودیت‌ها و نکات صادقانه

| موضوع | وضعیت |
|---|---|
| مخزن باید **عمومی** باشد | ✅ توکن‌ها مخفی‌اند؛ فقط کد دیده می‌شود |
| تأخیر واکنش | ۱ تا ۲ دقیقه (نصب پکیج‌ها در هر اجرا ~۴۰–۶۰ ثانیه) |
| صف شدن اجراها | اگر چند پست همزمان بیاید، پشت سر هم اجرا می‌شوند (لغو نمی‌شوند) |
| آمار/کووتا در دیتابیس محلی | با هر اجرا ریست می‌شود (تنظیمات کانال در D1 **پایدار** است) |
| سقف اجرا | مخزن عمومی: نامحدود |
| تلگرام از داخل ایران | مسدود است — ولی Actions خارج از ایران است و مشکلی ندارد |

---

## 🩺 عیب‌یابی

| خطا | بررسی |
|---|---|
| پست‌ها نمی‌آیند | تب **Actions** مخزن → آیا اجرایی هست؟ |
| `gh_run.py` → `BOT_TOKEN تنظیم نشده` | Secret را نگذاشته‌اید یا نامش اشتباه است |
| Worker → `github 404` | `GITHUB_REPO` اشتباه است یا توکن دسترسی `repo` ندارد |
| Worker → `github 401` | `GITHUB_TOKEN` نامعتبر/منقضی است |
| `unauthorized` در وب‌هوک | `TELEGRAM_WEBHOOK_SECRET` یکسان نیست |
| ویدیو متن فارسی ندارد | فونت وزیرمتن در `assets/fonts` نیست → `python scripts/get_font.py` |
| اجرای schedule در گیت‌هاب خاکستری است | مخزن ۶۰ روز بی‌کار بوده → یک commit بزنید |
