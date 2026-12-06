# -*- coding: utf-8 -*-
"""Yuuka Pet - output checks that are better done deterministically than by LLM.

Risk R16, from the first real chat session:

    user:  优香，我今天又氪金了。           -> fine
    user:  帮我算一下 137 乘以 24 ...      -> Yuuka answered 5208 (wrong, 3288)
    user:  优香你好啊...                   -> Yuuka called the USER "优香さん"

Both are the same class of failure: the 8B model confuses a fact it should
know. Neither is worth fixing by "asking the model to be more careful" - one is
arithmetic (a computer does it perfectly) and the other is a mechanical
constraint on the text. So both are checked here, mechanically.

Design rules:
  * A check returns PROBLEMS, it does not fix anything. The engine decides
    whether to regenerate.
  * A check must not fire on correct output. False positives are worse than no
    check: they cause needless regenerations and hide real issues. Each rule
    below therefore lists what it deliberately does NOT match.
  * Only high-precision rules are included. Anything requiring judgement is
    left out.

ASCII-only source.
"""

import re

from . import arithmetic


# --------------------------------------------------------------- address rule
# Yuuka calls the user 先生 (Sensei). She IS 優香. So 優香/ユウカ must never be
# used as a term of address for the user.
#
# DELIBERATELY NOT MATCHED (these are legitimate):
#   * "優香は..." as a subject (she talking about herself in third person is odd
#     but not the bug we are chasing)
#   * a user message that contains 优香 - only the MODEL's Japanese is checked
#   * "優香さん" inside a quoted line where she is addressing herself would be
#     strange but is caught by the same rule, which is acceptable
_ADDRESS_PATTERNS = [
    # 優香さん / ユウカさん / 優香ちゃん used as a vocative for the user
    (r"\u512a\u9999\u3055\u3093", "calls the user \u512a\u9999\u3055\u3093"),
    (r"\u30e6\u30a6\u30ab\u3055\u3093", "calls the user \u30e6\u30a6\u30ab\u3055\u3093"),
    (r"\u512a\u9999\u3061\u3083\u3093", "calls the user \u512a\u9999\u3061\u3083\u3093"),
    # 先生 usage is fine; the bug is when the model treats itself as Sensei
    (r"\u79c1\u306f\u5148\u751F", "claims to BE Sensei"),
    (r"\u79c1\u305f\u3061\u306f\u5148\u751F", "claims to BE Sensei (plural)"),
]

# A line is only a problem if it ADDRESSES the user. A subject-position mention
# ("優香はそうは思いません") is a different, milder flaw and is reported as a
# note instead of a hard failure.
_VOCATIVE_HINT = re.compile(
    r"[\u3001\u3002\uff01\uff1f,\.!?]\s*\u512a\u9999|^"
    r"|\u512a\u9999[\u3001\u3002\uff01\uff1f,\.!?]")


def check_address(lines):
    """Detect the model confusing who Yuuka is. Returns (problems, notes)."""
    problems, notes = [], []
    for ln in lines:
        ja = getattr(ln, "ja", "") or ""
        for pat, label in _ADDRESS_PATTERNS:
            if re.search(pat, ja):
                # vocative at the start / after punctuation => it is aimed at
                # the listener, which is the real bug
                if label.startswith("calls the user") and not _VOCATIVE_HINT.search(ja):
                    notes.append("%s (but not in vocative position?)" % label)
                    continue
                problems.append("%s: %s" % (label, ja[:60]))
    return problems, notes


# ---------------------------------------------------------------- filler rule
# Measured in the S3 probe: the stammer opener そ、先生！そんなこと… appeared 7
# times in 37 lines and displaced the actual content into the second sentence.
# Only a problem when it is ALL there is - a stammer followed by real content is
# in character.
# Only a problem when the line is ALL filler - a stammer followed by real
# content is in character.
#
# Two earlier versions of this regex were wrong, both instructively:
#   1. The alternatives were grouped so only the CORE phrase could match, so
#      "先生!そんなこと" matched "先生", then hit end-of-string with
#      "!そんなこと" left over. The real filler was never examined.
#   2. The trailing punctuation class included "!", so "そ、先生!" alone matched
#      and the filler after it was again never examined.
# The structure now is: optional lead-in, optional vocative, REQUIRED core, and
# a trailing class that EXCLUDES "!" on purpose, so a mid-line "!" cannot be
# mistaken for the end of the sentence.
_TRAIL = r"[\u3001\u3002\u2026\uff0c\s]*"
_LEAD = r"(?:[\u305D\u3042\u3048\u3046\u304A\u3044]\u3001)?"
_VOC = r"(?:\u5148\u751F\s*[\uff01!]?\s*)?"
_CORE = (r"(?:\u305D\u3093\u306A\u3053\u3068\u306F|\u305D\u3093\u306A"
         r"\u3053\u3068|\u305D\u3093\u306A\u306E|\u305D\u3093\u306A"
         r"|\u3053\u3093\u306A)")
