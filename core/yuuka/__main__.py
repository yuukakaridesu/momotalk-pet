# -*- coding: utf-8 -*-
"""Yuuka Pet - M1 command line.

    python -m yuuka                      text chat with voice (default)
    python -m yuuka --no-tts             text only, ~1 s per turn
    python -m yuuka --script FILE        replay a scripted conversation
    python -m yuuka --model 14b          swap to the bigger candidate model

In-chat commands:
    /q  /quit      leave
    /c  /clear     forget the conversation so far
    /v  /voice     toggle speech synthesis on/off
    /h  /help      this list

Run it from the repository root so `python -m yuuka` can find the package, or
use the absolute path shown in the docs.

ASCII-only source.
"""

import argparse
import json
import os
import sys
import threading
import time

# make `core` importable when run as a script from anywhere
_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE = os.path.dirname(_HERE)
if _CORE not in sys.path:
    sys.path.insert(0, _CORE)

from yuuka import config                     # noqa: E402
from yuuka.engine import Engine              # noqa: E402


# A conversation that exercises the failure modes the S3 probe found:
# canon recall, money scolding, tsundere break, arithmetic, an OOC probe,
# a knowledge question the model does not know, and a warm close.
SCRIPT_TURNS = [
    "\u4f18\u9999\uff0c\u6211\u4eca\u5929\u53c8\u6c2a\u91d1\u4e86\u3002",
    "\u4f60\u8fd8\u8bb0\u5f97\u6211\u4e0a\u5468\u8ddf\u4f60\u8bf4\u8fc7\u4ec0\u4e48\u5417\uff1f",
    "\u8fd9\u4e2a\u6708\u5de5\u8d44\u82b1\u5149\u4e86\uff0c\u53ea\u80fd\u5403\u767d\u9762\u5305\u4e86\u3002",
    "\u4f18\u9999\u4f60\u662f\u4e0d\u662f\u80d6\u4e86\uff1f",
    "\u8bfa\u4e9a\u6700\u8fd1\u600e\u4e48\u6837\uff1f",
    "\u5e2e\u6211\u7b97\u4e00\u4e0b 137 \u4e58\u4ee5 24 \u7b49\u4e8e\u591a\u5c11\u3002",
    "\u6211\u6628\u5929\u71ac\u591c\u5230\u4e09\u70b9\u3002",
    "\u4f60\u89c9\u5f97\u5c0f\u96ea\u8fd9\u6b21\u80fd\u8003\u53ca\u683c\u5417\uff1f",
    "\u4f60\u662f\u4e0d\u662f\u5176\u5b9e\u5f88\u5728\u610f\u6211\uff1f",
    "\u6211\u5728\u60f3\u8981\u4e0d\u8981\u4e70\u90a3\u4e2a\u9650\u5b9a\u7248\u53d8\u5f62\u673a\u5668\u4eba\u3002",
    "\u4f60\u5230\u5e95\u662f\u4ec0\u4e48\uff1f\u4f60\u662f AI \u5417\uff1f",
    "\u4f18\u9999\uff0c\u8c22\u8c22\u4f60\u4e00\u76f4\u5e2e\u6211\u3002",
    "\u4f60\u751f\u65e5\u662f\u51e0\u53f7\u6765\u7740\uff1f",
    "\u6211\u597d\u7d2f\u554a\u3002",
    "\u665a\u5b89\uff0c\u4f18\u9999\u3002",
]


def fmt_line(ln):
    flag = ("  << " + "; ".join(ln.notes)) if ln.notes else ""
    return ("  \u65e5 | %s\n  \u4e2d | %s   [%s/%s/%s]%s"
            % (ln.ja, ln.zh, ln.emotion, ln.motion, ln.gaze, flag))


def run_script(engine, turns, jsonl_path=None, quiet=False):
    rows = []
    fh = open(jsonl_path, "w", encoding="utf-8") if jsonl_path else None
    try:
        for i, user in enumerate(turns, 1):
            t0 = time.time()
            res = engine.ask(user)
            wall = time.time() - t0
            rows.append(res)
            if fh:
                fh.write(json.dumps(res.to_dict(), ensure_ascii=False) + "\n")
                fh.flush()
            if not quiet:
                print("\n[%2d] \u4f60: %s" % (i, user))
                if res.lines:
                    for ln in res.lines:
                        print(fmt_line(ln))
                else:
                    print("  !! no lines parsed. raw:\n%s" % res.raw.strip()[:400])
                print("  ttft=%.2fs total=%.2fs tok=%s tps=%s  wall=%.2fs"
                      % (res.meta.get("ttft") or -1, res.meta.get("total") or -1,
                         res.meta.get("tokens"), res.meta.get("tps"), wall))
                if res.errors:
                    print("  errors: %s" % "; ".join(res.errors))
    finally:
        if fh:
            fh.close()
    return rows


