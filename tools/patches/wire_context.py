# -*- coding: utf-8 -*-
"""One-off: wire the retrieval context into engine.py.

Written as a file rather than a `python -c` one-liner because the inserted code
itself contains triple-quoted docstrings, and shell-level quoting turned that
into a syntax error.

ASCII-only source.
"""

import io
import sys

P = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\engine.py"

HELPER = '''    def context_block(self, user_text):
        """Retrieved canon + style anchors for this turn (cached per query)."""
        if not self.use_context:
            return ""
        if user_text in self._ctx_cache:
            return self._ctx_cache[user_text]
        try:
            block = context.build(user_text)
        except Exception as exc:          # never break a turn over retrieval
            self.on_event("context_error", {"error": str(exc)})
            block = ""
        if len(self._ctx_cache) > 200:
            self._ctx_cache.clear()
        self._ctx_cache[user_text] = block
        return block

'''

ANCHOR = "    def _generate(self, system, user_text, arith_hits, user_for_model=None):"

TARGET = (
    "        name_note = checks.name_reminder(user_text)\n"
    "        if name_note:\n"
    "            user_for_model = user_text + \"\\n\\n\" + name_note"
)

INJECT = (
    "        name_note = checks.name_reminder(user_text)\n"
    "        if name_note:\n"
    "            user_for_model = user_text + \"\\n\\n\" + name_note\n"
    "\n"
    "        # 0c) Retrieved context: her own canon facts, the people mentioned,\n"
    "        #     past events, and real phrasing anchors. This is the layer that\n"
    "        #     fixes invented birthdays, wrong genders and canned openers at\n"
    "        #     the root instead of forbidding them in the prompt.\n"
    "        ctx = self.context_block(user_text)\n"
    "        if ctx:\n"
    "            system = system + \"\\n\\n\" + ctx\n"
    "            self.on_event(\"context\", {\"chars\": len(ctx)})"
)


def main():
    t = io.open(P, encoding="utf-8").read()
    changed = []

    if "from . import context" not in t:
        t = t.replace("from . import checks\n",
                      "from . import checks\nfrom . import context\n", 1)
        changed.append("import")

    old_sig = ("                 verbose=False, on_event=None, on_activity=None,\n"
               "                 inject_first_reply=None):")
    new_sig = ("                 verbose=False, on_event=None, on_activity=None,\n"
               "                 inject_first_reply=None, use_context=True):")
    if old_sig in t:
        t = t.replace(old_sig, new_sig, 1)
        changed.append("signature")

    old_attr = "        self.inject_first_reply = inject_first_reply\n"
    new_attr = (
        "        self.inject_first_reply = inject_first_reply\n"
        "        # Retrieved canon/memory context (see context.py). Switchable so the\n"
        "        # same 15-turn script can be run with and without it.\n"
        "        self.use_context = use_context\n"
        "        self._ctx_cache = {}      # query -> block\n"
    )
    if old_attr in t and "self.use_context" not in t:
        t = t.replace(old_attr, new_attr, 1)
        changed.append("attrs")

    if "def context_block" not in t:
        if ANCHOR in t:
            t = t.replace(ANCHOR, HELPER + ANCHOR, 1)
            changed.append("helper")

    n = t.count(TARGET)
    if n and "0c) Retrieved context" not in t:
        t = t.replace(TARGET, INJECT)
        changed.append("inject x%d" % n)

    io.open(P, "w", encoding="utf-8", newline="\n").write(t)
    print("changed:", changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
