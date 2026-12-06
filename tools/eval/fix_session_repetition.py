# -*- coding: utf-8 -*-
"""Make the repetition check session-wide instead of an 8-line window.

Measured: one run produced 10 duplicate openers in 30 lines while the check
passed. The check only compared against the last 8 sentences, so anything
repeated from further back was invisible - and a two-sentence reply pushes each
turn out of the window quickly.

The evaluator already measures duplicates across the whole conversation, so the
runtime check was simply weaker than the metric it was supposed to satisfy.
Now both count the whole session.

ASCII-only source.
"""

import io
import sys

CHECKS = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\checks.py"
ENGINE = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\engine.py"

OLD_CHECK = '''def check_repetition(lines, recent_ja):
    """Flag a line whose opening repeats a recent reply."""
    if not recent_ja:
        return []
    seen = {_key(x) for x in recent_ja if x}
    problems = []
    for ln in lines:
        k = _key(getattr(ln, "ja", ""))
        if k and k in seen:
            problems.append("repeats a recent opener: %s" % k)
    return problems'''

NEW_CHECK = '''def check_repetition(lines, recent_ja, session_openers=None):
    """Flag an opener already used earlier in THIS conversation.

    The previous version only looked at the last 8 sentences, which let 10
    duplicate openers through in a 30-line conversation - the window moved past
    them. A desktop pet repeats herself across a whole chat, not just across two
    turns, so the scope is the session.
    """
    seen = {_key(x) for x in (recent_ja or []) if x}
    for opener, count in (session_openers or {}).items():
        if count > 0:
            seen.add(opener)
    if not seen:
        return []
    problems = []
    for ln in lines:
        k = _key(getattr(ln, "ja", ""))
        if k and k in seen:
            problems.append("opener already used this session: %s" % k)
    return problems'''


def patch_checks():
    t = io.open(CHECKS, encoding="utf-8").read()
    if "session_openers" in t:
        print("checks: already patched")
        return
    assert OLD_CHECK in t, "check_repetition anchor"
    t = t.replace(OLD_CHECK, NEW_CHECK, 1)

    old_sig = ('def run_all(lines, user_text, raw_text="", recent_ja=None,\n'
               "            context_text=None):")
    new_sig = ('def run_all(lines, user_text, raw_text="", recent_ja=None,\n'
               "            context_text=None, session_openers=None):")
    assert old_sig in t, "run_all signature"
    t = t.replace(old_sig, new_sig, 1)

    old_call = "    for _p in check_repetition(lines, recent_ja or []):"
    new_call = ("    for _p in check_repetition(lines, recent_ja or [],\n"
                "                                 session_openers):")
    assert old_call in t, "check_repetition call"
    t = t.replace(old_call, new_call, 1)
    io.open(CHECKS, "w", encoding="utf-8", newline="\n").write(t)
    print("checks: session-wide repetition installed")


def patch_engine():
    t = io.open(ENGINE, encoding="utf-8").read()
    if "_session_openers" in t:
        print("engine: already patched")
        return
    old = '        self._bucket_counts = {}\n'
    new = (old +
           '        # every opener produced in this conversation, so a repetition\n'
           '        # 20 lines back is still caught\n'
           '        self._session_openers = {}\n')
    assert old in t, "state anchor"
    t = t.replace(old, new, 1)

    old2 = ("                               context_text=getattr(self, \"_ctx_text\", None))")
    new2 = ("                               context_text=getattr(self, \"_ctx_text\", None),\n"
            "                               session_openers=self._session_openers)")
    n = t.count(old2)
    assert n >= 1, "run_all call"
    t = t.replace(old2, new2)

    old3 = ("        for ln in lines:\n"
            "            b = rerank.ending_bucket(ln.ja)\n"
            "            self._bucket_counts[b] = self._bucket_counts.get(b, 0) + 1")
    new3 = old3 + ("\n"
                   "        for ln in lines:\n"
                   "            k = (ln.ja or \"\").strip()[:10]\n"
                   "            if k:\n"
                   "                self._session_openers[k] = self._session_openers.get(k, 0) + 1")
    n3 = t.count(old3)
    assert n3 >= 1, "bookkeeping anchor"
    t = t.replace(old3, new3)
    io.open(ENGINE, "w", encoding="utf-8", newline="\n").write(t)
    print("engine: openers tracked (%d bookkeeping sites, %d check sites)" % (n3, n))


def reset_hook():
    """clear_history() must also reset the session openers."""
    t = io.open(ENGINE, encoding="utf-8").read()
    if "self._session_openers = {}" in t.split("def clear_history")[1][:400] if "def clear_history" in t else False:
        print("engine: clear_history already resets")
        return
    i = t.find("def clear_history")
    if i < 0:
        print("engine: no clear_history found")
        return
    j = t.find("\n    def ", i + 10)
    body = t[i:j]
    if "self._session_openers" in body:
        print("engine: clear_history already resets")
        return
    # append reset lines just before the end of the method
    new_body = body.rstrip("\n") + ("\n        self._session_openers = {}\n"
                                    "        self._bucket_counts = {}\n")
    t = t[:i] + new_body + t[j:]
    io.open(ENGINE, "w", encoding="utf-8", newline="\n").write(t)
    print("engine: clear_history resets session state")


def main():
    patch_checks()
    patch_engine()
    reset_hook()
    return 0


if __name__ == "__main__":
    sys.exit(main())
