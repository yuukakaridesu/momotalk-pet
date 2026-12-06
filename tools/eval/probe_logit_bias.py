# -*- coding: utf-8 -*-
"""Probe: does logit_bias actually move sentence-final です/ます?

First version was invalid: it sent bare ChatML without the `<think>\\n\\n</think>\\n\\n`
prefill, so every output was a reasoning block and the endings were meaningless.
This version uses the real `brain.build_prompt`, so the samples are actual replies.

If the mechanism works we build on it; if the distribution does not move, we stop
before wiring anything into the runtime.

ASCII-only source.
"""

import io
import json
import sys
import urllib.request

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
sys.path.insert(0, REPO + r"\core")

from yuuka import rerank  # noqa: E402
from yuuka import brain as brain_mod  # noqa: E402

PROMPTS = [
    "\u4eca\u5929\u8fc7\u5f97\u600e\u4e48\u6837\uff1f",
    "\u4f60\u6700\u8fd1\u5728\u5fd9\u4ec0\u4e48\uff1f",
    "\u4f60\u5bf9\u6211\u7684\u5370\u8c61\u662f\u4ec0\u4e48\uff1f",
    "\u8bf4\u70b9\u4f60\u559c\u6b22\u7684\u4e1c\u897f\u5427\u3002",
    "\u4eca\u5929\u5de5\u4f5c\u7d2f\u5417\uff1f",
    "\u4f60\u5bf9\u672a\u6765\u6709\u4ec0\u4e48\u8ba1\u5212\uff1f",
    "\u6709\u4ec0\u4e48\u60f3\u5bf9\u6211\u8bf4\u7684\u5417\uff1f",
    "\u4f60\u559c\u6b22\u4ec0\u4e48\u98df\u7269\uff1f",
    "\u4f60\u89c9\u5f97\u6211\u4eca\u5929\u8868\u73b0\u600e\u4e48\u6837\uff1f",
    "\u5468\u672b\u6709\u4ec0\u4e48\u6253\u7b97\uff1f",
]

SYSTEM = ("\u4f60\u662f\u65e9\u702c\u30e6\u30a6\u30ab\u3002\u53ea\u8bf4\u65e5\u8bed\uff0c"
          "\u4e00\u4e24\u53e5\u8bdd\uff0c\u53e3\u8bed\u3002")


def tokenize(port, text):
    req = urllib.request.Request(
        "http://127.0.0.1:%d/tokenize" % port,
        data=json.dumps({"content": text}).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return [t["id"] if isinstance(t, dict) else t
                for t in json.loads(r.read().decode("utf-8"))["tokens"]]


def complete(port, prompt, logit_bias=None, n_predict=64):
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
    if logit_bias:
        payload["logit_bias"] = logit_bias
    req = urllib.request.Request(
        "http://127.0.0.1:%d/completion" % port,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))["content"]


def first_sentence(text):
    for sep in ("\u3002", "\uff01", "\uff1f", "\n"):
        i = text.find(sep)
        if i > 0:
            return text[:i + 1]
    return text.strip()


def endings(texts):
    c = {}
    for ja in texts:
        b = rerank.ending_bucket(ja)
        c[b] = c.get(b, 0) + 1
    n = sum(c.values()) or 1
    return {k: round(v / float(n), 3)
            for k, v in sorted(c.items(), key=lambda kv: -kv[1])}


def run(port, bias, reps=3):
    out = []
    for _ in range(reps):
        for q in PROMPTS:
            p = brain_mod.build_prompt(SYSTEM, [], q)
            out.append(first_sentence(complete(port, p, logit_bias=bias)))
    return out


def main():
    from yuuka.brain import Brain

    b = Brain()
    b.start()
    port = b.port
    try:
        ids = []
        for w in ("\u3067\u3059", "\u307e\u3059", "\u3067\u3057\u305f", "\u307e\u3057\u305f"):
            ids.extend(tokenize(port, w))
        bias = [[i, -8.0] for i in dict.fromkeys(ids)]
        print("suppressed token ids:", dict.fromkeys(ids))

        print()
        print("--- WITHOUT bias")
        plain = run(port, None)
        for s in plain[:6]:
            print("   ", s[:60])
        print("   endings:", endings(plain))
        print("   mean len: %.1f" % (sum(len(s) for s in plain) / len(plain)))

        print()
        print("--- WITH logit_bias -8")
        biased = run(port, bias)
        for s in biased[:6]:
            print("   ", s[:60])
        print("   endings:", endings(biased))
        print("   mean len: %.1f" % (sum(len(s) for s in biased) / len(biased)))
    finally:
        b.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
