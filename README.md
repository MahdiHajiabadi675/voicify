# 🎙️ Voicify — تبدیل خودکار پست‌های کانال تلگرام به صدا

> ادمین ربات را به کانال اضافه می‌کند؛ از آن پس **هر پستی** که بگذارد،
> بلافاصله و **بدون هیچ دستوری** به‌صورت خودکار به صوت (و اختیاریاً ویدیو) تبدیل می‌شود.
> **۱۰۰٪ رایگان** — بدون حتی یک ریال هزینه.

---

## ✨ قابلیت‌ها

| قابلیت | وضعیت |
|---|---|
| تبدیل خودکار هر پست (متن/کپشن) به پیام صوتی | ✅ MVP |
| پنل تنظیمات با دکمه‌های شیشه‌ای (`/settings`) | ✅ |
| انتخاب نوع خروجی توسط هر ادمین: `🔊 صوت` / `🎬 ویدیو` / `هر دو` | ✅ |
| دو زبان: **فارسی** (صدای دیلرا/فرید) و **انگلیسی** (Aria/Guy) | ✅ |
| تشخیص خودکار زبان پست | ✅ |
| خلاصه‌سازی متن‌های بلند با Gemini (رایگان) | ✅ |
| موسیقی پس‌زمینه با ffmpeg | ✅ |
| تقسیم پست‌های خیلی بلند به چند ویس | ✅ |
| همگام‌سازی با ادیت پست (ویس قبلی حذف و بازسازی می‌شود) | ✅ |
| سقف روزانه هر کانال + آمار | ✅ |
| سه‌لایه موتور پشتیبان: `edge-tts → gTTS → Piper` | ✅ |
| ساخت ویدیوی عمودی ۱۰۸۰×۱۹۲۰ (ریلز/شورتز) | ✅ |
| لایه Cloudflare Worker (وب‌هوک + صف + D1) | ✅ |

---

## 🏗️ معماری

```
تلگرام ──webhook──► Cloudflare Worker (رایگان)
                       │  • اعتبارسنجی secret
                       │  • خواندن تنظیمات کانال از D1
                       │  • صف (Queue) با retry
                       ▼
                 سرویس پایتون (FastAPI)
                       │  1) پاک‌سازی و تشخیص زبان متن
                       │  2) خلاصه‌سازی اختیاری (Gemini رایگان)
                       │  3) TTS: edge-tts ← gTTS ← Piper
                       │  4) ffmpeg: loudnorm / موزیقی / ویدیو
                       ▼
                 ارسال خودکار به کانال (sendVoice / sendVideo)
```

جزئیات کامل: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

---

## 🚀 راه‌اندازی سریع (۵ دقیقه — حالت محلی، بدون Worker)

