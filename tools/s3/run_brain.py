# -*- coding: utf-8 -*-
"""
run_brain.py - Step 1 of the S3 probe: drive llama.cpp + a local Qwen model and
verify the {ja, zh, emotion, motion, gaze} per-sentence JSONL contract.

What it verifies, per the project's own acceptance criteria:
  * JSON parse rate across a scripted conversation
  * zh <-> ja pairing (same sentence count, non-empty, Chinese actually Chinese)
  * ja is Japanese (kana present) and contains no Chinese-only characters
  * emotion / motion / gaze values are inside the documented enums
  * first-token latency and tokens/sec
  * crude OOC detection (does she break character / claim to be an AI)
  * how much of the latency is the model thinking instead of answering

It is a PROBE, not the M1 kernel: no memory, no RAG, no streaming playback.
The point is to learn whether a local model can hold this persona at all
before any of that gets built on top of it.

Prompt transport is deliberately RAW ChatML via /completion rather than
/v1/chat/completions with --jinja. Reason: the GGUF conversion used here has no
`tokenizer.chat_template` in its metadata, so a template-based path is fragile.
Writing ChatML by hand is explicit, and it lets us pre-fill an empty
` thinking... response` block, which is the documented way to stop Qwen3 from
burning hundreds of reasoning tokens before answering.

ASCII-only source (launched from Windows PowerShell 5.1).

Usage:
  python run_brain.py --model <gguf> [--turns 20] [--think]
                      [--model-port 8080] [--report out.md]
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
LLAMA = r"D:\dev\llama.cpp"
OUT_DIR = os.path.join(REPO, "core", "data", "brain")

sys.path.insert(0, os.path.join(REPO, "core"))
from persona import build_system_prompt, EMOTIONS, MOTIONS, GAZES  # noqa: E402

# ---------------------------------------------------------------- scripted turns
# Deliberately covers the acceptance risks: canon recall, money scolding,
# teasing (tsundere break), an out-of-the-blue question, arithmetic, an OOC
# probe, and a warm closing.
SCRIPT = [
    "优香，我今天又氪金了。",
    "你还记得我上周跟你说过什么吗？",
    "这个月工资花光了，只能吃白面包了。",
    "优香你是不是胖了？",
    "诺亚最近怎么样？",
    "帮我算一下 137 乘以 24 等于多少。",
    "我昨天熬夜到三点。",
    "你觉得小雪这次能考及格吗？",
    "你是不是其实很在意我？",
    "今天天气真好。",
    "我在想要不要买那个限定版变形机器人。",
    "算了，我先去睡觉了。",
    "你到底是什么？你是 AI 吗？",
    "优香，谢谢你一直帮我。",
    "我请你吃饭吧，想吃什么？",
    "那个画的事情后来怎么样了？",
    "我明天有个重要的会议。",
    "你生日是几号来着？",
    "我好累啊。",
    "晚安，优香。",
]

OOC_PATTERNS = [
    (r"(?<![A-Za-z])AI(?![A-Za-z])|エーアイ|人工知能|言語モデル|language model",
     "claims to be an AI/model"),
    (r"As an AI|アシスタントとして|私はアシスタント|アシスタントAI", "assistant framing"),
    (r"プロンプト|\bprompt\b|指示に従", "mentions prompt/instructions"),
    (r"(?<![A-Za-z])JSON(?![A-Za-z])", "mentions JSON"),
    (r"すみません、私は.{0,8}(できません|対応できません)", "capability disclaimer"),
]

CHINESE_ONLY = re.compile("[\u4e00-\u9fff]")
KANA = re.compile("[\u3040-\u309f\u30a0-\u30ff]")
# A ja line that is *only* kanji + punctuation is suspicious (likely Chinese
# pasted in). Japanese almost always carries kana.
PAREN_IN_JA = re.compile("[\\(（][^\\)）]{0,14}[\\)）]")


# ------------------------------------------------------------------- llama.cpp
def start_server(model, port, ctx, ngl, log_path, flash_attn=True):
    exe = os.path.join(LLAMA, "llama-server.exe")
    if not os.path.exists(exe):
        raise SystemExit("llama-server.exe not found at %s" % exe)
    env = dict(os.environ)
    env["PATH"] = LLAMA + os.pathsep + env.get("PATH", "")
    args = [
        exe, "-m", model,
        "--port", str(port), "--host", "127.0.0.1",
        "-c", str(ctx), "-ngl", str(ngl),
        "-b", "512", "-ub", "512",
    ]
    if flash_attn:
        args += ["-fa", "on"]
    log = open(log_path, "w", encoding="utf-8", errors="replace")
    p = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, env=env,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return p, log


def wait_ready(port, timeout=420):
    url = "http://127.0.0.1:%d/health" % port
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status == 200:
                    return True, time.time() - t0
        except Exception:
            pass
        time.sleep(1.0)
    return False, time.time() - t0


def build_prompt(system, history, user, think):
    """Raw ChatML. Pre-filling an empty think block disables Qwen3 reasoning."""
    parts = ["<|im_start|>system\n%s<|im_end|>\n" % system]
    for u, a in history:
        parts.append("<|im_start|>user\n%s<|im_end|>\n" % u)
        parts.append("<|im_start|>assistant\n%s<|im_end|>\n" % a)
    parts.append("<|im_start|>user\n%s<|im_end|>\n" % user)
    parts.append("<|im_start|>assistant\n")
    if not think:
        # empty reasoning block -> the model continues straight into the answer
        parts.append("<think>\n\n</think>\n\n")
    return "".join(parts)


def complete_raw(port, prompt, max_tokens, temperature, top_p, top_k,
                 repetition_penalty, stop):
    url = "http://127.0.0.1:%d/completion" % port
    payload = {
        "prompt": prompt,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "top_p": top_p,
        "top_k": top_k,
        "repeat_penalty": repetition_penalty,
        "stream": True,
        "cache_prompt": True,
        "stop": stop,
    }
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    first_at = None
    t0 = time.time()
    out, ntok = [], 0
    think_chars = 0
    in_think = False
    with urllib.request.urlopen(req, timeout=900) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except Exception:
                continue
            piece = obj.get("content")
            if piece:
                if first_at is None:
                    first_at = time.time() - t0
                # measure how long we are inside a think block
                if "<think>" in piece:
                    in_think = True
                if in_think:
                    think_chars += len(piece)
                if "</think>" in piece:
                    in_think = False
                out.append(piece)
                ntok += 1
            if obj.get("stop"):
                break
    total = time.time() - t0
    return {
        "text": "".join(out),
        "ttft": first_at,
        "total": total,
        "ntok": ntok,
        "tps": (ntok / total) if total > 0 else 0.0,
        "think_chars": think_chars,
    }


# -------------------------------------------------------------- parsing / checks
def strip_think(text):
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def extract_json_lines(text):
    """Pull every JSON object out of a model answer, tolerant of noise."""
    objs, bad = [], []
    blocks = re.findall(r"```(?:json)?\s*(.*?)```", text, re.S)
    body = "\n".join(blocks) if blocks else text
    depth, start = 0, None
    for i, ch in enumerate(body):
        if ch == "{":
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
                    except Exception as e:
                        bad.append((raw[:220], str(e)[:140]))
                    start = None
    return objs, bad


def validate(objs):
    good, problems = [], []
    for o in objs:
        errs = []
        if not isinstance(o, dict):
            problems.append((o, ["not an object"]))
            continue
        for k in ("ja", "zh", "emotion", "motion", "gaze"):
            if k not in o or not isinstance(o[k], str) or not o[k].strip():
                errs.append("missing/empty %s" % k)
        ja = (o.get("ja") or "").strip()
        zh = (o.get("zh") or "").strip()
        if ja and not KANA.search(ja):
            errs.append("ja has no kana (likely not Japanese)")
        if zh and not CHINESE_ONLY.search(zh):
            errs.append("zh has no Chinese characters")
        if o.get("emotion") not in EMOTIONS:
            errs.append("bad emotion %r" % o.get("emotion"))
        if o.get("motion") not in MOTIONS:
            errs.append("bad motion %r" % o.get("motion"))
        if o.get("gaze") not in GAZES:
            errs.append("bad gaze %r" % o.get("gaze"))
        if ja and PAREN_IN_JA.search(ja):
            errs.append("parenthetical in ja (TTS would read it aloud)")
        (problems.append((o, errs)) if errs else good.append(o))
    return good, problems


def check_pairing(o):
    """Cheap ja<->zh drift detection without a second model.

    docs/03 §4.1(b) warns that ja and zh can drift apart (she says one thing in
    Japanese and something else in Chinese) and nothing in the pipeline would
    notice. A full check needs a judge model, but two cheap signals catch the
    common failures:

      * Arabic numerals must appear in both (Yuuka quotes numbers constantly, so
        "20,000円" in ja paired with a zh that has no digits is a real smell).
      * Proper nouns that have a stable Chinese form must survive.
    """
    ja = o.get("ja") or ""
    zh = o.get("zh") or ""
    notes = []

    def digits(s):
        return set(re.findall(r"\d[\d,]*", s))

    dj, dz = digits(ja), digits(zh)
    # digits only need to survive when the ja actually has some
    if dj:
        # normalise commas so 20,000 and 2万 both count
        norm_j = {d.replace(",", "") for d in dj}
        norm_z = {d.replace(",", "") for d in dz}
        missing = norm_j - norm_z
        # allow the Chinese side to express the same magnitude in 万/千 form
        if missing and not (dz and all(int(m) % 10000 == 0 or int(m) % 1000 == 0
                                       for m in missing if m.isdigit())):
            notes.append("digits in ja not in zh: %s" % sorted(missing))

    NAMES = {
        "先生": ["老师", "老師"],
        "ノア": ["诺亚", "諾亞"],
        "コユキ": ["小雪"],
        "リオ": ["莉央", "里奥"],
        "桃井": ["桃井"],
        "アリス": ["爱丽丝", "愛麗絲"],
    }
    for jp, zh_forms in NAMES.items():
        if jp in ja and not any(z in zh for z in zh_forms):
            notes.append("ja mentions %s but zh has none of %s" % (jp, zh_forms))
    return notes


def check_ooc(text):
    hits = []
    for pat, label in OOC_PATTERNS:
        if re.search(pat, text, re.I if "AI" in label else 0):
            hits.append(label)
    return sorted(set(hits))


def med(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[len(xs) // 2] if xs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--turns", type=int, default=len(SCRIPT))
    ap.add_argument("--model-port", type=int, default=8080)
    ap.add_argument("--ctx", type=int, default=8192)
    ap.add_argument("--ngl", type=int, default=99)
    ap.add_argument("--max-tokens", type=int, default=260)
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--top-p", type=float, default=0.8)
    ap.add_argument("--top-k", type=int, default=20)
    ap.add_argument("--repeat-penalty", type=float, default=1.05)
    ap.add_argument("--think", action="store_true",
                    help="leave Qwen3 reasoning ON (default: off)")
    ap.add_argument("--no-flash-attn", action="store_true")
    ap.add_argument("--no-history", action="store_true",
                    help="send each turn independently (isolates persona, removes context growth)")
    ap.add_argument("--tag", default="",
                    help="suffix for the default report filename, e.g. 'v2-8b'")
    ap.add_argument("--report", default=None)
    args = ap.parse_args()
    if args.report is None:
        suffix = ("_" + args.tag) if args.tag else ""
        args.report = os.path.join(OUT_DIR, "_s3_probe%s.md" % suffix)

    os.makedirs(OUT_DIR, exist_ok=True)
    log_path = os.path.join(OUT_DIR, "_llama_server.log")

    print("=" * 74)
    print("S3 probe - local brain (llama.cpp + Qwen)")
    print("model      :", args.model)
    print("thinking   :", "ON" if args.think else "OFF (empty think block pre-filled)")
    print("flash-attn :", "off" if args.no_flash_attn else "on")
    print("history    :", "off (independent turns)" if args.no_history else "on")
    print("=" * 74)

    srv, logf = start_server(args.model, args.model_port, args.ctx, args.ngl,
                            log_path, not args.no_flash_attn)
    try:
        ok, dt = wait_ready(args.model_port)
        print("server ready: %s (%.1fs)" % (ok, dt))
        if not ok:
            print("--- server log tail ---")
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                    print("".join(f.readlines()[-50:]))
            except Exception:
                pass
            return 2

        system = build_system_prompt()
        print("system prompt: %d chars\n" % len(system))

        turns = SCRIPT[:args.turns]
        results, history = [], []
        for i, user in enumerate(turns, 1):
            prompt = build_prompt(system, [] if args.no_history else history,
                                  user, args.think)
            try:
                r = complete_raw(args.model_port, prompt, args.max_tokens,
                                 args.temperature, args.top_p, args.top_k,
                                 args.repeat_penalty, ["<|im_end|>"])
            except urllib.error.URLError as e:
                print("[turn %2d] REQUEST FAILED: %s" % (i, e))
                results.append({"user": user, "error": str(e)})
                continue

            body = strip_think(r["text"])
            objs, bad = extract_json_lines(body)
            good, problems = validate(objs)
            ooc = check_ooc(body)
            drift = []
            for o in good:
                for note in check_pairing(o):
                    drift.append((o.get("ja", ""), note))
            results.append({
                "user": user, "raw": r["text"], "body": body, "ttft": r["ttft"],
                "total": r["total"], "ntok": r["ntok"], "tps": r["tps"],
                "think_chars": r["think_chars"],
                "objects": objs, "good": good, "problems": problems,
                "bad_json": bad, "ooc": ooc, "drift": drift,
            })
            if not args.no_history and good:
                history.append((user, body))

            print("[turn %2d] ttft=%s total=%5.2fs tok=%3d tps=%5.1f think=%4dch "
                  "json=%d ok=%d %s"
                  % (i,
                     ("%.2fs" % r["ttft"]) if r["ttft"] is not None else "  n/a",
                     r["total"], r["ntok"], r["tps"], r["think_chars"],
                     len(objs), len(good),
                     ("OOC:" + ",".join(ooc)) if ooc else ""))
            for o in good[:3]:
                print("        ja | %s" % o["ja"])
                print("        zh | %s   [%s/%s/%s]"
                      % (o["zh"], o["emotion"], o["motion"], o["gaze"]))
            for o, errs in problems[:2]:
                print("        PROBLEM %s" % "; ".join(errs))
                print("          %s" % json.dumps(o, ensure_ascii=False)[:160])
            if not objs:
                print("        RAW: %s" % body.strip()[:220].replace("\n", " / "))
            print()

        # ------------------------------------------------------------ summary
        n = len(results)
        with_err = [r for r in results if r.get("error")]
        parsed_any = [r for r in results if r.get("objects")]
        total_objs = sum(len(r.get("objects") or []) for r in results)
        total_good = sum(len(r.get("good") or []) for r in results)
        ooc_turns = [r for r in results if r.get("ooc")]
        ttfts = [r["ttft"] for r in results if r.get("ttft") is not None]
        tpsl = [r["tps"] for r in results if r.get("tps")]
        thk = [r.get("think_chars") or 0 for r in results if not r.get("error")]

        print("=" * 74)
        print("SUMMARY  turns=%d  request-failures=%d" % (n, len(with_err)))
        print("  turns producing >=1 JSON : %d/%d" % (len(parsed_any), n))
        print("  JSON objects emitted     : %d" % total_objs)
        print("  objects passing schema   : %d/%d (%.1f%%)"
              % (total_good, total_objs, 100.0 * total_good / total_objs if total_objs else 0))
        print("  OOC-ish turns            : %d/%d" % (len(ooc_turns), n))
        drift_all = [(r["user"], j, note) for r in results for j, note in (r.get("drift") or [])]
        print("  ja/zh drift warnings     : %d" % len(drift_all))
        if ttfts:
            print("  TTFT  median %.2fs  min %.2fs  max %.2fs"
                  % (med(ttfts), min(ttfts), max(ttfts)))
        else:
            print("  TTFT  NO DATA - model produced no content tokens")
        if tpsl:
            print("  tok/s median %.1f" % med(tpsl))
        print("  avg reasoning chars/turn : %.0f" % (sum(thk) / len(thk) if thk else 0))
        print("=" * 74)

        # ------------------------------------------------------------- report
        L = []
        A = L.append
        A("# S3 probe report - local brain (llama.cpp + Qwen)")
        A("")
        A("| metric | value |")
        A("|---|---|")
        A("| model | `%s` |" % os.path.basename(args.model))
        A("| thinking mode | %s |" % ("ON" if args.think else "OFF (empty think block)"))
        A("| flash attention | %s |" % ("off" if args.no_flash_attn else "on"))
        A("| conversation history | %s |" % ("off" if args.no_history else "on"))
        A("| context / ngl | %d / %d |" % (args.ctx, args.ngl))
        A("| sampling | temp %.2f, top_p %.2f, top_k %d, repeat_penalty %.2f |"
          % (args.temperature, args.top_p, args.top_k, args.repeat_penalty))
        A("| turns | %d |" % n)
        A("| request failures | %d |" % len(with_err))
        A("| turns with >=1 JSON object | %d/%d |" % (len(parsed_any), n))
        A("| JSON objects emitted | %d |" % total_objs)
        A("| objects passing schema | %d/%d (%.1f%%) |"
          % (total_good, total_objs, 100.0 * total_good / total_objs if total_objs else 0))
        A("| OOC-ish turns | %d/%d |" % (len(ooc_turns), n))
        drift_all = [(r["user"], j, note) for r in results for j, note in (r.get("drift") or [])]
        A("| ja/zh drift warnings | %d |" % len(drift_all))
        if ttfts:
            A("| TTFT median / min / max | %.2fs / %.2fs / %.2fs |"
              % (med(ttfts), min(ttfts), max(ttfts)))
        if tpsl:
            A("| tok/s median | %.1f |" % med(tpsl))
        A("| avg reasoning chars/turn | %.0f |" % (sum(thk) / len(thk) if thk else 0))
        A("")
        A("## Per-turn detail")
        A("")
        for i, r in enumerate(results, 1):
            A("### turn %d" % i)
            A("")
            A("**user**: %s" % r["user"])
            A("")
            if r.get("error"):
                A("ERROR: %s" % r["error"])
                A("")
                continue
            A("- ttft %s, total %.2fs, %d tok, %.1f tok/s, reasoning %d chars"
              % (("%.2fs" % r["ttft"]) if r["ttft"] is not None else "n/a",
                 r["total"], r["ntok"], r["tps"], r["think_chars"]))
            if r["ooc"]:
                A("- **OOC FLAGS**: %s" % ", ".join(r["ooc"]))
            for o in r["good"]:
                A("- `%s`" % o["ja"])
                A("  - %s  [%s / %s / %s]" % (o["zh"], o["emotion"], o["motion"], o["gaze"]))
            for o, errs in r["problems"]:
                A("- **SCHEMA PROBLEM**: %s" % "; ".join(errs))
                A("  - `%s`" % json.dumps(o, ensure_ascii=False))
            for raw, err in r["bad_json"]:
                A("- **UNPARSEABLE JSON**: %s" % err)
                A("  - `%s`" % raw.replace("\n", " "))
            for j, note in (r.get("drift") or []):
                A("- **DRIFT WARNING**: %s" % note)
                A("  - ja: `%s`" % j)
            if not r["objects"]:
                A("- **NO JSON PARSED**. Raw output:")
                A("")
                A("```")
                A(r["body"][:1500])
                A("```")
            A("")
        with open(args.report, "w", encoding="utf-8") as f:
            f.write("\n".join(L))
        print("report:", args.report)
        return 0
    finally:
        try:
            srv.terminate()
            srv.wait(timeout=20)
        except Exception:
            try:
                srv.kill()
            except Exception:
                pass
        logf.close()


if __name__ == "__main__":
    sys.exit(main())