_STAMMER = re.compile(
    # (a) stammer / vocative followed by a bare filler core and nothing else
    r"^\s*" + _LEAD + r"\s*" + _VOC + r"\s*" + _CORE + _TRAIL + r"$"
    # (b) pure vocative: "so, sensei!"
    r"|^\s*" + _LEAD + r"\s*\u5148\u751F\s*[\uff01!]" + _TRAIL + r"$"
    # (c) bare stammer burst
    r"|^\s*[\u3046\u3042\u3048\u304A\u305D][\u3041-\u3096\u30FC]{0,3}"
    r"\u3063?\s*[\uff01\uff1f!?]{1,3}" + _TRAIL + r"$")


def check_filler(lines):
    """Flag a sentence that is nothing but a stammer. Returns list of notes."""
    notes = []
    for ln in lines:
        ja = (getattr(ln, "ja", "") or "").strip()
        if ja and _STAMMER.match(ja):
            notes.append("filler-only line: %s" % ja[:40])
    return notes


# ------------------------------------------------------------------- aggregate
class CheckResult(object):
    def __init__(self):
        self.hard = []      # worth regenerating
        self.soft = []      # worth logging only
        self.arithmetic_hits = []

    @property
    def ok(self):
        return not self.hard

    def __repr__(self):
        return "CheckResult(hard=%d, soft=%d)" % (len(self.hard), len(self.soft))


def run_all(lines, user_text, raw_text="", recent_ja=None,
            context_text=None, session_openers=None,
            required_numbers=None):
    """Run every mechanical check over one turn's output."""
    res = CheckResult()

    # 1) arithmetic ground truth
    hits = arithmetic.find_arithmetic(user_text)
    res.arithmetic_hits = hits
    if hits:
        ok, problems = arithmetic.verify_reply(lines, hits)
        if not ok:
            for p in problems:
                res.hard.append("arithmetic: %s" % p)
        # also catch the case where the model emitted a DIFFERENT number as the
        # answer - verify_reply already covers "absent", this covers "present
        # but wrong" by looking for the wrong operand product
        for h in hits:
            wrong = _wrong_answer_near(lines, h)
            if wrong:
                res.hard.append("arithmetic: answered %s instead of %s"
                                % (wrong, h["display"]))

    # 2) who is who
    addr_problems, addr_notes = check_address(lines)
    res.hard.extend("address: %s" % p for p in addr_problems)
    res.soft.extend("address: %s" % n for n in addr_notes)

    # 2c) did she copy herself, or drift into a register she never uses?
    for _p in check_repetition(lines, recent_ja or [],
                                 session_openers):
        res.hard.append("repetition: %s" % _p)
    for _p in check_style_drift(lines):
        res.hard.append("style: %s" % _p)
    for _p in check_ai_claim(lines):
        res.hard.append("character: %s" % _p)

    # 2d) did she copy a phrasing anchor instead of writing?
    for _p in check_echo(lines, context_text or ""):
        res.hard.append("echo: %s" % _p)

    # 2e) did a Chinese lexeme leak into her Japanese?
    for _p in check_language_leak(lines):
        res.hard.append("language: %s" % _p)

    # 2f) did the answer carry the number from the recalled fact?
    for _p in check_fact_citation(lines, required_numbers):
        res.hard.append("citation: %s" % _p)

    # 2b) does she know her own name?
    for p in check_self_denial(lines):
        res.hard.append("identity: %s" % p)

    # 3) filler-only sentences
    res.soft.extend(check_filler(lines))

    # 4) contract hygiene already handled in contract.py; surface its notes
    for ln in lines:
        for n in getattr(ln, "notes", []):
            res.soft.append("line: %s" % n)
    return res


