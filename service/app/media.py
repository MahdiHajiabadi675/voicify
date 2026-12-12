"""پس‌پردازش صدا و ساخت ویدیو — همه با ffmpeg (رایگان).

خروجی نهایی:
  • Voice : ogg/opus با loudnorm (بلندی یکنواخت)  ← قالب بومی پیام صوتی تلگرام
  • Video : mp4 عمودی ۱۰۸۰×۱۹۲۰ (تصویر ثابت + صدا)
"""

from __future__ import annotations

import asyncio
import json
import random
import shutil
import subprocess
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from .config import CFG

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")

LOUD = "loudnorm=I=-16:TP=-1.5:LRA=11"


class MediaError(RuntimeError):
    pass


def ensure_ffmpeg() -> None:
    if not FFMPEG:
        raise MediaError("ffmpeg نصب نیست — apt-get install ffmpeg")


async def _run(*args: str) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    return proc.returncode or 0, out.decode("utf-8", "ignore"), err.decode("utf-8", "ignore")


async def duration(path: Path) -> float:
    if not FFPROBE:
        return 0.0
    code, out, _ = await _run(
        FFPROBE, "-v", "error", "-show_entries", "format=duration",
        "-of", "json", str(path),
    )
    if code != 0:
        return 0.0
    try:
        return float(json.loads(out)["format"]["duration"])
    except Exception:  # noqa: BLE001
        return 0.0


def pick_music() -> Path | None:
    """یک فایل موسیقی بی‌کلام تصادفی از پوشه assets/music."""
    if not CFG.music_dir.exists():
        return None
    files = [
        p
        for p in CFG.music_dir.iterdir()
        if p.suffix.lower() in {".mp3", ".ogg", ".wav", ".m4a", ".flac"}
    ]
    return random.choice(files) if files else None


async def to_voice(
    src: Path,
    dst: Path,
    *,
    music: Path | None = None,
    width: int = 48000,
) -> Path:
    """تبدیل به ogg/opus با تنظیم بلندی؛ در صورت وجود، موسیقی پس‌زمینه اضافه می‌شود.

    نکته‌ی مهم درباره‌ی موسیقی:
      • صدای موسیقی کم (volume=CFG.music_volume) نگه داشته می‌شود.
      • با `sidechaincompress` موسیقی «خودکار» زیرِ صدای گوینده پایین
        می‌آید (ducking) تا کلام کاملاً واضح بماند.
    """
    ensure_ffmpeg()
    dst.parent.mkdir(parents=True, exist_ok=True)

    if music and music.exists():
        src_dur = await duration(src)
        vol = max(0.01, min(float(CFG.music_volume), 1.0))
        filter_complex = (
            # موسیقی: کم‌صدا + فیلتر کمکی برای کنار رفتن از دامنه‌ی صدا
            f"[1:a]volume={vol},aformat=sample_fmts=fltp:channel_layouts=mono[bg];"
            # صدای گوینده دو شاخه می‌شود: یکی برای پخش، یکی برای «کنترل» کمپرسور
            "[0:a]asplit=2[voice][sc];"
            # وقتی گوینده حرف می‌زند، موسیقی کم می‌شود
            "[bg][sc]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=400[duck];"
            "[voice][duck]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[m];"
            f"[m]{LOUD}[out]"
        )
        args = [
            FFMPEG, "-y", "-i", str(src),
            "-stream_loop", "-1", "-i", str(music),
            "-filter_complex", filter_complex,
            "-map", "[out]",
            "-ar", str(width), "-ac", "1",
            "-c:a", "libopus", "-b:a", "64k",
        ]
        if src_dur:
            args += ["-t", str(src_dur + 0.5)]
        args.append(str(dst))
    else:
        args = [
            FFMPEG, "-y", "-i", str(src),
            "-vn", "-af", LOUD,
            "-ar", str(width), "-ac", "1",
            "-c:a", "libopus", "-b:a", "48k",
            str(dst),
        ]

    code, _, err = await _run(*args)
    if code != 0 or not dst.exists():
        raise MediaError(f"تبدیل صدا شکست خورد: {err[-400:]}")
    return dst


# ── تصویر پس‌زمینه ویدیو ──────────────────────────────────

