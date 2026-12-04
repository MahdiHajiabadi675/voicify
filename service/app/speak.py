"""
آماده‌سازی متن برای «گفتار طبیعی».

موتور TTS متن را همان‌طور می‌خواند که نوشته شده؛ بنابراین:
  • «۸۵٪» باید «هشتاد و پنج درصد» شود
  • «۱۲٬۴۰۰» باید «دوازده هزار و چهارصد» خوانده شود، نه به‌صورت پراکنده
  • شماره تلفن «۰۹۱۲…» نباید عدد بزرگ شود، بلکه رقم‌به‌رقم خوانده شود
  • «۱۰-۲۰» باید «ده تا بیست» شود
  • ایموجی و نمادهای عجیب حذف شوند تا صدا «ستاره» نگوید

همه‌ی این‌ها مستقیماً روی روانی صدا اثر دارند.
"""

from __future__ import annotations

import re

# ── ارقام ──────────────────────────────────────────────────
_PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_DIGIT_MAP = str.maketrans(_PERSIAN_DIGITS + _ARABIC_DIGITS, "0123456789" * 2)

GROUP_SEP = ",٬"                       # جداکننده هزارگی
DEC_SEP = ".٫"                         # جداکننده اعشار

ONES = ["", "یک", "دو", "سه", "چهار", "پنج", "شش", "هفت", "هشت", "نه"]
TEENS = ["ده", "یازده", "دوازده", "سیزده", "چهارده", "پانزده", "شانزده", "هفده", "هجده", "نزده"]
TENS = ["", "ده", "بیست", "سی", "چهل", "پنجاه", "شصت", "هفتاد", "هشتاد", "نود"]
HUNDREDS = ["", "یکصد", "دوصد", "سهصد", "چهارصد", "پانصد", "ششصد", "هفتصد", "هشتصد", "نهصد"]
SCALES = ["", "هزار", "میلیون", "میلیارد", "تریلیون"]

# ایموجی + نشانگرهای ارتفاع (نیم‌فاصله ــــ عمداً حذف نمی‌شود)
EMOJI_RE = re.compile(
    "["
    "\U0001F1E6-\U0001F1FF"
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U00002B00-\U00002BFF"
    "\U0000FE00-\U0000FE0F"
    "\U00002190-\U000021FF"
    "]+"
)

# عدد هزارگی: 1,200,000  |  ۱۲٬۴۰۰
GROUP_RE = re.compile(r"\d{1,3}(?:[,٬]\d{3})+")
# عدد معمولی یا اعشاری: 9  |  12.5  |  ۱۲٫۵
DEC_OR_INT_RE = re.compile(r"\d+(?:[.,٫]\d+)?")
# بازه عددی: ۱۰-۲۰  یا 10–20
RANGE_RE = re.compile(r"(?<=\d)\s*[-–—]\s*(?=\d)")
# ساعت: ۹:۳۰
TIME_RE = re.compile(r"(?<=\d):(?=\d)")


def _under_thousand(n: int) -> str:
    parts: list[str] = []
    h, rem = divmod(n, 100)
    if h:
        parts.append(HUNDREDS[h])
    if rem >= 20:
        t, u = divmod(rem, 10)
        if TENS[t]:
            parts.append(TENS[t])
        if u:
            parts.append(ONES[u])
    elif rem >= 10:
        parts.append(TEENS[rem - 10])
    elif rem:
        parts.append(ONES[rem])
    return " و ".join(parts)


def int_to_words_fa(n: int) -> str:
    if n == 0:
        return "صفر"
    sign = "منفی " if n < 0 else ""
    n = abs(n)
    groups: list[str] = []
    scale = 0
    while n:
        n, g = divmod(n, 1000)
        if g:
            if scale == 0:
                groups.append(_under_thousand(g))
            else:
                # در گفتار معمولاً می‌گوییم «هزار» نه «یک هزار»
                prefix = "" if (g == 1 and scale == 1) else f"{_under_thousand(g)} "
                groups.append(f"{prefix}{SCALES[min(scale, len(SCALES) - 1)]}")
        scale += 1
    return sign + " و ".join(reversed(groups))


def _digit_wise(raw: str) -> str:
    """خوانش رقم‌به‌رقم (شماره تلفن، کد پیگیری، دنباله اعشار)"""
    return " ".join("صفر" if d == "0" else ONES[int(d)] for d in raw)


def number_to_words(raw: str) -> str:
    digits = raw.translate(_DIGIT_MAP)
    for sep in GROUP_SEP + DEC_SEP:
        digits = digits.replace(sep, "")
    if not digits or not digits.isdigit():
        return raw
    # شماره‌های طولانی یا با صفر ابتدایی → رقم‌به‌رقم
    if digits.startswith("0") or len(digits) > 9:
        return _digit_wise(digits)
    return int_to_words_fa(int(digits))


def _convert_numbers(text: str) -> str:
    # ۱) ارقام هزارگی
    text = GROUP_RE.sub(lambda m: number_to_words(m.group(0)), text)

    # ۲) بقیه اعداد (+ اعشار)
    def _repl(m: re.Match) -> str:
        raw = m.group(0)
        sep = next((s for s in DEC_SEP + "," if s in raw), None)
        if not sep:
            return number_to_words(raw)
        int_part, _, frac_part = raw.partition(sep)
        words = [number_to_words(int_part or "0")]
        if frac_part.isdigit():
            words.append("ممیز")
            words.append(_digit_wise(frac_part))
        return " ".join(words)

    return DEC_OR_INT_RE.sub(_repl, text)


def _strip_symbols(text: str) -> str:
    """نمادهایی که TTS آن‌ها را با کلمه‌ی عجیب می‌خواند حذف می‌کند.

    نکته: در کلاس کاراکتر از بازه‌ی '-' استفاده نشده تا نقطه/کاما حذف نشوند.
    """
    out = EMOJI_RE.sub(" ", text)
    out = re.sub(r"[#=@&$+~^|\\<>*=«»]", " ", out)
    out = re.sub("[\u2605\u2606\u2713\u2714\u2716\u2717\u2718\u00d7\u00f7\u2022\u25cf]", " ", out)
    out = re.sub("[\u00a9\u00ae\u2122]", " ", out)
    return out


def to_speech(text: str, lang: str = "fa") -> str:
    """تبدیل متن خام به متنی که موتور گفتار روان می‌خواندش."""
    if not text:
        return ""
    t = _strip_symbols(text)

    if lang == "fa":
        t = re.sub(r"(\d)\s*[٪%]\s*", r"\1 درصد ", t)   # ۸۵٪ → ۸۵ درصد
        t = RANGE_RE.sub(" تا ", t)                       # ۱۰-۲۰ → … تا …
        t = TIME_RE.sub(" و ", t)                         # ۹:۳۰ → ۹ و ۳۰
        t = _convert_numbers(t)
        t = t.replace("&", " و ").replace("+", " بعلاوه ")
        t = _strip_symbols(t)
        t = re.sub(r"[ \t]{2,}", " ", t)
        t = re.sub(r"\s+([،.؟!؛:])", r"\1", t)
        t = re.sub(r"([،.؟!؛:]){2,}", r"\1", t)
        t = t.strip()

    return t