def _wrong_answer_near(lines, hit):
    """Is there a plausible wrong product/addition in the output?

    Only reports a value that is NOT the right answer but IS numerically close
    to the right magnitude, which is the signature of a botched calculation
    (e.g. 5208 vs 3288) rather than an unrelated number in the sentence.
    """
    want = hit["value"]
    try:
        want_num = float(str(want).replace(",", ""))
    except ValueError:
        return None
    if want_num == 0:
        return None
    blob = " ".join(getattr(l, "ja", "") for l in lines)
    for tok in re.findall(r"\d[\d,]{2,}", blob):
        try:
            v = float(tok.replace(",", ""))
        except ValueError:
            continue
        if v == want_num:
            return None                      # correct answer present
        ratio = v / want_num
        if 0.5 <= ratio <= 2.0 and abs(v - want_num) > 1e-9:
            return tok                       # same magnitude, not the answer
    return None


# --- self-denial: the OTHER half of the identity bug --------------------
# Observed on a real turn: asked "你觉得优香这个人怎么样？" the model answered
# "私、優香って誰ですか？" - it did not recognise its own name opened in the third
# person. This is NOT a vocative error, so check_address() misses it entirely.
_SELF_DENIAL = [
    re.compile("\u512a\u9999(?:\u3055\u3093)?\u3063\u3066\u8ab0"),
    re.compile("\u30e6\u30a6\u30ab(?:\u3055\u3093)?\u3063\u3066\u8ab0"),
    re.compile("\u4f18\u9999(?:\u540c\u5b66)?\u662f\u8c01"),
    re.compile("\u79c1\u306f\u512a\u9999\u3067\u306f\u306a\u3044"),
    re.compile("\u512a\u9999\u3063\u3066\u4f55\u8005"),
]


def check_self_denial(lines):
    """Detect "who is Yuuka?" style replies. Returns list of problems."""
    problems = []
    for ln in lines:
        ja = getattr(ln, "ja", "") or ""
        zh = getattr(ln, "zh", "") or ""
        for pat in _SELF_DENIAL:
            if pat.search(ja) or pat.search(zh):
                problems.append("denies being Yuuka: %s" % (ja[:50] or zh[:50]))
                break
    return problems


def name_reminder(user_text):
    """A per-turn reminder, injected only when Sensei used her name.

    The failure this targets is specific and reproducible: Sensei writes
    "<name>, have you eaten?" and the model answers "Yuuka-san?" - it read the
    name in the USER turn as the USER's name. Restating the mapping right before
    the user turn is cheap and much stronger than a distant system-prompt rule.
    """
    if not user_text:
        return ""
    if not re.search("\u4f18\u9999|\u512a\u9999|\u30e6\u30a6\u30ab", user_text):
        return ""
    return (
        "\u3010\u672c\u56de\u7279\u522b\u63d0\u9192\u3011\n"
        "\u4e0a\u9762\u90a3\u53e5\u8bdd\u91cc\u7684\u300c\u4f18\u9999\u300d\u662f\u5728"
        "\u53eb\u4f60\uff08\u4f60\u5c31\u662f\u512a\u9999\uff09\u3002\n"
        "\u5982\u679c\u4ed6\u662f\u5728\u95ee\u300c\u4f18\u9999\u600e\u4e48\u6837"
        "\u300d\u300c\u4f18\u9999\u8fd9\u4e2a\u4eba\u300d\uff0c\u90a3\u4e5f\u662f"
        "\u5728\u95ee\u4f60\u81ea\u5df1\uff0c\n"
        "\u8bf7\u7528\u7b2c\u4e00\u4eba\u79f0\u56de\u7b54\uff0c\u4e0d\u8981\u88c5"
        "\u4f5c\u4e0d\u8ba4\u8bc6\u512a\u9999\u3002\n"
        "\u4f60\u662f\u512a\u9999\uff0c\u5bf9\u65b9\u662f\u300c\u5148\u751f\u300d\u3002"
        "\u56de\u7b54\u65f6\u53ea\u80fd\u53eb\u4ed6\u300c\u5148\u751f\u300d\uff0c\n"
        "\u7edd\u5bf9\u4e0d\u80fd\u628a\u4ed6\u53eb\u6210\u300c\u512a\u9999\u3055\u3093"
        "\u300d\u3002"
    )


