"""موتور محلی Piper (اختیاری) — کاملاً رایگان و آفلاین.

برای فعال‌سازی:
  1) Piper را نصب کنید:  https://github.com/rhasspy/piper
  2) یک مدل صدا دانلود کنید (مثلاً en_US-lessac-medium.onnx + .onnx.json)
  3) در .env بگذارید:
       PIPER_BIN=/usr/local/bin/piper
       PIPER_VOICE=/models/fa/voice.onnx
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from ..config import CFG


def piper_available() -> bool:
    if not CFG.piper_bin:
        return False
    return shutil.which(CFG.piper_bin) is not None or Path(CFG.piper_bin).exists()


async def synthesize_piper(text: str, voice: str, lang: str, out: Path) -> Path:
    if not piper_available() or not CFG.piper_voice:
        raise RuntimeError("Piper پیکربندی نشده است")

    wav_path = out.with_suffix(".wav")
    proc = await asyncio.create_subprocess_exec(
        CFG.piper_bin,
        "--model",
        CFG.piper_voice,
        "--output_file",
        str(wav_path),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate(input=text.encode("utf-8"))
    if proc.returncode != 0:
        raise RuntimeError(f"Piper خطا داد: {stderr.decode('utf-8', 'ignore')[:200]}")
    return wav_path