def _font(size: int) -> ImageFont.ImageFont:
    """یافتن فونتی که حروف فارسی را دارد — با زنجیره پشتیبان."""
    global _FONT_SOURCE
    if size in _FONT_CACHE:
        return _FONT_CACHE[size]

    for path in _font_candidates():
        try:
            font = ImageFont.truetype(str(path), size)
        except Exception:  # noqa: BLE001
            continue
        _FONT_CACHE[size] = font
        if _FONT_SOURCE is None:
            _FONT_SOURCE = str(path)
            print(f"[media] فونت متن ویدیو: {path}")
        return font

    if _FONT_SOURCE is None:
        _FONT_SOURCE = "Pillow-default"
        print(
            "[media] ⚠ هیچ فونت فارسی پیدا نشد! متن ویدیو ناقص نمایش داده می‌شود. "
            "اجرا کنید: python scripts/get_font.py"
        )
    return ImageFont.load_default(size=size)


def _font_candidates() -> list[Path]:
    import os

    fonts_dir = Path(__file__).resolve().parents[2] / "assets" / "fonts"
    candidates: list[Path] = [
        CFG.font_path,
        fonts_dir / "Vazirmatn-Bold.ttf",
        fonts_dir / "Vazirmatn-Regular.ttf",
    ]
    # فونت‌های خود سیستم عامل (تاهوما/آریال روی ویندوز حروف عربی دارند)
    win = os.environ.get("SystemRoot", r"C:\Windows")
    candidates += [
        Path(win) / "Fonts" / "tahomabd.ttf",
        Path(win) / "Fonts" / "tahoma.ttf",
        Path(win) / "Fonts" / "arialbd.ttf",
        Path(win) / "Fonts" / "arial.ttf",
    ]
    # لینوکس/داکر
    candidates += [
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
    ]
    return candidates


_FONT_CACHE: dict[int, ImageFont.ImageFont] = {}
_FONT_SOURCE: str | None = None


def _is_rtl(text: str) -> bool:
    """آیا متن حاوی حروف راست‌به‌چپ (فارسی/عربی) است؟"""
    return any("\u0600" <= ch <= "\u06ff" or "\u0750" <= ch <= "\u077f" for ch in text)


# ⚠️ Pillow با libraqm، شکل‌دهی و جهت راست‌به‌چپ را خودش انجام می‌دهد.
# اگر همزمان arabic-reshaper + bidi هم اعمال شود، حروف دوبار پردازش می‌شوند
# و نتیجه «کلمه‌کلمه، پراکنده و برعکس» می‌شود (همان باگ گزارش‌شده).
# پس: با raqm → خود Pillow؛ بدون raqm (لایوت BASIC) → arabic-reshaper + bidi.
_HAS_RAQM = bool(features.check("raqm"))
_SHAPE_STATE: dict[str, object] = {"reported": False}
_VIDEO_LOGGED: dict[str, object] = {"done": False}


@lru_cache(maxsize=4096)
def _shape(text: str, lang: str = "fa") -> str:
    """شکل‌دهی متن فارسی/عربی برای رندر درست روی تصویر (کش‌شده برای سرعت فریم‌ها).

    ⚠️ تشخیص از روی «خودِ متن» انجام می‌شود، نه برچسب `lang`.
    قبلاً `lang != "fa"` یعنی «شکل‌دهی نکن»؛ اگر زبانِ پست اشتباه
    تشخیص داده می‌شد (مثلاً پست فارسی با چند کلمه لاتین)، حروف فارسی
    «پراکنده و نچسبیده» رندر می‌شدند. حالا هر خطی که حرف راست‌به‌چپ
    داشته باشد شکل‌دهی می‌شود، هر `lang`‌ای که باشد.
    """
    if not _is_rtl(text) or _HAS_RAQM:
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        out = get_display(arabic_reshaper.reshape(text))
        if not _SHAPE_STATE["reported"]:
            _SHAPE_STATE["reported"] = True
            print("[media] شکل‌دهی حروف فارسی: ✅ فعال (arabic-reshaper + bidi)")
        return out
    except Exception as exc:  # noqa: BLE001
        if not _SHAPE_STATE["reported"]:
            _SHAPE_STATE["reported"] = True
            print(
                f"[media] ⚠ شکل‌دهی حروف فارسی در دسترس نیست ({exc}) — "
                "متن ویدیو پراکنده دیده می‌شود. رشتهٔ نصب: "
                "pip install -r service/requirements.txt"
            )
        return text


def _opts(text: str) -> dict[str, str]:
    """آرگومان‌های جهت‌دهی Pillow؛ فقط وقتی raqm فعال است معتبرند."""
    if _HAS_RAQM and _is_rtl(text):
        return {"direction": "rtl", "language": "fa"}
    return {}