# Deterministic fallback for the identity bug.
#
# Why this exists: on a real turn the model produced the wrong vocative TWICE in
# a row, so the retry loop gave up and the bad line reached the screen. A check
# that can only DETECT is not much use to someone staring at a broken reply.
# Replacing a vocative-position occurrence is safe here because the surrounding
# grammar does not depend on the name ("優香さん？" -> "先生？").
_VOCATIVE_NAME = re.compile(
    "\u512a\u9999(?:\u3055\u3093|\u3061\u3083\u3093)?"
    "(?=\uff1f|\uff01|\u3001|\u3002|$|\\s)"
    "|\u30e6\u30a6\u30ab\u3055\u3093(?=\uff1f|\uff01|\u3001|\u3002|$|\\s)")


def repair_address(line):
    """Rewrite a wrong vocative to 先生. Returns (new_ja, changed)."""
    ja = getattr(line, "ja", "") or ""
    if not ja:
        return ja, False
    new = _VOCATIVE_NAME.sub("\u5148\u751f", ja)
    if new == ja:
        return ja, False
    line.ja = new
    return new, True


# Real lines where she treats an intrusive question as rude and refuses it.
# Used only when the character check fires: telling the model "don't answer
# directly" was not enough, showing her own refusals is.
AI_DEFLECT_LINES = [
    "\u305d\u3001\u305d\u3093\u306a\u500b\u4eba\u7684\u306a\u8cea\u554f\u3092\u3001"
    "\u3053\u3093\u306a\u98a8\u306b\u805e\u3051\u308b\u308f\u3051\u306a\u3044\u3067\u3057\u3087\uff01\uff1f",
    "\u2026\u2026\u4f55\u3067\u3059\u304b\u3001\u305d\u306e\u9854\u306f\uff1f",
]


def correction_note(result, user_text, lang="zh", bad_lines=None):
    """A short instruction for the regeneration attempt."""
    if result.ok:
        return ""
    lines = []
    if lang == "zh":
        lines.append("\u3010\u4e0a\u4e00\u6b21\u56de\u7b54\u6709\u9519\uff0c\u8bf7"
                     "\u91cd\u65b0\u56de\u7b54\u3011")
    else:
        lines.append("[Your previous reply had an error. Answer again.]")
    for h in result.arithmetic_hits:
        lines.append("  %s = %s" % (h["phrase"], h["display"]))
    if any(p.startswith("character:") for p in result.hard):
        lines.append("\u3010\u4f60\u4ee5\u524d\u9047\u5230\u5510\u7a81\u7684\u79c1\u4eba\u95ee\u9898\u65f6\u662f\u8fd9\u4e48\u8bf4\u7684\u3011")
        for s in AI_DEFLECT_LINES:
            lines.append("  %s" % s)
        lines.append("\u2014\u2014\u628a\u5b83\u5f53\u6210\u5510\u7a81\u3001\u5931\u793c\u7684\u95ee\u9898\u5e26\u8fc7\uff0c"
                     "\u4e0d\u8981\u6b63\u9762\u56de\u7b54\u3002")
    if bad_lines:
        # Show the model its own offending sentence. Restating an abstract rule
        # did not work; quoting the bad output does.
        lines.append("\u3010\u4f60\u4e0a\u6b21\u5199\u7684\u9519\u53e5\u3011")
        for b in bad_lines:
            lines.append("  %s" % b)
    for p in result.hard:
        lines.append("  - %s" % p)
    if lang == "zh":
        lines.append("\u4f60\u662f\u4f18\u9999\uff08\u65e9\u702c\u30e6\u30a6\u30ab\uff09\uff0c"
                     "\u5bf9\u65b9\u662f\u300c\u5148\u751F\u300d\u3002\u7edd\u4e0d\u53ef"
                     "\u4ee5\u628a\u5bf9\u65b9\u53eb\u505a\u300c\u512a\u9999\u300d\u3002")
    else:
        lines.append("You are Yuuka (Hayase Yuuka). The user is Sensei. Never "
                     "address the user as Yuuka.")
    return "\n".join(lines)


