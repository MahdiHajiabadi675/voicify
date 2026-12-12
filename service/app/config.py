"""پیکربندی سرویس — همه‌ی مقادیر از متغیرهای محیطی (.env) خوانده می‌شوند."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# کنسول ویندوز اغلب cp1252 است؛ لاگ‌های فارسی باید UTF-8 باشند
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

load_dotenv()


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Config:
    # ── تلگرام ──
    bot_token: str = ""
    # حالت تولید: Worker جلوی سرویس است و تنظیمات در D1 است
    worker_api_url: str = ""
    worker_internal_token: str = ""
    # محافظت از endpoint داخلی /internal/job
    internal_token: str = ""
    webhook_secret: str = ""

    # ── مسیرها ──
    data_dir: Path = Path("./data")
    font_path: Path = Path("./assets/fonts/Vazirmatn-Bold.ttf")
    music_dir: Path = Path("./assets/music")

    # ── رفتار ──
    # سقف طول هر قطعه/ویدیو (رند سنگین است → کوتاه نگه داشته می‌شود)
    max_chars: int = 1400
    # سقف طولِ هر قطعه در حالت «صدا»: یک ویس می‌تواند بلند باشد
    # (پیش‌فرض ۴۰۰۰ یعنی پست ۸۰۰۰ نویسه‌ای به‌جای ۶ ویس، ۲ ویس می‌شود)
    voice_max_chars: int = 4000
    # بلندی موسیقی پس‌زمینه (کم نگه داشته می‌شود تا کلام واضح بماند)
    music_volume: float = 0.14
    gemini_api_key: str = ""
    gtts_enabled: bool = True
    piper_bin: str = ""
    piper_voice: str = ""
    # پوشه‌ی مدل‌های Piper؛ هر صدا فایل «<نام>.onnx» را از اینجا می‌خواند
    piper_model_dir: str = ""

    # ── لحن گفتار edge-tts ──
    # EDGE_RATE: مثل "-6%"  (خالی = تنظیم پیش‌فرض هر صدا)
    # EDGE_PITCH: مثل "+0Hz" یا "-2Hz"
    edge_rate: str = ""
    edge_pitch: str = "+0Hz"

    # ── ابعاد ویدیوی عمودی ──
    video_width: int = 1080
    video_height: int = 1920
    video_fps: int = 30
    # کیفیت/سرعت کدگذاری x264: ultrafast (سریع) … veryfast (متعادل) … medium
    video_preset: str = "veryfast"
    # سبک ویدیو: "karaoke" (متحرک، خط همزمان با خواندن) یا "static" (تصویر ثابت)
    video_style: str = "karaoke"

    # ── کنترل دسترسی ──
    # آیدی تلگرام مدیر اصلی (مالک ربات) — با کاما جدا شود: "123456789,987654321"
    # فقط او در پیام خصوصی به پنل /settings دسترسی دارد.
    admin_ids: set[int] = field(default_factory=set)
    # آیا کاربران عادی هم بتوانند در پیام خصوصی متن بفرستند و صدا بگیرند؟
    # 0 = خیر (فقط مالک) — جلوگیری از مصرف بی‌جهت Actions
    guest_tts: bool = True
    # سقف روزانهٔ هر کاربر در پیام خصوصی (۰ = نامحدود)
    user_daily_limit: int = 0
    # سقف روزانهٔ کل سرویس روی همه‌ی کاربران/کانال‌ها (۰ = نامحدود)
    global_daily_cap: int = 0

    # صف داخلی سرویس
    queue_size: int = 200


def _path(value: str | None, default: str) -> Path:
    if value and value.strip():
        return Path(value).expanduser()
    p = Path(default)
    # پیش‌فرض‌ها نسبی‌اند (مثلاً ./assets/music) و به CWD بستگی دارند؛
    # اگر از پوشه‌ی کاری پیدا نشدند، نسبت به ریشه‌ی مخزن ساخته می‌شوند
    # تا موسیقی/فونت از هر مسیری (تست محلی، Actions) در دسترس باشند.
    root = Path(__file__).resolve().parents[2]
    if not p.is_absolute() and not p.exists() and (root / p).exists():
        return root / p
    return p


def _ids(value: str | None) -> set[int]:
    """«123, 456» یا «123 456» → {123, 456} — موارد نامعتبر نادیده گرفته می‌شوند."""
    out: set[int] = set()
    for part in (value or "").replace(";", ",").replace(" ", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit() and part not in {"-", ""}:
            out.add(int(part))
    return out


_config = Config(
    bot_token=os.getenv("BOT_TOKEN", "").strip(),
    worker_api_url=os.getenv("WORKER_API_URL", "").strip().rstrip("/"),
    worker_internal_token=os.getenv("WORKER_INTERNAL_TOKEN", "").strip(),
    internal_token=os.getenv("INTERNAL_TOKEN", "").strip(),
    webhook_secret=os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip(),
    data_dir=_path(os.getenv("DATA_DIR"), "./data"),
    font_path=_path(os.getenv("FONT_PATH"), "./assets/fonts/Vazirmatn-Bold.ttf"),
    music_dir=_path(os.getenv("MUSIC_DIR"), "./assets/music"),
    max_chars=int(os.getenv("MAX_CHARS", "1400")),
    voice_max_chars=int(os.getenv("VOICE_MAX_CHARS", "4000")),
    music_volume=float(os.getenv("MUSIC_VOLUME", "0.14")),
    gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
    gtts_enabled=_bool(os.getenv("GTTS_ENABLED"), True),
    piper_bin=os.getenv("PIPER_BIN", "").strip(),
    piper_voice=os.getenv("PIPER_VOICE", "").strip(),
    piper_model_dir=os.getenv("PIPER_MODEL_DIR", "").strip(),
    edge_rate=os.getenv("EDGE_RATE", "").strip(),
    edge_pitch=os.getenv("EDGE_PITCH", "+0Hz").strip() or "+0Hz",
    video_fps=int(os.getenv("VIDEO_FPS", "30")),
    video_preset=(os.getenv("VIDEO_PRESET", "veryfast").strip() or "veryfast"),
    video_style=(os.getenv("VIDEO_STYLE", "karaoke").strip().lower() or "karaoke"),
    admin_ids=_ids(os.getenv("ADMIN_IDS", "")),
    guest_tts=_bool(os.getenv("GUEST_TTS"), True),
    user_daily_limit=int(os.getenv("USER_DAILY_LIMIT", "0") or 0),
    global_daily_cap=int(os.getenv("GLOBAL_DAILY_CAP", "0") or 0),
    queue_size=int(os.getenv("QUEUE_SIZE", "200")),
)

CFG: Config = _config

# حالت تولید؟ یعنی Worker جلوی ماست و تنظیمات از D1 می‌آید
PRODUCTION_MODE = bool(CFG.worker_api_url)


def ensure_dirs() -> None:
    CFG.data_dir.mkdir(parents=True, exist_ok=True)
    (CFG.data_dir / "work").mkdir(parents=True, exist_ok=True)
