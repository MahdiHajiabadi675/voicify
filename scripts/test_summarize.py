"""تست مسیر خلاصه‌سازی: باید «یک» ویس تولید کند، نه چند ویس کوتاه."""
from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service"))

from app import handlers, llm, media, store, textprep  # noqa: E402
from app.config import CFG  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    if cond:
        print(f"  ✅ {name}")
    else:
        print(f"  ❌ {name} → {detail}")
        FAILS.append(name)


# ── ۱) خودِ condense ──────────────────────────────────────────
print("1) textprep.condense")
long_par = ("این یک جمله‌ی آزمایشی کوتاه است. " * 30).strip()  # ~۹۰۰ نویسه
src = "\n\n".join([long_par, long_par, long_par])  # ~۲۷۰۰ نویسه
out = textprep.condense(src, budget=1000)
check("کوتاه شد", len(out) <= 1000, f"{len(out)}")
check("خالی نشد", len(out) > 100, len(out))
check("متن کوتاه دست نمی‌خورد", textprep.condense("سلام", 1000) == "سلام")
one_line = "x" * 5000
check("متن بدون نقطه برش می‌خورد", len(textprep.condense(one_line, 1000)) <= 1010,
      len(textprep.condense(one_line, 1000)))

# ── ۲) کل مسیر handle_post با summarize=1 بدون کلید LLM ───────
print("2) handle_post — summarize روشن، کلید LLM ندارد")


class FakeTG:
    def __init__(self) -> None:
        self.voices: list[str] = []

    async def send_voice(self, chat_id, path, caption=None, reply_to=None, **kw):
        self.voices.append(str(caption or ""))
        return {"message_id": 1000 + len(self.voices), "voice": {"file_id": "v"}}

    async def send_video(self, chat_id, path, caption=None, reply_to=None, **kw):
        self.voices.append("VIDEO:" + str(caption or ""))
        return {"message_id": 2000, "video": {"file_id": "v"}}

    async def delete_message(self, chat_id, mid):
        return {}

    async def chat_admins(self, chat_id):
        return {111111}


async def fake_synthesize(text, voice, lang, workdir):
    p = Path(workdir) / "f.mp3"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    return types.SimpleNamespace(engine="edge", path=p, words=None)


async def fake_to_voice(src, dst, music=None):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(b"x")
    return dst


async def fake_summarize(text, lang):  # شبیه‌سازی «کلید نیست / شکست خورد»
    return None


async def run_post(summarize: int, text: str, llm_fn) -> list[str]:
    tg = FakeTG()
    handlers.TG = tg
    handlers.llm.maybe_summarize = llm_fn
    handlers.engines.synthesize = fake_synthesize
    handlers.engines.synthesize_timed = fake_synthesize
    handlers.engines.resolve_voice = lambda v, lang: "fa-IR-Test"
    handlers.media.to_voice = fake_to_voice
    handlers.media.pick_music = lambda: None

    async def get_settings(chat_id, meta=None):
        return {
            "chat_id": chat_id, "mode": "voice", "voice_id": "auto",
            "summarize": summarize, "music": 0, "edit_updates": 1,
            "daily_limit": 0, "translate": 0, "enabled": 1,
        }

    store.get_settings = get_settings
    store.quota_ok = lambda cid, limit: True
    store.start_job = lambda *a, **k: "job1"
    store.finish_job = lambda *a, **k: None
    store.save_render = lambda *a, **k: None
    store.get_render = lambda cid, mid: []
    store.report_job = lambda *a, **k: asyncio.sleep(0)

    await handlers.handle_post({
        "chat": {"id": -1001, "type": "channel", "title": "کانال"},
        "message_id": 77,
        "text": text,
        "settings": await get_settings(-1001),
    })
    return tg.voices


CFG.data_dir.mkdir(parents=True, exist_ok=True)
(CFG.data_dir / "work").mkdir(parents=True, exist_ok=True)

LONG = ("\n\n".join([
    "خبر مهم امروز این است که قیمت‌ها تغییر کرد و مردم نگران شدند. " * 8,
    "کارشناسان می‌گویند این روند ادامه خواهد داشت و باید آماده بود. " * 8,
    "دولت اعلام کرد که برنامه‌ی جدیدی دارد و جزئیات به‌زودی منتشر می‌شود. " * 8,
    "در پایان هم باید گفت که شرایط پیچیده است و تصمیم‌گیری سخت. " * 8,
]))
print(f"   طول متن: {len(LONG)} نویسه")


async def main() -> None:
    voices = await run_post(1, LONG, fake_summarize)
    check("بدون LLM فقط ۱ ویس ساخته شد", len(voices) == 1, f"{len(voices)} ویس")

    async def llm_ok(text, lang):
        return "خلاصه‌ی کوتاه تولیدشده توسط مدل زبانی برای آزمایش. " * 8

    voices2 = await run_post(1, LONG, llm_ok)
    check("با LLM هم فقط ۱ ویس", len(voices2) == 1, f"{len(voices2)} ویس")

    voices3 = await run_post(0, LONG, fake_summarize)
    check("با summarize=0 پست کامل تقسیم می‌شود", len(voices3) > 1, f"{len(voices3)}")


asyncio.run(main())

print("\nنتیجه:", "همه پاس ✅" if not FAILS else f"شکست: {FAILS}")
sys.exit(1 if FAILS else 0)
