"""بررسی اینکه همه‌ی توابعی که فراخوانی می‌شوند تعریف شده‌اند."""
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

PATH = sys.argv[1] if len(sys.argv) > 1 else r"voicify\worker\standalone\index.js"
src = open(PATH, encoding="utf-8").read()

names = [
    "handleCommand", "handleCallback", "roleOf", "getChannel", "enqueuePost",
    "looksLikeCommand", "send", "editMsg", "answer", "parseCommand",
    "menuText", "kbMenu", "settingsText", "kbMain", "kbMode", "kbVoice",
    "jobsText", "statsText", "statusText", "upsertChannel", "tg",
    "voiceLabel", "onoff", "metaOf", "loadStats", "ownersOf", "whenTs",
    "reportJob", "verifyHeader", "json", "bodyOf", "debugInfo", "runMigrate",
]

bad = []
for n in names:
    defs = len(re.findall(r"(?:async\s+)?function\s+" + n + r"\b", src))
    uses = len(re.findall(r"\b" + n + r"\s*\(", src)) - defs
    status = "✅" if defs >= 1 else "❌"
    if defs < 1:
        bad.append(n)
    print(f"{status} {n}: def={defs} use={uses}")

print("\nنتیجه:", "همه تعریف شده‌اند ✅" if not bad else f"تعریف نشده: {bad}")