def _tl(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    return draw.textlength(text, font=font, **_opts(text))


def _dt(draw: ImageDraw.ImageDraw, xy, text: str, font, fill) -> None:
    draw.text(xy, text, font=font, fill=fill, **_opts(text))


def _wrap_raw(
    draw: ImageDraw.ImageDraw, text: str, font, max_width: int, lang: str = "fa"
) -> list[str]:
    """
    شکستن خطوط (برگشتی: خطوط خام، بدون شکل‌دهی).

    اندازه‌گیری با متنِ شکل‌دهی‌شده انجام می‌شود تا عرض واقعی خط درست باشد،
    ولی خودِ خط خام برمی‌گردد تا شکل‌دهی هر خط «بعداً و جداگانه» انجام شود
    (وگرنه ترتیب خطوط برمی‌گردد).
    """

    def _width(s: str) -> float:
        return _tl(draw, _shape(s, lang), font)

    lines: list[str] = []
    for raw_line in text.split("\n"):
        words = raw_line.split(" ")
        line = ""
        for word in words:
            if not line:
                line = word
                continue
            candidate = f"{line} {word}"
            if _width(candidate) <= max_width:
                line = candidate
            else:
                lines.append(line)
                line = word
        if line:
            lines.append(line)
    return lines


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, lang: str = "fa") -> list[str]:
    """شکستن خطوط + شکل‌دهی حروف — خطوط آماده‌ی رندر (راست‌به‌چپ)."""
    return [_shape(line, lang) for line in _wrap_raw(draw, text, font, max_width, lang)]


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    lang: str,
    max_width: int,
    max_height: int,
    start: int = 112,
    minimum: int = 30,
) -> tuple[Any, list[str], int]:
    """اندازه فونت را طوری انتخاب می‌کند که کل متن از بالا تا پایینِ فضا جا شود.

    برگشتی: (فونت، خطوط خام، ارتفاع خط)"""
    for size in range(start, minimum - 1, -3):
        font = _font(size)
        lines = _wrap_raw(draw, text, font, max_width, lang)
        line_h = int(size * 1.55)
        if len(lines) * line_h <= max_height:
            return font, lines, line_h
    font = _font(minimum)
    lines = _wrap_raw(draw, text, font, max_width, lang)
    return font, lines, int(minimum * 1.55)


@dataclass
class Layout:
    """چیدمان یک قاب ویدیو — برای نسخه ثابت و متحرک مشترک است."""

    w: int
    h: int
    margin: int
    y_start: int      # شروع اولین خط متن (بالای قاب)
    brand_y: int      # ناحیه برند پایین
    lang: str
    title: str | None
    font: Any
    raw_lines: list[str]     # خطوط خام (برای زمان‌بندی متحرک)
    lines: list[str]         # شکل‌دهی‌شده (برای رندر)
    line_h: int
    rtl: bool = True         # چیدمان راست‌به‌چپ؟ (از روی خودِ متن، نه برچسب زبان)


def prepare_layout(text: str, lang: str = "fa", title: str | None = None) -> Layout:
    w, h = CFG.video_width, CFG.video_height
    margin_x = 70
    brand_zone = h - 190
    max_width = w - 2 * margin_x

    probe = ImageDraw.Draw(Image.new("RGB", (4, 4)))

    y = 90  # متن از همین بالای قاب شروع می‌شود
    if title:
        title_lines = _wrap(probe, title, _font(52), max_width, lang)[:2]
        y += 74 * len(title_lines) + 6 + 26

    available = brand_zone - y - 40
    font, raw_lines, line_h = _fit_font(probe, text, lang, max_width, available)

    truncated = False
    while len(raw_lines) * line_h > available and raw_lines:
        truncated = True
        raw_lines = raw_lines[:-1]
    if truncated and raw_lines:
        raw_lines[-1] = raw_lines[-1].rstrip(" ،؛") + " …"

    # چیدمان از روی خودِ متن: پست فارسیِ تشخیص‌خطا رفته باید هم راست‌به‌چپ
    # چیده شود و هم حروف‌هایش بچسبد.
    rtl = bool(lang == "fa" or _is_rtl(text) or _is_rtl(title or ""))
    if not _VIDEO_LOGGED["done"]:
        _VIDEO_LOGGED["done"] = True
        print(
            f"[video] lang={lang} rtl={rtl} خطوط={len(raw_lines)} "
            f"فونت={_FONT_SOURCE or '—'}"
        )

    return Layout(
        w=w,
        h=h,
        margin=margin_x,
        y_start=y,
        brand_y=brand_zone,
        lang=lang,
        title=title,
        font=font,
        raw_lines=raw_lines,
        lines=[_shape(ln, lang) for ln in raw_lines],
        line_h=line_h,
        rtl=rtl,
    )