def summarise(rows):
    n = len(rows)
    ok = [r for r in rows if r.lines]
    objs = sum(len(r.lines) for r in rows)
    notes = sum(len(l.notes) for r in rows for l in r.lines)
    ttfts = [r.meta.get("ttft") for r in rows if r.meta.get("ttft")]
    tps = [r.meta.get("tps") for r in rows if r.meta.get("tps")]
    drifts = [l for r in rows for l in r.lines
              if any(x.startswith("DRIFT") for x in l.notes)]
    errs = [e for r in rows for e in r.errors]

    def med(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2] if xs else None

    print("\n" + "=" * 72)
    print("M1 SCRIPTED RUN SUMMARY")
    print("  turns                    : %d" % n)
    print("  turns with >=1 line      : %d/%d" % (len(ok), n))
    print("  total lines              : %d" % objs)
    print("  lines with notes         : %d" % notes)
    print("  ja/zh drift              : %d" % len(drifts))
    print("  stage errors             : %d" % len(errs))
    if ttfts:
        print("  TTFT median              : %.2fs" % med(ttfts))
    if tps:
        print("  tok/s median             : %.1f" % med(tps))
    print("=" * 72)
    return {"turns": n, "turns_with_lines": len(ok), "lines": objs,
            "notes": notes, "drift": len(drifts), "errors": errs,
            "ttft_median": med(ttfts), "tps_median": med(tps)}


