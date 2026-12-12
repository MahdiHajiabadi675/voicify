"""تست صدای آفلاین امیر (Piper) و پشتیبان فرید — بدون شبکه.

اجرا از ریشه‌ی ریپو:  python scripts/test_piper.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="voicify-piper-")
sys.path.insert(0, str(ROOT / "service"))

from app import engines, textprep  # noqa: E402
from app.config import CFG  # noqa: E402
from app import settings_ui  # noqa: E402
from app.engines import piper  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else f" → {detail}"))
    if not cond:
        FAILS.append(name)


print("ثبت صدا:")
check("امیر در لیست گوینده‌ها است", any(k == "fa-amir" for k, _ in settings_ui.VOICE_OPTIONS))
check("برچسب #امیر صدا را انتخاب می‌کند", textprep.parse_directives("سلام #امیر")[1].get("voice_id") == "fa-amir")
check("امیر در /voice پذیرفته می‌شود", "fa-amir" in engines.VOICE_MAP)
check("بدون پوشه‌ی مدل، مسیر مدل None است", piper.model_path("fa-amir") is None)

print("پشتیبان فرید وقتی Piper در دسترس نیست:")
used: list[str] = []


async def fake_edge(text, voice, lang, out, tune=None):
    used.append(voice)
    out.write_bytes(b"x" * 2048)
    return out


engines._engines = lambda: [("edge", True, fake_edge)]
CFG.piper_bin = ""
CFG.piper_model_dir = ""


async def main() -> None:
    work = Path(tempfile.mkdtemp(prefix="work-"))
    syn = await engines.synthesize("سلام دنیا", "fa-amir", "fa", work)
    check("موتور نهایی edge است", syn.engine == "edge", syn.engine)
    check("صدای فرید انتخاب شد", used and used[-1] == "fa-IR-FaridNeural", used)

    print()
    if FAILS:
        print(f"❌ {len(FAILS)} تست ناموفق")
        sys.exit(1)
    print("✅ همه‌ی تست‌ها گذشتند")


asyncio.run(main())
