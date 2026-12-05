"""بررسی تودرتوی فاصله‌گذاری براکت‌ها در فایل JS (بدون Node)."""
import sys

sys.stdout.reconfigure(encoding="utf-8")

PATH = sys.argv[1] if len(sys.argv) > 1 else r"voicify\worker\standalone\index.js"
src = open(PATH, encoding="utf-8").read()

PAIRS = {"(": ")", "{": "}", "[": "]"}
i, n = 0, len(src)
line = 1
stack: list = []
errors: list = []
mode = None
prev = ""


def adv(ch: str) -> None:
    global line
    if ch == "\n":
        line += 1


while i < n:
    ch = src[i]
    nxt = src[i + 1] if i + 1 < n else ""

    if mode is None:
        if ch == "/" and nxt == "/":
            mode, i = "line", i + 2
            continue
        if ch == "/" and nxt == "*":
            mode, i = "block", i + 2
            continue
        if ch == "/" and prev in "(,=:[!&|?{};+-*%<>~^":
            mode, i = "regex", i + 1
            continue
        if ch == "'":
            mode, i = "sq", i + 1
            continue
        if ch == '"':
            mode, i = "dq", i + 1
            continue
        if ch == "`":
            mode, i = "tpl", i + 1
            continue
        if ch in "({[":
            stack.append((ch, line, False))
        elif ch in ")}]":
            if not stack:
                errors.append(("extra close", ch, line))
            else:
                o, ol, was_tpl = stack.pop()
                if PAIRS[o] != ch:
                    errors.append(("mismatch", o, ol, ch, line))
                elif o == "{" and was_tpl:
                    mode = "tpl"  # بازگشت به داخل رشته template
        if not ch.isspace():
            prev = ch
        adv(ch)
        i += 1
        continue

    if mode == "line":
        if ch == "\n":
            mode = None
        adv(ch)
        i += 1
        continue

    if mode == "block":
        if ch == "*" and nxt == "/":
            mode, i = None, i + 2
            continue
        adv(ch)
        i += 1
        continue

    if mode == "regex":
        if ch == "\\":
            adv(nxt)
            i += 2
            continue
        if ch == "/":
            mode, prev = None, "/"
        adv(ch)
        i += 1
        continue

    if mode in ("sq", "dq"):
        q = "'" if mode == "sq" else '"'
        if ch == "\\":
            adv(nxt)
            i += 2
            continue
        if ch == q:
            mode, prev = None, q
        adv(ch)
        i += 1
        continue

    if mode == "tpl":
        if ch == "\\":
            adv(nxt)
            i += 2
            continue
        if ch == "`":
            mode, prev = None, "`"
        elif ch == "$" and nxt == "{":
            stack.append(("{", line, True))
            mode, prev, i = None, "{", i + 2
            continue
        adv(ch)
        i += 1
        continue

print(f"file: {PATH}")
print("mode at EOF:", mode)
print("unclosed:", stack[-5:] if stack else "NONE")
print("errors:", errors[:5] if errors else "NONE ✅")