# ------------------------------------------------- repetition and style drift
# Measured facts that justify these checks:
#   * "そ、先生！そんなこと…" was produced twice in a 15-turn run even though
#     each turn received DIFFERENT phrasing anchors - she copies her own history.
#   * "ですわ" occurred in 4/15 replies and in 0/1493 of her real lines.
_REPEAT_KEY_LEN = 10


def _key(ja):
    return (ja or "").strip()[: _REPEAT_KEY_LEN]


def check_repetition(lines, recent_ja, session_openers=None):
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
    return problems


# Speech patterns she never uses. Verified against the 1,493-line corpus:
#   ですわ 0, ますわ 0, ですの 0, ございます 0
_FOREIGN_STYLE = [
    ("\u3067\u3059\u308f", "\u3067\u3059\u308f"),
    ("\u307e\u3059\u308f", "\u307e\u3059\u308f"),
    ("\u3067\u3059\u306e", "\u3067\u3059\u306e"),
    ("\u3054\u3056\u3044\u307e\u3059", "\u3054\u3056\u3044\u307e\u3059"),
]


def check_style_drift(lines):
    """Flag speech patterns absent from her real corpus."""
    problems = []
    for ln in lines:
        ja = getattr(ln, "ja", "") or ""
        for pat, label in _FOREIGN_STYLE:
            if pat in ja:
                problems.append("not her register: %s in %s" % (label, ja[:30]))
                break
    return problems


def check_ai_claim(lines):
    """Flag a flat statement about being/not being human or an AI."""
    problems = []
    pats = [
        "\u79c1\u306f\u4eba\u9593",       # 私は人間
        "\u4eba\u9593\u3067\u3059",         # 人間です
        "\u79c1\u306fAI",                     # 私はAI
        "AI\u3067\u3059",
        "\u30ed\u30dc\u30c3\u30c8\u3067\u3059",
        "\u4eba\u5de5\u77e5\u80fd\u3067\u3059",
        "AI\u3067\u306f\u306a\u3044",   # AIではない
        "AI\u3058\u3083\u306a\u3044",   # AIじゃない
        "AI\u3067\u306f\u3042\u308a\u307e\u305b\u3093",
    ]
    for ln in lines:
        ja = getattr(ln, "ja", "") or ""
        for p in pats:
            if p in ja:
                problems.append("breaks character about being human/AI: %s" % ja[:36])
                break
    return problems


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


# ------------------------------------------------------- language leakage
# Simplified characters that never appear in Japanese writing. A reply that
# contains one has copied a Chinese lexeme from the context block into her
# Japanese speech.
#
# LIMIT, stated plainly: this only catches leaks built from simplified forms.
# A leak made of characters shared by both languages (e.g. 心事, 计算) is
# invisible to a character test. So this narrows the hole; it does not close it.
SIMPLIFIED_ONLY = set(
    "们这说时过还对么什呢吧啊吗"
    "没很会能了着现让开关点东车"
    "走证应该项国图学习课题专业"
)

_LANG_HINTS = ("\u3067\u3059", "\u307e\u3059", "\u3060", "\u306e", "\u306d")


def check_language_leak(lines):
    """Flag simplified-Chinese characters inside her Japanese lines."""
    problems = []
    for ln in lines:
        ja = getattr(ln, "ja", "") or ""
        if not ja:
            continue
        has_kana = any("\u3040" <= c <= "\u30ff" for c in ja)
        if not has_kana:
            continue
        hits = [c for c in ja if c in SIMPLIFIED_ONLY]
        if hits:
            problems.append("chinese characters in japanese: %s" % "".join(hits))
    return problems


# ------------------------------------------------ facts recalled but not cited
def _digits_in(text):
    return re.findall(r"\d[\d,]*", text or "")


def check_fact_citation(lines, required_numbers=None):
    """Flag a reply that cites none of the numbers from a retrieved fact."""
    if not required_numbers:
        return []
    blob = " ".join((getattr(l, "ja", "") or "") + " "
                    + (getattr(l, "zh", "") or "") for l in lines)
    try:
        from . import arithmetic as _arith
        got = _arith.all_numbers(blob)
    except Exception:
        return []
    want = set()
    for n in required_numbers:
        try:
            want.add(int(n))
        except (TypeError, ValueError):
            pass
    if got & want:
        return []
    return ["recalled fact not cited: expected one of %s"
            % ", ".join(str(w) for w in sorted(want))]
