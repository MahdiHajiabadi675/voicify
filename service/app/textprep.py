"""پاک‌سازی متن پست و آماده‌سازی برای تبدیل به گفتار."""

from __future__ import annotations

import re
from .speak import to_speech
from dataclasses import dataclass

# ── الگوها ──────────────────────────────────────────────────
URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
TG_URL_RE = re.compile(r"(?:https?://)?(?:t\.me|telegram\.me)/\S+", re.IGNORECASE)
MENTION_RE = re.compile(r"@[\w\d_]{4,}")
HASHTAG_RE = re.compile(r"#([^\s#]+)")
MD_DECOR_RE = re.compile(r"[*_`~]{1,3}")
MULTI_SPACE_RE = re.compile(r"[ \t\u00a0]+")
MULTI_NL_RE = re.compile(r"\n{3,}")

# نکته: \u200c (فاصلهٔ نیم‌فاصله) در فارسی حیاتی است و نباید حذف شود.
ZERO_WIDTH_RE = re.compile(r"[\u200b\u200d\u2066\u2067\u2068\u2069\ufeff]")

# نسخه‌های عربی حروف که باید به معادل فارسی تبدیل شوند تا تلفظ درست شود
ARABIC_TO_PERSIAN = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "إ": "ا", "أ": "ا", "ؤ": "و"})

FA_CHARS_RE = re.compile(r"[\u0600-\u06FF]")
EN_CHARS_RE = re.compile(r"[A-Za-z]")
# حروفی که فقط در فارسی به‌کار می‌روند (در عربی استاندارد نیستند):
# پ چ ژ گ ی ک  +  ارقام فارسی ۰-۹
FA_ONLY_RE = re.compile(r"[\u067E\u0686\u0698\u06AF\u06CC\u06A9\u06F0-\u06F9]")


@dataclass
class Prepared:
    text: str
    lang: str  # "fa" | "en"


def extract(update_body: dict) -> str:
    """متن یا کپشن یک آپدیت را برمی‌گرداند."""
    return update_body.get("text") or update_body.get("caption") or ""


def looks_like_command(text: str) -> bool:
    return text.lstrip().startswith("/")


def detect_lang(text: str, default: str = "fa") -> str:
    """تشخیص زبان با نسبت کاراکترهای عربی/لاتین.

    قاعدهٔ تصمیم:
      • هیچ حرفی از هیچ دسته نیست → پیش‌فرض
      • فقط یکی از دو دسته هست → همان
      • حروف اختصاصی فارسی (پ/چ/ژ/گ/ی/ک یا ارقام ۰۹) با تعداد منطقی
        → قطعاً فارسی است، هرچقدر هم لاتین داشته باشد
        (پست‌های فنیِ فارسی معمولاً نام محصولات لاتین دارند؛ این قاعده
        جلوی تشخیص اشتباه «انگلیسی» را می‌گیرد)
      • در غیر این صورت همان نسبت قبلی
    """
    fa = len(FA_CHARS_RE.findall(text))
    en = len(EN_CHARS_RE.findall(text))
    if fa == 0 and en == 0:
        return default
    if fa == 0:
        return "en"
    if en == 0:
        return "fa"
    if len(FA_ONLY_RE.findall(text)) >= 4 and fa >= 8:
        return "fa"
    if fa >= en * 0.35:
        return "fa"
    return "en"


