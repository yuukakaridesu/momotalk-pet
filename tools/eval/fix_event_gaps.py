# -*- coding: utf-8 -*-
"""Three root-cause fixes found by reading the event failures.

1. STYLE ANCHORS LEAKED A FACT. Asked "那幅画到底值多少钱？" she answered
   「値段は……1万円！？」 - which is a real Yuuka line, but it came from the
   "tone reference" block, not from canon. The painting is a fake worth nothing.
   Anchors are supposed to carry register, not information, so numeric anchors
   (digits, currency, dates) are now excluded: they can supply a wrong number
   that looks completely in character.

2. EVENT FACTS WERE A WALL OF TEXT. Six facts were joined with "；" into one
   200-character paragraph. The kiss-club fact was present in the context and
   she still got it wrong. One fact per line, so each is separately legible.

3. THIN EVENT DATA. bond2 and bond5 carried vague summary lines with none of the
   words a question would use (画 / 赝品 / 估值 / 扑克脸 / 表情), so BM25 never
   retrieved them. Facts are rewritten to contain the vocabulary the questions
   actually use.

ASCII-only source.
"""

import io
import json
import sys

CONTEXT = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\context.py"
RETRIEVAL = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\retrieval.py"
CANON_SRC = r"D:\BigFatFishWorkspace\yuuka-pet\tools\jp\build_canon.py"


def patch_context_events():
    t = io.open(CONTEXT, encoding="utf-8").read()
    old = ('            lines.append("- %s\\uff1a%s" % (rec.get("title", ""),\n'
           '                                           "\\uff1b".join(facts[:6])))')
    new = ('            # One fact per line. Joined into a single paragraph, a\n'
           '            # specific clause (e.g. the kiss-club misunderstanding) was\n'
           '            # present yet unusable - she answered it wrongly.\n'
           '            lines.append("- %s" % rec.get("title", ""))\n'
           '            for f in facts[:6]:\n'
           '                lines.append("    \\u00b7 %s" % f)')
    if old in t:
        t = t.replace(old, new, 1)
        io.open(CONTEXT, "w", encoding="utf-8", newline="\n").write(t)
        print("context: event facts now one per line")
    else:
        print("context: anchor not found")


def patch_anchor_filter():
    t = io.open(RETRIEVAL, encoding="utf-8").read()
    old = ('        strong = [h for h in hits if h[1] > 0 and len(h[0].get("ja", "")) >= 8]')
    new = ('        # Anchors must carry register, not information. A numeric anchor\n'
           '        # ("値段は……1万円！？") got copied as if it were a canon fact, so\n'
           '        # lines containing digits/currency are excluded from this block.\n'
           '        def _safe(rec):\n'
           '            ja = rec.get("ja", "") or ""\n'
           '            if any(ch.isdigit() for ch in ja):\n'
           '                return False\n'
           '            return len(ja) >= 8\n'
           '\n'
           '        strong = [h for h in hits if h[1] > 0 and _safe(h[0])]')
    assert old in t, "anchor filter anchor missing"
    t = t.replace(old, new, 1)

    old2 = ('        weak = [h for h in hits if h[1] > 0 and len(h[0].get("ja", "")) < 8]')
    new2 = ('        weak = [h for h in hits if h[1] > 0\n'
            '                and len(h[0].get("ja", "")) < 8\n'
            '                and not any(c.isdigit() for c in h[0].get("ja", ""))]')
    if old2 in t:
        t = t.replace(old2, new2, 1)
    io.open(RETRIEVAL, "w", encoding="utf-8", newline="\n").write(t)
    print("retrieval: numeric anchors excluded")


def patch_events():
    t = io.open(CANON_SRC, encoding="utf-8").read()
    # bond2: give it the vocabulary the questions use
    old2 = ('"facts": ["\\u4f18\\u9999\\u4f1a\\u4e3a\\u65e0\\u5f62\\u8d44\\u4ea7'
            '\\uff08\\u827a\\u672f\\uff09\\u4f30\\u503c\\u5934\\u75bc", '
            '"\\u5979\\u5bf9\\u201c\\u65e0\\u6cd5\\u7528\\u516c\\u5f0f\\u4f30\\u4ef7'
            '\\u7684\\u4e1c\\u897f\\u201d\\u4f1a\\u4e0d\\u5b89"],')
    new2 = ('"facts": ["\\u4f18\\u9999\\u6536\\u5230\\u4e00\\u5e45\\u753b\\uff0c'
            '\\u662f\\u67d0\\u4e2a\\u6b20\\u503a\\u4f01\\u4e1a\\u5bb6\\u62b5\\u503a'
            '\\u7684\\u62b5\\u62bc\\u7269", '
            '"\\u90a3\\u662f\\u4e00\\u5e45\\u770b\\u4e0d\\u61c2\\u7684\\u62bd\\u8c61'
            '\\u753b\\uff0c\\u5979\\u60f3\\u4f30\\u503c\\u5374\\u65e0\\u4ece\\u4e0b'
            '\\u624b", '
            '"\\u8001\\u5e08\\u4e00\\u53e5\\u65e0\\u5fc3\\u7684\\u8bdd\\u63ed\\u7a7f'
            '\\u4e86\\uff1a\\u90a3\\u5e45\\u753b\\u662f\\u8d05\\u54c1", '
            '"\\u6240\\u4ee5\\u90a3\\u5e45\\u753b\\u4e0d\\u503c\\u94b1\\uff0c'
            '\\u4e0d\\u8981\\u4e3a\\u5b83\\u62a5\\u4ef7"],')
    n = 0
    if old2 in t:
        t = t.replace(old2, new2, 1)
        n += 1
    # bond5: poker face vocabulary
    old5 = ('"facts": ["\\u5979\\u5728\\u610f\\u81ea\\u5df1\\u85cf\\u4e0d\\u4f4f'
            '\\u60c5\\u7eea", "\\u201c\\u6251\\u514b\\u8138\\u201d\\u662f\\u5979'
            '\\u7684\\u6267\\u5ff5"],')
    new5 = ('"facts": ["\\u5979\\u4e00\\u76f4\\u5728\\u7ec3\\u201c\\u6251\\u514b'
            '\\u8138\\u201d\\uff0c\\u60f3\\u85cf\\u4f4f\\u81ea\\u5df1\\u7684\\u8868'
            '\\u60c5", '
            '"\\u4f46\\u60c5\\u7eea\\u4e00\\u6fc0\\u52a8\\u5c31\\u4f1a\\u7834\\u529f'
            '\\uff0c\\u5fc3\\u4e8b\\u5168\\u5199\\u5728\\u8138\\u4e0a", '
            '"\\u5979\\u5f88\\u5728\\u610f\\u201c\\u88ab\\u770b\\u7a7f\\u201d'
            '\\u8fd9\\u4ef6\\u4e8b"],')
    if old5 in t:
        t = t.replace(old5, new5, 1)
        n += 1
    io.open(CANON_SRC, "w", encoding="utf-8", newline="\n").write(t)
    print("events: enriched %d entries" % n)


if __name__ == "__main__":
    patch_context_events()
    patch_anchor_filter()
    patch_events()
    sys.exit(0)
