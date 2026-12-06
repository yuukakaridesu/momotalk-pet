# -*- coding: utf-8 -*-
"""Yuuka Pet - output contract: parse one JSON object per sentence.

Design decisions, all of them measured rather than assumed
(see docs/spike/S3-本地大脑实测报告.md):

* NO grammar / JSON-schema constraint is used. The probe showed the contract is
  already met 92.5-100% of the time without one, and the research flagged three
  costs to adding one: silently-ignored response_format shapes, a measured
  "format tax" on prose quality, and shorter output. Prompt + tolerant parsing
  is the better trade here.

* Parsing must be TOLERANT. The model sometimes wraps output in ```json fences,
  sometimes emits prose before the first object, and sometimes truncates mid
  object when it hits the token ceiling. A strict json.loads() on the whole
  response would fail on all three.

* Enum values are NORMALISED, not rejected. The probe saw real out-of-enum
  values ('concerned', 'confused'). Dropping the whole sentence over an emotion
  label would throw away good Japanese, so unknown labels are mapped onto the
  nearest documented value and the substitution is reported.

ASCII-only source.
"""

import json
import re

# Canonical enums, mirrored from core/persona.py. Kept as literals so this
# module has no import-time dependency on the prompt builder.
EMOTIONS = ["neutral", "happy", "annoyed", "embarrassed",
            "worried", "stern", "surprised", "sleepy"]
MOTIONS = ["idle", "nod", "shake_head", "sigh", "tilt", "point",
           "cross_arms", "startle"]
GAZES = ["at_user", "away", "down"]

# Out-of-enum labels the probe actually produced, plus close cousins. Mapping
# beats rejection: the Japanese line is usually fine, only the label drifted.
EMOTION_ALIASES = {
    "concerned": "worried", "anxious": "worried", "uneasy": "worried",
    "confused": "surprised", "puzzled": "surprised", "shocked": "surprised",
    "angry": "annoyed", "irritated": "annoyed", "upset": "annoyed",
    "shy": "embarrassed", "flustered": "embarrassed", "blushing": "embarrassed",
    "pleased": "happy", "glad": "happy", "amused": "happy", "smug": "happy",
    "serious": "stern", "firm": "stern", "strict": "stern", "scolding": "stern",
    "tired": "sleepy", "drowsy": "sleepy", "sleepy": "sleepy",
    "calm": "neutral", "sigh": "worried",
}
MOTION_ALIASES = {
    "shake": "shake_head", "shaking_head": "shake_head", "deny": "shake_head",
    "agreement": "nod", "agree": "nod", "nodding": "nod",
    "sighing": "sigh", "exhale": "sigh",
    "head_tilt": "tilt", "confused": "tilt",
    "crossed_arms": "cross_arms", "fold_arms": "cross_arms",
    "surprised": "startle", "jump": "startle", "recoil": "startle",
    "pointing": "point", "gesture": "point",
}
GAZE_ALIASES = {
    "user": "at_user", "at_sensei": "at_user", "forward": "at_user",
    "looking_away": "away", "side": "away", "averted": "away",
    "looking_down": "down", "downcast": "down", "floor": "down",
}

KANA = re.compile("[\u3040-\u309f\u30a0-\u30ff]")
CJK_IDEOGRAPH = re.compile("[\u4e00-\u9fff]")
HAS_LATIN = re.compile("[A-Za-z]")
PAREN_JA = re.compile("[\\(（][^\\)）]{0,14}[\\)）]")
# Characters that are SIMPLIFIED-ONLY: they do not exist in Japanese, which
# uses either the traditional form or a different kanji/shape entirely.
#
# This set is deliberately conservative. An earlier version also contained
# 来/对/时/会/过/还/买/卖/给/没/很/开, which produced a FALSE POSITIVE on the
# real generated line "また遊びに来たら..." - 来 is a perfectly normal Japanese
# kanji. A tripwire that cries wolf on correct Japanese is worse than none, so
# only unambiguous simplified-only shapes are listed. Characters shared with
# Japanese (会 来 天 気 ...) must never appear here.
SIMPLIFIED_ONLY = set(
    "\u4eec"   # 们   (Japanese: none)
    "\u4e48"   # 么   (Japanese: none)
    "\u8fd9"   # 这   (Japanese: none)
    "\u90a3"   # 那   (Japanese: あの/その - kanji not used this way)
    "\u4ec0"   # 什   (Japanese: none)
    "\u4e86"   # 了   (Japanese: none)
    "\u5417"   # 吗   (Japanese: none)
    "\u5427"   # 吧   (Japanese: none)
    "\u8bf4"   # 说   (Japanese: 説)
    "\u8bf7"   # 请   (Japanese: 請)
    "\u73b0"   # 现   (Japanese: 現)
    "\u8ba9"   # 让   (Japanese: 譲)
    "\u8fc7"   # 过   (Japanese: 過)
    "\u8fd8"   # 还   (Japanese: 還)
    "\u5bf9"   # 对   (Japanese: 対)
    "\u65f6"   # 时   (Japanese: 時)
)


class Line(object):
    """One validated sentence of Yuuka's reply."""

    __slots__ = ("ja", "zh", "emotion", "motion", "gaze",
                 "memory_write", "recall_used", "notes")

    def __init__(self, ja, zh, emotion, motion, gaze,
                 memory_write=None, recall_used=None, notes=None):
        self.ja = ja
        self.zh = zh
        self.emotion = emotion
        self.motion = motion
        self.gaze = gaze
        self.memory_write = memory_write or []
        self.recall_used = recall_used or []
        self.notes = notes or []

    def as_dict(self):
        return {"ja": self.ja, "zh": self.zh, "emotion": self.emotion,
                "motion": self.motion, "gaze": self.gaze,
                "memory_write": self.memory_write,
                "recall_used": self.recall_used}

    def __repr__(self):
        return "Line(%r, %r, %s/%s/%s%s)" % (
            self.ja, self.zh, self.emotion, self.motion, self.gaze,
            (" notes=%s" % self.notes) if self.notes else "")