def clean(text: str, strip_links: bool = True) -> str:
    """حکاکت متن خام برای موتور گفتار."""
    if not text:
        return ""
    t = text.replace("\r\n", "\n").replace("\r", "\n")
    t = ZERO_WIDTH_RE.sub("", t)
    t = t.translate(ARABIC_TO_PERSIAN)
    t = MD_DECOR_RE.sub("", t)          # علائم مارک‌داون
    t = MENTION_RE.sub("", t)          # @username → حذف (گفتارش قابل فهم نیست)
    if strip_links:
        t = TG_URL_RE.sub(" ", t)
        t = URL_RE.sub(" لینک ", t) if detect_lang(text) == "fa" else URL_RE.sub(" link ", t)
    t = HASHTAG_RE.sub(r"\1", t)        # #سلام → سلام
    t = MULTI_SPACE_RE.sub(" ", t)
    t = MULTI_NL_RE.sub("\n\n", t)
    # حذف خط‌هایی که فقط علامت‌اند (مثل خط جداکننده «────»)
    lines = []
    for line in t.split("\n"):
        stripped = line.strip()
        if stripped and len(set(stripped)) <= 2 and not stripped[:1].isalnum():
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def prepare(text: str, voice_id: str = "auto", strip_links: bool = True) -> Prepared:
    """پاک‌سازی + تشخیص زبان + نرمال‌سازی برای گفتار طبیعی."""
    body = clean(text, strip_links=strip_links)
    if str(voice_id).startswith("fa-"):
        # هر صدای فارسی (دیلرا/فرید/گوگل/…) یعنی خروجی فارسی است
        lang = "fa"
    elif voice_id.startswith("en-"):
        lang = "en"
    else:
        lang = detect_lang(body)
    # اعداد و نمادها به شکلی تبدیل شوند که موتور گفتار روان بخواندشان
    body = to_speech(body, lang)
    return Prepared(text=body, lang=lang)


# ── تقسیم پست‌های بلند ─────────────────────────────────────

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?؟…])\s+|\n+")


def split_long(text: str, max_chars: int = 1400) -> list[str]:
    """متن بلند را در مرز جمله/پاراگراف به قطعه‌های کوتاه‌تر تقسیم می‌کند."""
    text = (text or "").strip()
    if len(text) <= max_chars:
        return [text] if text else []

    parts: list[str] = []
    for paragraph in text.split("\n\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= max_chars:
            parts.append(paragraph)
            continue
        buffer = ""
        for sentence in _SENTENCE_SPLIT_RE.split(paragraph):
            if not sentence:
                continue
            if len(buffer) + len(sentence) + 1 <= max_chars:
                buffer = f"{buffer} {sentence}".strip()
            else:
                if buffer:
                    parts.append(buffer)
                buffer = sentence
        if buffer:
            parts.append(buffer)

    # اگر هنوز قطعه‌ای بیش از حد بزرگ ماند (بدون نقطه)، اجباراً برش بزن
    final: list[str] = []
    for p in parts:
        while len(p) > max_chars:
            cut = p.rfind(" ", 0, max_chars)
            cut = cut if cut > max_chars // 2 else max_chars
            final.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            final.append(p)
    return final


def condense(text: str, budget: int = 1000) -> str:
    """چکیده‌ی بدون مدل — وقتی کلید LLM نیست یا خلاصه‌سازی شکست خورد.

    هدف: متن بلند را به اندازه‌ی **یک ویس** برساند (پیش‌فرض `max_chars` یعنی
    ۱۴۰۰ نویسه؛ اینجا ۱۰۰۰ نویسه تا قطعه‌ی دومی ساخته نشود).

    روش: جمله‌به‌جمله از ابتدای متن جلو می‌رویم تا بودجه پر شود —
    برای پست‌های خبری که خبر اصلی معمولاً در جمله‌های اول است.
    """
    text = (text or "").strip()
    if len(text) <= budget:
        return text

    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(text) if p.strip()]
    kept: list[str] = []
    used = 0
    for sentence in parts:
        if used + len(sentence) + 1 > budget:
            break
        kept.append(sentence)
        used += len(sentence) + 1

    if not kept:
        # اولین جمله خودش از بودجه بزرگ‌تر است → برش سخت
        cut = text.rfind(" ", 0, budget)
        cut = cut if cut > budget // 2 else budget
        return text[:cut].strip() + " …"
    return " ".join(kept)


def post_link(chat: dict, message_id: int | None) -> str | None:
    """لینک پست اصلی در کانال (برای قرار دادن در کپشن)."""
    if not message_id:
        return None
    username = chat.get("username")
    if username:
        return f"https://t.me/{username.lstrip('@')}/{message_id}"
    cid = abs(int(chat.get("id", 0)))
    if str(chat.get("type", "")).startswith("channel") and cid:
        return f"https://t.me/c/{cid}/{message_id}"
    return None