@lru_cache(maxsize=4)
def _background(w: int, h: int) -> Image.Image:
    """پس‌زمینه گرادیان عمودی — یک‌بار ساخته و کش می‌شود (برای رندر فریم‌ها)."""
    top, bottom = (16, 20, 44), (74, 44, 148)
    img = Image.new("RGB", (w, h))
    for y in range(h):
        t = y / max(h - 1, 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        img.paste(Image.new("RGB", (w, 1), color), (0, y))
    return img


# آواتار کانال برای برندسازی ویدیو (کش‌شده برای همه‌ی فریم‌ها)
_BRAND: dict[str, Any] = {"avatar": None}


def set_brand_avatar(data: bytes | None) -> None:
    """آواتار گرد کانال را برای ویدیوهای بعدی ثبت می‌کند (None = بدون آواتار)."""
    import io

    if not data:
        _BRAND["avatar"] = None
        return
    try:
        src = Image.open(io.BytesIO(data)).convert("RGBA").resize((120, 120))
    except Exception as exc:  # noqa: BLE001 — آواتار خراب نباید ویدیو را بشکند
        print(f"[media] آواتار خوانده نشد: {exc}")
        _BRAND["avatar"] = None
        return
    mask = Image.new("L", (120, 120), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 119, 119), fill=255)
    src.putalpha(mask)
    _BRAND["avatar"] = src


def _draw_content(img: Image.Image, layout: Layout, active: int | None = None) -> Image.Image:
    """محتوای یک قاب را روی تصویر پس‌زمینه می‌کشد.

    active = None → همه‌ی خطوط با رنگ عادی (نسخه ثابت)
    active = k    → خطوط ۰..k نمایش داده می‌شوند و خط k برجسته (کاراوکه)
    """
    w, h = layout.w, layout.h
    draw = ImageDraw.Draw(img)

    y = layout.y_start
    if layout.title:
        title_font = _font(52)
        # عنوان لاتین وسط‌چین، عنوان فارسی راست‌چین
        center_title = not _is_rtl(layout.title)
        for line in _wrap(draw, layout.title, title_font, w - 2 * layout.margin, layout.lang)[:2]:
            tw = _tl(draw, line, title_font)
            x = (w - tw) / 2 if center_title else w - layout.margin - tw
            _dt(draw, (x, y), line, title_font, (255, 214, 140))
            y += 74
        y += 6
        draw.line((layout.margin, y, w - layout.margin, y), fill=(120, 100, 70), width=2)

    for i, line in enumerate(layout.lines):
        if active is not None and i > active:
            break  # خط بعدی هنوز خوانده نشده → ظهور تدریجی
        lw = _tl(draw, line, layout.font)
        x = w - layout.margin - lw if layout.rtl else layout.margin
        if active is not None and i == active:
            fill = (255, 214, 120)      # خط در حال خواندن
            pad = 14
            draw.rounded_rectangle(
                (x - pad, y + 6, x + lw + pad, y + layout.line_h - 12),
                radius=18,
                fill=(38, 32, 74),
            )
        else:
            fill = (226, 226, 236)      # خطوط خوانده‌شده
        _dt(draw, (x, y), line, layout.font, fill)
        y += layout.line_h

    # برند پایین
    brand = "🎙️ Voicify"
    brand_font = _font(46)
    bw = _tl(draw, brand, brand_font)
    _dt(draw, ((w - bw) / 2, layout.brand_y + 60), brand, brand_font, (255, 255, 255))
    avatar = _BRAND.get("avatar")
    if avatar is not None:
        # آواتار کانال کنار نام برند، در پایین قاب
        img.paste(avatar, (int((w - bw) / 2 - 150), layout.brand_y + 40), avatar)
    return img


def render_frame(layout: Layout, out: Path, active: int | None = None) -> Path:
    """رندر یک قاب PNG (کامل، یا با ظهور تدریجی خطوط)."""
    out = Path(out)
    img = _draw_content(_background(layout.w, layout.h).copy(), layout, active)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "PNG")
    return out


