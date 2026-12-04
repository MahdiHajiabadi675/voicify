#!/usr/bin/env python3
"""
دانلود خودکار فونت فارسی «وزیرمتن» (MIT، رایگان) برای تصویر ویدیو.

    python scripts/get_font.py

فایل‌های زیر ساخته می‌شوند:
    assets/fonts/Vazirmatn-Bold.ttf
    assets/fonts/Vazirmatn-Regular.ttf
"""

from __future__ import annotations

import io
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

RELEASE_ZIP = "https://github.com/rastikerdar/vazirmatn/releases/download/v33.003/vazirmatn-v33.003.zip"
WANTED = ("Vazirmatn-Bold.ttf", "Vazirmatn-Regular.ttf")
DEST = Path(__file__).resolve().parents[1] / "assets" / "fonts"


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    existing = [p for p in WANTED if (DEST / p).exists()]
    if len(existing) == len(WANTED):
        print(f"فونت از قبل موجود است: {DEST}")
        return 0

    print(f"دانلود {RELEASE_ZIP} …")
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    req = urllib.request.Request(RELEASE_ZIP, headers={"User-Agent": "voicify/0.1"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(tmp_path, "wb") as out:
        total = 0
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            out.write(chunk)
            total += len(chunk)
    print(f"دانلود شد ({total // 1024} KB) — در حال استخراج …")

    extracted: list[str] = []
    with zipfile.ZipFile(tmp_path) as zf:
        for info in zf.infolist():
            name = Path(info.filename).name
            if name in WANTED:
                with zf.open(info) as src, open(DEST / name, "wb") as dst:
                    dst.write(src.read())
                extracted.append(name)

    tmp_path.unlink(missing_ok=True)

    if not extracted:
        print("هیچ فونتی در فایل پیدا نشد — ساختار ZIP تغییر کرده است.")
        return 1

    for name in extracted:
        size = (DEST / name).stat().st_size // 1024
        print(f"✅ {DEST / name}  ({size} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