def extract_objects(text):
    """Find every balanced {...} object in the text.

    Returns (objects, unparseable_snippets). Tolerates ``` fences, leading
    prose, trailing comments, and a truncated final object.
    """
    if not text:
        return [], []
    body = text
    fenced = re.findall(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        body = "\n".join(fenced)

    objs, bad = [], []
    depth, start, in_str, esc = 0, None, False, False
    for i, ch in enumerate(body):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    raw = body[start:i + 1]
                    try:
                        objs.append(json.loads(raw))
                    except Exception as exc:
                        bad.append((raw[:200], str(exc)[:140]))
                    start = None
    # a dangling object means the reply was cut off by max_tokens
    if depth > 0 and start is not None:
        bad.append((body[start:start + 200], "truncated (unbalanced braces)"))
    return objs, bad


def _norm(value, allowed, aliases, field, notes):
    if value is None:
        notes.append("missing %s -> default" % field)
        return allowed[0]
    v = str(value).strip().lower().replace(" ", "_").replace("-", "_")
    if v in allowed:
        return v
    if v in aliases:
        mapped = aliases[v]
        notes.append("%s %r -> %r" % (field, value, mapped))
        return mapped
    # try a substring match, e.g. 'very_annoyed' -> 'annoyed'
    for a in allowed:
        if a in v:
            notes.append("%s %r -> %r (substring)" % (field, value, a))
            return a
    notes.append("%s %r not in enum -> %r (fallback)" % (field, value, allowed[0]))
    return allowed[0]


def validate_object(obj, index=0):
    """Turn a raw dict into a Line, or raise ValueError if it is unusable."""
    if not isinstance(obj, dict):
        raise ValueError("object %d is not a dict" % index)
    ja = obj.get("ja") or obj.get("jp") or obj.get("japanese") or ""
    zh = obj.get("zh") or obj.get("cn") or obj.get("chinese") or ""
    if not isinstance(ja, str) or not isinstance(zh, str):
        raise ValueError("object %d: ja/zh must be strings" % index)
    ja, zh = ja.strip(), zh.strip()
    if not ja:
        raise ValueError("object %d: empty ja" % index)

    notes = []
    if not KANA.search(ja):
        notes.append("ja contains no kana (suspicious for Japanese)")
    leaked = sorted(set(ch for ch in ja if ch in SIMPLIFIED_ONLY))
    if leaked:
        notes.append("ja contains simplified-Chinese-only char(s): %s" % "".join(leaked))
    if PAREN_JA.search(ja):
        notes.append("ja contains a parenthetical (TTS would read it aloud)")
    if not zh:
        notes.append("empty zh subtitle")
    elif not CJK_IDEOGRAPH.search(zh):
        notes.append("zh has no Chinese characters")

    emotion = _norm(obj.get("emotion"), EMOTIONS, EMOTION_ALIASES, "emotion", notes)
    motion = _norm(obj.get("motion"), MOTIONS, MOTION_ALIASES, "motion", notes)
    gaze = _norm(obj.get("gaze"), GAZES, GAZE_ALIASES, "gaze", notes)

    mw = obj.get("memory_write")
    ru = obj.get("recall_used")
    return Line(ja, zh, emotion, motion, gaze,
                memory_write=mw if isinstance(mw, list) else [],
                recall_used=ru if isinstance(ru, list) else [],
                notes=notes)


def parse_reply(text):
    """Parse a full model reply.

    Returns (lines, report) where report records everything that went wrong so
    the caller can log it instead of silently swallowing a contract failure.
    """
    objs, bad = extract_objects(text)
    lines, rejected = [], []
    for i, o in enumerate(objs):
        try:
            lines.append(validate_object(o, i))
        except ValueError as exc:
            rejected.append(str(exc))
    report = {
        "objects_found": len(objs),
        "lines_ok": len(lines),
        "unparseable_json": bad,
        "rejected": rejected,
        "notes": [n for ln in lines for n in ln.notes],
    }
    return lines, report


def check_drift(line):
    """Cheap ja<->zh consistency check (docs/03 section 4.1(b)).

    Full semantic checking needs a second model; this catches the failure that
    is both common and mechanically detectable: a number or a proper noun
    present in the Japanese but absent from the Chinese subtitle, which is the
    signature of the two drifting apart.
    """
    problems = []

    def digits(s):
        return {d.replace(",", "") for d in re.findall(r"\d[\d,]*", s)}

    dj, dz = digits(line.ja), digits(line.zh)
    if dj:
        missing = dj - dz
        # the Chinese side may render magnitudes as ??/?? instead of digits
        real_missing = {m for m in missing if m.isdigit() and int(m) < 10000}
        if real_missing:
            problems.append("number(s) %s in ja but not in zh"
                            % sorted(real_missing))

    NAMES = {
        "\u5148\u751f": ["\u8001\u5e08", "\u8001\u5e2b"],
        "\u30ce\u30a2": ["\u8bfa\u4e9a", "\u8afe\u4e9e"],
        "\u30b3\u30e6\u30ad": ["\u5c0f\u96ea"],
        "\u30ea\u30aa": ["\u8389\u592e", "\u91cc\u5965"],
        "\u30a2\u30ea\u30b9": ["\u7231\u4e3d\u4e1d", "\u611b\u9e97\u7d72"],
    }
    for jp, forms in NAMES.items():
        if jp in line.ja and not any(f in line.zh for f in forms):
            problems.append("ja mentions %s but zh has none of %s" % (jp, forms))
    return problems