def render_poster(text: str, out: Path, lang: str = "fa", title: str | None = None) -> Path:
    """تصویر عمودی با متن کامل — از بالای قاب شروع و تا پایین ادامه می‌یابد."""
    return render_frame(prepare_layout(text, lang, title), Path(out), active=None)


async def make_video(poster: Path, audio: Path, out: Path) -> Path:
    """ترکیب تصویر ثابت + صدا به ویدیوی mp4 عمودی."""
    ensure_ffmpeg()
    out.parent.mkdir(parents=True, exist_ok=True)
    code, _, err = await _run(
        FFMPEG, "-y",
        "-loop", "1", "-i", str(poster),
        "-i", str(audio),
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-movflags", "+faststart",
        str(out),
    )
    if code != 0 or not out.exists():
        raise MediaError(f"ساخت ویدیو شکست خورد: {err[-400:]}")
    return out


# ── ویدیوی متحرک (کاراوکه) ──────────────────────────────────

def _line_timings(text: str, raw_lines: list[str], words: list[dict]) -> list[tuple[float, float]]:
    """
    زمان شروع/پایان هر خط را از مرزهای کلمه‌ای edge-tts حساب می‌کند.

    edge-tts به‌ازای هر کلمه یک رویداد با زمان (ثانیه) می‌دهد.
    موقعیت کاراکتری هر کلمه در متن کامل پیدا و با درون‌یابی، بازه‌ی
    زمانی هر «خط» به‌دست می‌آید.
    """
    if not words or not raw_lines:
        return []

    marks: list[tuple[float, float]] = []   # (موقعیت کاراکتر، زمان شروع)
    cursor = 0
    for w in words:
        token = str(w.get("text", ""))
        if not token:
            continue
        idx = text.find(token, cursor)
        if idx < 0:
            idx = cursor          # ناهماهنگی احتمالی → ادامه بده
        marks.append((float(idx), float(w.get("start", 0.0))))
        cursor = idx + len(token)
    if not marks:
        return []
    marks.sort(key=lambda m: m[0])
    marks.append((float(len(text)), max(float(w.get("end", 0.0)) for w in words)))

    def time_at(pos: float) -> float:
        if pos <= marks[0][0]:
            return marks[0][1]
        for (p0, t0), (p1, t1) in zip(marks, marks[1:]):
            if p0 <= pos <= p1:
                if p1 <= p0:
                    return t1
                return t0 + (t1 - t0) * ((pos - p0) / (p1 - p0))
        return marks[-1][1]

    out: list[tuple[float, float]] = []
    pos = 0
    for line in raw_lines:
        # خط کوتاه‌شده (با «…» آخر) در متن اصلی نیست → بدون نشانه‌ی «…» جست‌وجو می‌شود
        needle = line[:-1].rstrip() if line.endswith(" …") else line
        start = text.find(needle, pos)
        if start < 0:
            start = pos
        end = start + len(needle)
        out.append((time_at(start), time_at(end)))
        pos = end

    # شکاف/همپوشانی بین خطوط را صاف کن
    for i in range(len(out) - 1):
        if out[i][1] > out[i + 1][0]:
            mid = (out[i][1] + out[i + 1][0]) / 2
            out[i] = (out[i][0], mid)
            out[i + 1] = (mid, out[i + 1][1])
    if out and out[0][0] > 0:
        out[0] = (0.0, out[0][1])
    return out


