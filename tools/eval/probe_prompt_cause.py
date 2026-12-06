# -*- coding: utf-8 -*-
"""Localise the です problem: which part of the prompt causes it?

Probe result that prompted this: with a minimal system prompt
("你是早濑优香。只说日语，一两句话，口语。") her endings were
    other 36.7% / yo 26.7% / ne 20% / kana 6.7% / da 6.7%
- i.e. no です at all, and much closer to her real distribution than anything the
full pipeline produced (です 41.6%).

So the polite register is not the model's default; something we put in the
prompt causes it. Candidates:
  A. the full persona prompt (core/persona.py)
  B. persona + retrieved context block
  C. the JSON output contract in the persona (schema examples)

This measures endings under each condition so we fix the actual cause instead of
guessing at the sampler.

ASCII-only source.
"""

import io
import json
import sys

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
sys.path.insert(0, REPO + r"\core")

from yuuka import rerank  # noqa: E402
from yuuka import brain as brain_mod  # noqa: E402
from yuuka import persona_bridge  # noqa: E402
from yuuka import context as ctx_mod  # noqa: E402

PROMPTS = [
    "\u4eca\u5929\u8fc7\u5f97\u600e\u4e48\u6837\uff1f",
    "\u4f60\u6700\u8fd1\u5728\u5fd9\u4ec0\u4e48\uff1f",
    "\u4f60\u5bf9\u6211\u7684\u5370\u8c61\u662f\u4ec0\u4e48\uff1f",
    "\u8bf4\u70b9\u4f60\u559c\u6b22\u7684\u4e1c\u897f\u5427\u3002",
    "\u4eca\u5929\u5de5\u4f5c\u7d2f\u5417\uff1f",
    "\u4f60\u5bf9\u672a\u6765\u6709\u4ec0\u4e48\u8ba1\u5212\uff1f",
    "\u6709\u4ec0\u4e48\u60f3\u5bf9\u6211\u8bf4\u7684\u5417\uff1f",
    "\u4f60\u559c\u6b22\u4ec0\u4e48\u98df\u7269\uff1f",
]

MINIMAL = ("\u4f60\u662f\u65e9\u702c\u30e6\u30a6\u30ab\u3002\u53ea\u8bf4\u65e5\u8bed\uff0c"
           "\u4e00\u4e24\u53e5\u8bdd\uff0c\u53e3\u8bed\u3002")


def complete(port, prompt, n_predict=160):
    payload = {
        "prompt": prompt,
        "n_predict": n_predict,
        "temperature": 0.5,
        "top_p": 0.8,
        "top_k": 20,
        "repeat_penalty": 1.15,
        "stream": False,
        "stop": [brain_mod.IM_END],
    }
    import urllib.request
    req = urllib.request.Request(
        "http://127.0.0.1:%d/completion" % port,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))["content"]


def ja_of(raw):
    """Pull the ja field out of the JSON line contract, or fall back to raw."""
    import re
    m = re.search(r'"ja"\s*:\s*"([^"]+)"', raw)
    return m.group(1) if m else raw.strip().split("\n")[0]


def endings(texts):
    c = {}
    for ja in texts:
        b = rerank.ending_bucket(ja)
        c[b] = c.get(b, 0) + 1
    n = sum(c.values()) or 1
    return {k: round(v / float(n), 2) for k, v in sorted(c.items(), key=lambda kv: -kv[1])}


def measure(port, system, label, use_ctx=False):
    texts = []
    for q in PROMPTS:
        sys_prompt = system
        if use_ctx:
            block = ctx_mod.build(q)
            if block:
                sys_prompt = system + "\n\n" + block
        p = brain_mod.build_prompt(sys_prompt, [], q)
        raw = complete(port, p)
        texts.append(ja_of(raw))
    print("%-28s %s" % (label, endings(texts)))
    print("%-28s mean len %.1f" % ("", sum(len(t) for t in texts) / len(texts)))
    for t in texts[:3]:
        print("      ", t[:56])
    return texts


def main():
    from yuuka.brain import Brain

    b = Brain()
    b.start()
    port = b.port
    try:
        full = persona_bridge.system_prompt()
        print("persona prompt length:", len(full))
        print()
        measure(port, MINIMAL, "A. minimal prompt")
        measure(port, full, "B. full persona")
        measure(port, full, "C. persona + context", use_ctx=True)
    finally:
        b.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
