"""خلاصه‌سازی اختیاری متن‌های بلند — با Gemini (تیر رایگان).

اگر GEMINI_API_KEY خالی باشد یا متن کوتاه باشد، هیچ کاری نمی‌کند
و متن اصلی همان‌طور به TTS می‌رود.
"""

from __future__ import annotations

import httpx

from .config import CFG

MIN_CHARS = 1600  # کمتر از این خلاصه نمی‌کنیم

PROMPT_FA = """این متن یک پست کانال تلگرام است. آن را طوری خلاصه کن که برای شنیدن با صدا مناسب باشد:
- همه اعداد و نکات کلیدی حفظ شوند
- لینک‌ها و تبلیغات حذف شوند
- طول نهایی حداقل ۴۰٪ متن اصلی
فقط متن نهایی را بنویس، بدون توضیح:

{body}"""

PROMPT_EN = """This text is a Telegram channel post. Summarize it so it works well as spoken audio:
- Keep all key facts and numbers
- Drop links and promotional filler
- Keep at least 40% of the original length
Reply with only the final text:

{body}"""


async def maybe_summarize(text: str, lang: str) -> str | None:
    """در صورت نیاز متن را خلاصه می‌کند؛ در غیر این صورت None."""
    if not CFG.gemini_api_key or len(text) < MIN_CHARS:
        return None

    prompt = (PROMPT_FA if lang == "fa" else PROMPT_EN).format(body=text[:12000])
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