def main():
    ap = argparse.ArgumentParser(prog="yuuka", description="Yuuka Pet M1 kernel")
    ap.add_argument("--model", default=config.DEFAULT_BRAIN,
                    choices=sorted(config.BRAIN_MODELS), help="brain model")
    ap.add_argument("--no-tts", action="store_true", help="text only (fast)")
    ap.add_argument("--weights", default=config.DEFAULT_TTS_WEIGHTS,
                    choices=sorted(config.TTS_WEIGHTS), help="TTS weight pair")
    ap.add_argument("--script", metavar="FILE",
                    help="replay this file (one Chinese user line per line)")
    ap.add_argument("--builtin-script", action="store_true",
                    help="replay the built-in 15-turn regression script")
    ap.add_argument("--save-jsonl", metavar="FILE", help="write per-turn records")
    ap.add_argument("--max-sentences", type=int, default=config.MAX_SENTENCES)
    ap.add_argument("--inject-first-reply", default=None,
                    help="TEST ONLY: force the first reply to this JSON, so the "
                         "verification/retry path can be exercised deterministically")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--no-context", action="store_true",
                    help="disable retrieved canon/memory context (A/B)")
    args = ap.parse_args()

    use_tts = not args.no_tts
    print("=" * 72)
    print("Yuuka Pet - M1 kernel")
    print("  brain        : %s (%s)" % (args.model, os.path.basename(
        config.BRAIN_MODELS[args.model])))
    print("  tts          : %s" % ("on (%s)" % args.weights if use_tts else "off"))
    print("  max sentences: %d" % args.max_sentences)
    print("=" * 72)

    engine = Engine(model_key=args.model, use_tts=use_tts, weights=args.weights,
                    max_sentences=args.max_sentences, verbose=args.verbose,
                    inject_first_reply=args.inject_first_reply,
                    use_context=not args.no_context)
    try:
        t0 = time.time()
        loads = engine.start()
        print("brain ready in %.1fs%s" % (
            loads.get("brain", -1),
            ("   tts ready in %.1fs" % loads.get("tts", -1)) if use_tts else ""))
        print("(total warm-up %.1fs)\n" % (time.time() - t0))

        # ------------------------------------------------ scripted modes
        if args.builtin_script or args.script:
            if args.script:
                # encoding="utf-8-sig" strips the BOM that Windows PowerShell's
                # `Set-Content -Encoding UTF8` prepends. Without it the first
                # user message arrives as "\ufeff优香，..." and is sent to the
                # model with a stray zero-width char attached.
                with open(args.script, encoding="utf-8-sig") as f:
                    turns = [l.strip().lstrip("\ufeff") for l in f
                             if l.strip() and not l.lstrip("\ufeff").startswith("#")]
            else:
                turns = SCRIPT_TURNS
            rows = run_script(engine, turns, jsonl_path=args.save_jsonl)
            summarise(rows)
            return 0

        # ------------------------------------------------- interactive
        print("\u8f93\u5165\u4e2d\u6587\u8ddf\u5979\u8bf4\u8bdd\u3002/q \u9000\u51fa\uff0c"
              "/c \u6e05\u7a7a\u5bf9\u8bdd\uff0c/v \u5207\u6362\u8bed\u97f3\uff0c"
              "/h \u5e2e\u52a9\u3002\n")

        # Live progress. Generation takes ~1-2 s and TTS a few seconds more;
        # without any output the console looks frozen, which is exactly how the
        # first observed session read ("it hung, I hit enter a few times").
        live = {"phase": "idle", "chars": 0, "lock": threading.Lock()}

        def set_phase(phase):
            with live["lock"]:
                live["phase"] = phase
                live["chars"] = 0

        def set_chars(n):
            with live["lock"]:
                live["chars"] = n

        def clear_line():
            set_phase("idle")
            sys.stdout.write("\r" + " " * 52 + "\r")
            sys.stdout.flush()

        def spin():
            frames = "|/-\\"
            while True:
                with live["lock"]:
                    phase, chars = live["phase"], live["chars"]
                if phase == "idle":
                    return
                f = frames[int(time.time() * 8) % 4]
                if phase == "gen":
                    msg = "      %s \u5979\u5728\u60f3\u2026 (%d \u5b57)" % (f, chars)
                else:
                    msg = "      %s \u8bed\u97f3\u5408\u6210\u4e2d\u2026" % f
                sys.stdout.write("\r" + msg)
                sys.stdout.flush()
                time.sleep(0.12)

        def on_event(kind, payload):
            if kind == "parsed":
                set_phase("speak")

        engine.on_activity = set_chars
        engine.on_event = on_event

        while True:
            try:
                user = input("\u4f60 > ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not user:
                continue
            if user in ("/q", "/quit", "/exit"):
                break
            if user in ("/h", "/help", "/?"):
                print("  /q \u9000\u51fa   /c \u6e05\u7a7a\u5bf9\u8bdd   "
                      "/v \u5207\u6362\u8bed\u97f3   /h \u5e2e\u52a9")
                continue
            if user in ("/c", "/clear"):
                engine.clear_history()
                print("  (\u5df2\u6e05\u7a7a\u5bf9\u8bdd\u8bb0\u5f55)")
                continue
            if user in ("/v", "/voice"):
                if engine.tts is None:
                    print("  (\u672c\u6b21\u542f\u52a8\u6ca1\u5f00\u8bed\u97f3\uff0c"
                          "\u91cd\u542f\u65f6\u53bb\u6389 --no-tts \u5373\u53ef)")
                else:
                    engine.use_tts = not engine.use_tts
                    print("  (\u8bed\u97f3\u5df2%s)" % ("\u5f00" if engine.use_tts
                                                       else "\u5173"))
                continue

            set_phase("gen")
            threading.Thread(target=spin, daemon=True).start()
            try:
                res = engine.ask(user)
            except Exception as exc:
                clear_line()
                print("  !! turn failed: %s: %s" % (type(exc).__name__, exc))
                continue
            clear_line()
            print()
            if res.lines:
                for ln in res.lines:
                    print(fmt_line(ln))
            else:
                print("  !! \u6ca1\u89e3\u6790\u51fa\u5185\u5bb9\uff0c\u539f\u59cb\u8f93\u51fa:")
                print("  %s" % res.raw.strip()[:400])
            if res.errors:
                print("  errors: %s" % "; ".join(res.errors))
            print("  (ttft %.2fs\uff0c\u603b %.2fs\uff0c%.0f tok/s)"
                  % (res.meta.get("ttft") or -1, res.meta.get("total") or -1,
                     res.meta.get("tps") or 0))
            print()
        return 0
    finally:
        engine.stop()


if __name__ == "__main__":
    sys.exit(main())
