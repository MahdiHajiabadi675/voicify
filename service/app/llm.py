"""خلاصه‌سازی اختیاری متن‌های بلند — با Gemini (تیر رایگان).

اگر GEMINI_API_KEY خالی باشد یا متن کوتاه باشد، None برمی‌گردد
و خودِ سرویس (handlers.py) یک «چکیده‌ی محلی» می‌سازد تا خروجی
همیشه یک ویس باشد، نه چند ویس کوتاه.
"""

from __future__ import annotations

import httpx

from .config import CFG

MIN_CHARS = 1400  # کمتر از این اصلاً خلاصه نمی‌کنیم (همان یک ویس درمی‌آید)

# هدف طول: حداکثر ~۱۰۰۰ نویسه → خروجی «یک» ویس می‌شود (max_chars = ۱۴۰۰)
TARGET_CHARS = 1000

PROMPT_FA = """این متن یک پست کانال تلگرام است. آن را برای شنیدن با صدا خلاصه کن:
- فقط نکات اصلی و اعداد مهم بمانند
- لینک‌ها، تبلیغات و تکرارها حذف شوند
- طول نهایی حداکثر {target} نویسه (حدود یک دقیقه صدا) — این مهم‌ترین قانون است
- حتماً فارسی، روان و کامل بنویس
فقط متن نهایی را بنویس، بدون توضیح، بدون عنوان:

{body}"""

PROMPT_EN = """This is a Telegram channel post. Summarize it for listening as audio:
- Keep only the key points and important numbers
- Drop links, ads and repetition
- Final length: at most {target} characters (about one minute of audio) — this is the most important rule
- Write fluent English
Reply with only the final text, no title, no notes:

{body}"""


async def maybe_summarize(text: str, lang: str) -> str | None:
    """در صورت نیاز متن را خلاصه می‌کند؛ در غیر این صورت None."""
    if not CFG.gemini_api_key or len(text) < MIN_CHARS:
        return None

    prompt = (PROMPT_FA if lang == "fa" else PROMPT_EN).format(
        target=TARGET_CHARS, body=text[:12000]
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 2048, "temperature": 0.3},
    }

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-2.0-flash:generateContent"
    )
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            r = await client.post(url, params={"key": CFG.gemini_api_key}, json=payload)
            if r.status_code != 200:
                print(f"[llm] Gemini {r.status_code}: {r.text[:200]}")
                return None
            data = r.json()
            parts = data["candidates"][0]["content"]["parts"]
            out = "".join(p.get("text", "") for p in parts).strip()
            if not out or len(out) < 40:
                return None
            return out
    except Exception as exc:  # noqa: BLE001 — خلاصه‌سازی هرگز نباید خطای اصلی را بشکند
        print(f"[llm] خلاصه‌سازی انجام نشد: {exc}")
        return None


async def translate(text: str, target: str = "English") -> str | None:
    """ترجمه‌ی متن با Gemini (رایگان). در خطا None برمی‌گرداند و متن اصلی خوانده می‌شود."""
    if not CFG.gemini_api_key or not text.strip():
        return None
    prompt = (
        f"Translate the following text into fluent {target}. "
        "Keep numbers and names. Reply with only the translation.\n\n" + text[:12000]
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 4096, "temperature": 0.2},
    }
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(url, params={"key": CFG.gemini_api_key}, json=payload)
            if r.status_code != 200:
                print(f"[llm] ترجمه: Gemini {r.status_code}")
                return None
            parts = r.json()["candidates"][0]["content"]["parts"]
            out = "".join(p.get("text", "") for p in parts).strip()
            return out or None
    except Exception as exc:  # noqa: BLE001
        print(f"[llm] ترجمه انجام نشد: {exc}")
        return None


async def describe_image(data: bytes, lang: str = "fa") -> str | None:
    """توضیح کوتاه یک عکس برای نابینایان (Gemini، سهمیه‌ی رایگان)."""
    if not CFG.gemini_api_key or not data:
        return None
    import base64

    instruction = (
        "این عکس را برای شخص نابینا در حداکثر دو جمله‌ی کوتاه توصیف کن. "
        "فقط توصیف را بنویس، بدون عنوان. به فارسی." if lang == "fa"
        else "Describe this image for a blind listener in at most two short sentences. Only the description."
    )
    payload = {
        "contents": [{"parts": [
            {"text": instruction},
            {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(data).decode()}},
        ]}],
        "generationConfig": {"maxOutputTokens": 200, "temperature": 0.2},
    }
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            r = await client.post(url, params={"key": CFG.gemini_api_key}, json=payload)
            if r.status_code != 200:
                print(f"[llm] توضیح تصویر: Gemini {r.status_code}")
                return None
            parts = r.json()["candidates"][0]["content"]["parts"]
            out = "".join(p.get("text", "") for p in parts).strip()
            return out[:400] or None
    except Exception as exc:  # noqa: BLE001
        print(f"[llm] توضیح تصویر انجام نشد: {exc}")
        return None