### ۱) پیش‌نیازها
- Python 3.11+
- ffmpeg (`winget install ffmpeg` در ویندوز / `apt install ffmpeg` در لینوکس)
- یک توکن ربات از [@BotFather](https://t.me/BotFather) → دستور `/newbot`

### ۲) نصب
```bash
cd voicify
python -m venv .venv
.venv\Scripts\activate          # ویندوز
# source .venv/bin/activate     # لینوکس/macOS

cd service
pip install -r requirements.txt
copy .env.example .env          # سپس BOT_TOKEN را پر کنید
```

### ۳) تست کیفیت صدا (بدون ربات!)
```bash
# دانلود خودکار فونت فارسی برای ویدیو
python scripts/get_font.py

# نمونه صدا + ویدیو
python scripts/tts_demo.py --text "سلام! این یک نمونه صدا برای کانال شماست." --both

# مقایسه لحن چند صدا/سرعت (فرید -6% پیش‌فرض انتخابی است)
python scripts/voice_compare.py
```
فایل‌های `demo_fa.ogg` و `demo_fa.mp4` ساخته می‌شوند. 👈 **اول این را امتحان کن.**

### ۴) اجرای سرویس
```bash
cd service
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### ۵) وب‌هوک را ثبت کنید
آدرس سرویس باید از اینترنت در دسترس باشد (مثلاً با `cloudflared tunnel` یا `ngrok` — هر دو رایگان):

```bash
cloudflared tunnel --url http://localhost:8000
python scripts/set_webhook.py --url https://xxxx.trycloudflare.com/telegram/webhook
```

### ۶) ربات را به کانال اضافه کنید
- ربات را **Admin** کانال کنید (اختیارهای `Post Messages` و `Delete Messages` لازم است)
- در کانال بنویسید: `/settings`
- یک پست بگذارید → چند ثانیه بعد ویس آن زیر پست می‌آید 🎉

---

## ☁️ استقرار نهایی (رایگان، بدون کارت بانکی، بدون سرور شخصی)

| لایه | سرویس رایگان | راهنما |
|---|---|---|
| Worker (وب‌هوک + صف + D1) | Cloudflare — پلن Free | [`docs/WORKER_DASHBOARD_FA.md`](docs/WORKER_DASHBOARD_FA.md) ← **نسخه تک‌فایل، بدون npm** |
| اجرای منطق (TTS/ویدیو/ارسال) | **GitHub Actions** — مخزن عمومی | [`docs/DEPLOY_FA.md`](docs/DEPLOY_FA.md) |
| زمان‌بندی پشتیبان (ساعتی) | GitHub `schedule` | |
| TTS | edge-tts / gTTS / Piper — بدون هزینه | |
| خلاصه‌سازی | Google Gemini — تیر رایگان | |

راهنمای کامل و قدم‌به‌قدم: [`docs/DEPLOY_FA.md`](docs/DEPLOY_FA.md) — معماری: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

```
تلگرام ──webhook──► Cloudflare Worker ──repository_dispatch──► GitHub Actions
                        │ D1: تنظیمات                          └─ صدا + ویدیو → کانال
```

> ⚙️ صدای فارسی فقط با **edge-tts** ممکن است (gTTS فارسی ندارد)؛ سه حالت دیلرا
> **عادی / شمرده / صمیمی** با `/voice` عوض کنید. سرعت و زیرِ بمیِ سراسری با
> متغیرهای `EDGE_RATE` و `EDGE_PITCH` قابل تغییر است.

---

## 📁 ساختار پروژه

```
voicify/
├── worker/                 ← لایه Cloudflare (TypeScript)
│   ├── standalone/index.js ← 📋 نسخه تک‌فایل برای paste در داشبورد
│   ├── src/index.ts        ← وب‌هوک + API داخلی
│   ├── src/settings.ts     ← تنظیمات کانال در D1
│   ├── src/queue.ts        ← مصرف‌کننده صف → GitHub Actions
│   ├── schema.sql
│   └── wrangler.toml
├── service/                ← سرویس پایتون (FastAPI)
│   ├── app/main.py         ← endpoint ها + صف داخلی
│   ├── app/handlers.py     ← پست → صدا/ویدیو، دستورات، دکمه‌ها
│   ├── app/engines/        ← edge-tts / gTTS / Piper
│   ├── app/speak.py        ← ⭐ نرمال‌سازی متن برای گفتار روان
│   ├── app/media.py        ← ffmpeg + Pillow (ویدیو)
│   ├── app/textprep.py     ← پاک‌سازی و تشخیص زبان
│   ├── app/llm.py          ← خلاصه‌سازی Gemini (اختیاری)
│   ├── app/settings_ui.py  ← پنل دکمه‌های شیشه‌ای
│   └── app/store.py        ← D1 یا SQLite
├── assets/                 ← فونت وزیرمتن (دانلود خودکار) + موزیک بی‌کلام
├── scripts/                ← tts_demo / voice_compare / gh_run / get_font / set_webhook
├── .github/workflows/bot.yml ← 🐙 اجرای رایگان روی GitHub Actions
└── docs/                   ← راهنماهای فارسی
```

---

## ⚙️ دستورات ربات (داخل کانال)

| دستور | کار |
|---|---|
| `/settings` | پنل تنظیمات با دکمه‌های شیشه‌ای |
| `/mode voice` \| `video` \| `both` | نوع خروجی |
| `/voice fa-dilara` \| `fa-dilara-slow` \| `fa-dilara-deep` \| `fa-dilara-bright` \| `fa-farid` \| `fa-farid-slow` \| `fa-farid-deep` \| `auto` | انتخاب صدا |
| `/summarize on` | خلاصه‌سازی متن‌های بلند |
| `/music on` | موسیقی پس‌زمینه |
| `/limit 30` | سقف روزانه تبدیل (۰ = نامحدود) |
| `/on` ، `/off` | فعال/غیرفعال |
| `/status` | آمار کانال |

---

## 🗺️ نقشه راه

- [ ] فاز ۴: ترجمه خودکار پست فارسی به ورژن صوتی انگلیسی
- [ ] فاز ۵: سریال‌سازی پست‌های بلند به «اپیزود» صوتی
- [ ] فاز ۶: دعوت از کانال‌دارها + لینک معرفی اشتراکی
- [ ] فاز ۷: صدای سفارشی (شبیه‌سازی صدای خود ادمین با RVC — رایگان)

## 📄 لایسنس

MIT — برای استفاده تجاری آزاد است.

## هشتگ‌های کنترلی هر پست

| هشتگ | اثر |
|---|---|
| `#بی‌صدا` | این پست تبدیل نمی‌شود |
| `#ویدیو` · `#صدا` · `#هردو` | خروجی همین پست |
| `#فرید` `#فریدشمرده` `#فریدبم` `#دیلرا` `#دیلراشمرده` `#دیلرابم` `#دیلراپرانرژی` | صدای همین پست |
| `#متن` | فایل متن و زیرنویس SRT هم فرستاده شود |
| `#بشنو` | متن با دکمه‌ی «🔊 بشنو» فرستاده می‌شود؛ صدا فقط با کلیک ساخته می‌شود |
| `#انگلیسی` | ترجمه‌ی انگلیسی با Gemini (رایگان) و صدای انگلیسی |
| `#گفتگو` | خطوط «نام: متن» هر کدام صدای جدا می‌گیرند |

هشتگ‌ها قبل از خواندن از متن حذف می‌شوند و فقط روی همان پست اعمال می‌شوند.