async def make_karaoke_video(
    text: str,
    audio: Path,
    out: Path,
    lang: str = "fa",
    title: str | None = None,
    words: list[dict] | None = None,
) -> Path:
    """
    ویدیوی متحرک: خطوط همزمان با خوانده‌شدن ظاهر می‌شوند و خطِ در حال
    خواندن برجسته است. اگر زمان‌بندی کلمه‌ای در دسترس نباشد، همان
    ویدیوی ثابت ساخته می‌شود.
    """
    ensure_ffmpeg()
    t0 = time.time()
    layout = prepare_layout(text, lang, title)
    total = await duration(audio)
    timings = _line_timings(text, layout.raw_lines, words or [])

    if not timings:
        poster = render_frame(layout, out.with_suffix(".poster.png"), active=None)
        return await make_video(poster, audio, out)

    fps = CFG.video_fps
    n_frames = max(int(round(total * fps)), 1)
    print(f"[video] {n_frames} فریم برای {total:.1f}s صدا ({len(timings)} خط)")

    # پیش‌محاسبه: هر فریم کدام خط فعال است
    active_of = [0] * n_frames
    li = 0
    for f in range(n_frames):
        t = f / fps
        while li + 1 < len(timings) and t >= timings[li + 1][0]:
            li += 1
        active_of[f] = li

    out.parent.mkdir(parents=True, exist_ok=True)
    w, h = layout.w, layout.h
    n_bytes = w * h * 3
    cmd = [
        FFMPEG, "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
        "-i", "-", "-i", str(audio),
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-preset", CFG.video_preset, "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-movflags", "+faststart",
        str(out),
    ]
    # ویندوز به نوشتنِ یک‌جایِ خیلی بزرگ در لوله اعتراض می‌کند → تکه‌تکه
    CHUNK = 1024 * 1024

    base = _background(w, h)

    # هر حالت خط فقط یک‌بار رندر می‌شود و همان بایت‌ها برای همه‌ی فریم‌هایش تکرار می‌شود
    rendered: dict[int, bytes] = {}

    def frame_bytes(active: int) -> bytes:
        if active not in rendered:
            rendered[active] = _draw_content(base.copy(), layout, active).tobytes()
        return rendered[active]

    def _feed() -> tuple[int, str]:
        """تغذیه‌ی ffmpeg در یک thread جدا — بدون هزینه‌ی لوله‌ی asyncio.

        ⚠️ ریشه‌ی خطای «flush of closed file» (فقط روی GitHub Actions):
        این تابع قبلاً بعد از بستنِ stdin، متد ``communicate()`` را صدا
        می‌زد. در Python ≤ 3.12 متد ``communicate()`` اول روی stdin فراخوانی
        ``flush()`` می‌کند و فقط ``BrokenPipeError`` را می‌گیرد → روی لوله‌ی
        بسته، ``ValueError: flush of closed file`` می‌پرد و کل تبدیل ویدیو
        می‌شکست. (گاردِ ValueError تازه در 3.13+ اضافه شده؛ اکشن‌ها 3.12 هستند.)

        ✅ راه‌حل: اینجا اصلاً از communicate() استفاده نمی‌کنیم؛ stdin را
        می‌بندیم، مستقیم stderr را می‌خوانیم و بعد wait() می‌کنیم.
        """
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
        )
        write_error: BaseException | None = None
        try:
            for f in range(n_frames):
                data = frame_bytes(active_of[f])
                for off in range(0, len(data), CHUNK):
                    proc.stdin.write(data[off:off + CHUNK])  # type: ignore[union-attr]
        except (BrokenPipeError, OSError) as exc:
            # ffmpeg زودتر از ما مرد (مثلاً کدکی در دسترس نیست) → علت را
            # از stderr می‌گیریم تا پیام خطای واقعی به کاربر برسد.
            write_error = exc
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        finally:
            try:
                proc.stdin.close()  # type: ignore[union-attr]
            except (BrokenPipeError, OSError):
                pass  # لوله قبلاً بسته شده — مهم نیست

        try:
            err_bytes = proc.stderr.read() if proc.stderr is not None else b""
        except Exception:  # noqa: BLE001
            err_bytes = b""
        code = proc.wait()
        err = (err_bytes or b"").decode(errors="ignore").strip()
        if write_error is not None:
            err = f"{err}\n[stdin] {write_error}".strip()
        return code, err

    code, err = await asyncio.to_thread(_feed)
    if code != 0 or not out.exists():
        raise MediaError(f"ساخت ویدیوی متحرک شکست خورد: {err[-400:]}")
    print(f"[video] ویدیوی متحرک در {time.time() - t0:.1f}s ساخته شد ({len(rendered)} قاب رندرشده)")
    return out


async def concat_audio(paths: list[Path], out: Path) -> Path:
    """چند فایل صوتی را پشت‌سرهم به یک mp3 تبدیل می‌کند (ffmpeg، رایگان)."""
    ensure_ffmpeg()
    if not paths:
        raise MediaError("فایل صوتی برای ترکیب وجود ندارد")
    args = [FFMPEG, "-y"]
    for p in paths:
        args += ["-i", str(p)]
    flt = "".join(f"[{i}:a]" for i in range(len(paths)))
    args += ["-filter_complex", f"{flt}concat=n={len(paths)}:v=0:a=1[a]",
             "-map", "[a]", "-c:a", "libmp3lame", "-b:a", "96k", str(out)]
    code, _, err = await _run(*args)
    if code != 0 or not out.exists():
        raise MediaError(f"ترکیب صداها شکست خورد: {err[-300:]}")
    return out
