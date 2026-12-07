"""ساخت زیرنویس SRT از زمان‌بندی کلمه‌ها (رایگان — فقط محاسبه)."""

from __future__ import annotations


def _ts(seconds: float) -> str:
    ms = int(round(max(seconds, 0.0) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def cues(words: list[dict], max_words: int = 7, max_secs: float = 4.0) -> list[tuple[float, float, str]]:
    """کلمه‌ها را به بلوک‌های کوتاه زیرنویس تبدیل می‌کند."""
    out: list[tuple[float, float, str]] = []
    bucket: list[dict] = []
    for w in words:
        token = str(w.get("text", "")).strip()
        if not token:
            continue
        bucket.append({**w, "text": token})
        span = float(bucket[-1].get("end", 0.0)) - float(bucket[0].get("start", 0.0))
        if len(bucket) >= max_words or span >= max_secs:
            out.append(_flush(bucket))
            bucket = []
    if bucket:
        out.append(_flush(bucket))
    return out


def _flush(bucket: list[dict]) -> tuple[float, float, str]:
    start = float(bucket[0].get("start", 0.0))
    end = float(bucket[-1].get("end", start + 0.5))
    return start, max(end, start + 0.3), " ".join(str(b["text"]) for b in bucket)


def to_srt(words: list[dict]) -> str:
    parts = []
    for i, (start, end, text) in enumerate(cues(words), start=1):
        parts.append(f"{i}\n{_ts(start)} --> {_ts(end)}\n{text}\n")
    return "\n".join(parts)
