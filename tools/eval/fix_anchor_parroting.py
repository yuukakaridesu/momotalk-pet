# -*- coding: utf-8 -*-
"""Fix the two leaks that dominated the k=3 failures.

1. ANCHOR PARROTING. Asked "小雪是谁？" she answered
   「そ、そんな個人的な質問を、こんな風に聞けるわけないでしょ！？」
   - a real Yuuka line, taken verbatim from the "tone reference" block. The
   prompt says "don't copy" but nothing enforced it. A deterministic check can:
   if a reply sentence of reasonable length appears verbatim inside the context
   block, she copied instead of writing. Then regenerate.

2. "XX 是谁？" read as "who are YOU?" - asked "茜是谁？" she replied
   「私です。早瀬ユウカと申します。」. The people block lists who is mentioned but
   never says what to DO with it. The header now instructs: answer about that
   person, name them first, do not answer about yourself.

ASCII-only source.
"""

import io
import sys

CHECKS = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\checks.py"
CONTEXT = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\context.py"
ENGINE = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\engine.py"

ECHO_FN = '''

# ------------------------------------------------------- anchor parroting
# Measured failure: asked about a person, she returned an entire real line that
# had been supplied as a "tone reference". The instruction "do not copy" was in
# the prompt and simply not obeyed, so it is checked mechanically instead.
def check_echo(lines, context_text, min_len=10):
    if not context_text:
        return []
    problems = []
    for ln in lines:
        ja = (getattr(ln, "ja", "") or "").strip()
        if len(ja) >= min_len and ja in context_text:
            problems.append("copied a phrasing anchor verbatim: %s" % ja[:36])
    return problems
'''


def patch_checks():
    t = io.open(CHECKS, encoding="utf-8").read()
    if "def check_echo" not in t:
        t = t.rstrip() + "\n" + ECHO_FN
        io.open(CHECKS, "w", encoding="utf-8", newline="\n").write(t)
        print("checks: check_echo added")

    t = io.open(CHECKS, encoding="utf-8").read()
    if "check_echo(lines, context_text" in t.split("def run_all")[1][:600]:
        print("checks: already wired")
        return
    old = "def run_all(lines, user_text, raw_text=\"\", recent_ja=None):"
    new = ("def run_all(lines, user_text, raw_text=\"\", recent_ja=None,\n"
           "            context_text=None):")
    assert old in t, "run_all signature anchor"
    t = t.replace(old, new, 1)

    anchor = "    # 2b) does she know her own name?"
    add = ('    # 2d) did she copy a phrasing anchor instead of writing?\n'
           '    for _p in check_echo(lines, context_text or \"\"):\n'
           '        res.hard.append("echo: %s" % _p)\n\n'
           + anchor)
    assert anchor in t, "run_all body anchor"
    t = t.replace(anchor, add, 1)
    io.open(CHECKS, "w", encoding="utf-8", newline="\n").write(t)
    print("checks: run_all wired")


def patch_engine():
    t = io.open(ENGINE, encoding="utf-8").read()
    if "context_text=self._ctx_text" in t:
        print("engine: already wired")
        return
    # remember the context text for this turn
    old = '        ctx = self.context_block(user_text)\n        if ctx:\n            system = system + "\\n\\n" + ctx'
    new = ('        ctx = self.context_block(user_text)\n'
           '        self._ctx_text = ctx\n'
           '        if ctx:\n'
           '            system = system + "\\n\\n" + ctx')
    n = t.count(old)
    assert n >= 1, "ctx injection anchor"
    t = t.replace(old, new)

    old2 = "                               recent_ja=self._recent_ja)"
    new2 = ("                               recent_ja=self._recent_ja,\n"
            "                               context_text=getattr(self, \"_ctx_text\", None))")
    t = t.replace(old2, new2)

    if "_ctx_text" not in t.split("def context_block")[0]:
        t = t.replace("        self._recent_ja = []      # her last few sentences, for the\n",
                      "        self._ctx_text = \"\"        # this turn's context block\n"
                      "        self._recent_ja = []      # her last few sentences, for the\n", 1)
    io.open(ENGINE, "w", encoding="utf-8", newline="\n").write(t)
    print("engine: context_text plumbed into checks (%d sites)" % n)


def patch_people_header():
    t = io.open(CONTEXT, encoding="utf-8").read()
    old = '    lines = ["\\u3010\\u4e0b\\u9762\\u63d0\\u5230\\u7684\\u4eba\\u3011"]'
    new = ('    lines = ["\\u3010\\u4e0b\\u9762\\u63d0\\u5230\\u7684\\u4eba\\u3011"\n'
           '             "\\uff08\\u88ab\\u95ee\\u300c\\u67d0\\u4eba\\u662f\\u8c01\\u300d\\u65f6\\uff0c"\n'
           '             "\\u8bf4\\u7684\\u662f\\u4ed6/\\u5979\\uff0c\\u4e0d\\u662f\\u4f60\\uff1b"\n'
           '             "\\u5148\\u70b9\\u51fa\\u8fd9\\u4e2a\\u4eba\\u7684\\u540d\\u5b57\\uff0c"\n'
           '             "\\u518d\\u8bf4\\u4f60\\u4eec\\u7684\\u5173\\u7cfb\\uff09"]')
    if old in t:
        t = t.replace(old, new, 1)
        io.open(CONTEXT, "w", encoding="utf-8", newline="\n").write(t)
        print("context: people header tells her what to do")
    else:
        print("context: people header anchor not found")


if __name__ == "__main__":
    patch_checks()
    patch_engine()
    patch_people_header()
    sys.exit(0)