# ── هشتگ‌های کنترلی هر پست ───────────────────────────────────
# مثال: «#بی‌صدا» → پست تبدیل نمی‌شود · «#ویدیو #فریدبم» → ویدیو با صدای فرید بم
# این هشتگ‌ها قبل از خواندن از متن حذف می‌شوند تا گوینده آن‌ها را نخواند.
_ZWNJ = "\u200c"
_TAG_RE = re.compile(r"#[^\s#]+")

_SKIP_TAGS = {"بیصدا", "nosound"}
_TRANSLATE_TAGS = {"انگلیسی", "english", "ترجمه"}
_LISTEN_TAGS = {"بشنو", "listen"}
_DIALOG_TAGS = {"گفتگو", "دیالوگ", "dialog"}
_NOALT_TAGS = {"بدونتوضیح", "noalt"}
_EXPORT_TAGS = {"متن", "زیرنویس", "subtitle"}
_MODE_TAGS = {"ویدیو": "video", "video": "video", "صدا": "voice", "هردو": "both", "both": "both"}
_VOICE_TAGS = {
    "فرید": "fa-farid",
    "امیر": "fa-amir",
    "فریدشمرده": "fa-farid-slow",
    "فریدبم": "fa-farid-deep",
    "دیلرا": "fa-dilara",
    "دیلراشمرده": "fa-dilara-slow",
    "دیلرابم": "fa-dilara-deep",
    "دیلراپرانرژی": "fa-dilara-bright",
}


def _tag_key(tag: str) -> str:
    return tag.lstrip("#").replace(_ZWNJ, "").replace(" ", "").lower()


def parse_directives(text: str) -> tuple[str, dict[str, Any]]:
    """هشتگ‌های کنترلی را جدا می‌کند.

    برمی‌گرداند: (متن بدون هشتگ‌های کنترلی، تنظیمات موقتِ این پست)
    کلیدهای تنظیمات: skip (bool)، export (bool)، mode، voice_id (فقط اگر هشتگ آمده باشد).
    """
    opts: dict[str, Any] = {}
    kept_any = False

    def _repl(m: re.Match) -> str:
        nonlocal kept_any
        key = _tag_key(m.group(0))
        if key in _SKIP_TAGS:
            opts["skip"] = True
            return ""
        if key in _EXPORT_TAGS:
            opts["export"] = True
            return ""
        if key in _TRANSLATE_TAGS:
            opts["translate"] = True
            return ""
        if key in _LISTEN_TAGS:
            opts["listen"] = True
            return ""
        if key in _DIALOG_TAGS:
            opts["dialog"] = True
            return ""
        if key in _NOALT_TAGS:
            opts["no_alt"] = True
            return ""
        if key in _MODE_TAGS:
            opts["mode"] = _MODE_TAGS[key]
            return ""
        if key in _VOICE_TAGS:
            opts["voice_id"] = _VOICE_TAGS[key]
            return ""
        return m.group(0)

    cleaned = _TAG_RE.sub(_repl, text or "")
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = "\n".join(line.strip() for line in cleaned.split("\n")).strip()
    return cleaned, opts


_SPEAKER_RE = re.compile(r"^\s*([^\n:：]{1,24})\s*[:：]\s*(.+)$")


def split_dialog(text: str) -> list[tuple[str, str]]:
    """«نام: متن» در هر خط → [(گوینده، متن)]. خطوط بی‌نام به گوینده‌ی قبلی می‌چسبند.

    اگر کمتر از دو گوینده پیدا شود، فهرست خالی برمی‌گرداند (گفتگو نیست).
    """
    segments: list[tuple[str, str]] = []
    for raw in (text or "").split("\n"):
        if not raw.strip():
            continue
        m = _SPEAKER_RE.match(raw)
        if m:
            segments.append((m.group(1).strip(), m.group(2).strip()))
        elif segments:
            who, prev = segments[-1]
            segments[-1] = (who, f"{prev} {raw.strip()}")
    speakers = {who for who, _ in segments}
    return segments if len(speakers) >= 2 else []
