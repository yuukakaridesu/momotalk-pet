# -*- coding: utf-8 -*-
"""Smoke-test the M1 components in isolation before wiring the whole loop.

Checks, in order:
  1. Brain starts with --device Vulkan0 and generates text
  2. the reply parses into contract Lines with sane enum values
  3. TTSEngine starts its resident worker and synthesises two sentences,
     and reports whether a second sentence is faster than the first (that is
     the whole point of the resident worker)

ASCII-only source.
"""

import os
import sys
import time

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
sys.path.insert(0, os.path.join(REPO, "core"))

from yuuka import brain as brain_mod      # noqa: E402
from yuuka import contract                # noqa: E402
from yuuka import persona_bridge as pb    # noqa: E402
from yuuka import tts as tts_mod          # noqa: E402


def main():
    print("=" * 72)
    print("M1 COMPONENT SMOKE TEST")
    print("=" * 72)

    system = pb.system_prompt()
    print("persona prompt: %d chars" % len(system))

    # ---------------------------------------------------------------- brain
    print("\n--- brain ---")
    b = brain_mod.Brain("8b", verbose=True)
    t0 = time.time()
    load = b.start()
    print("llama-server ready in %.1fs" % load)
    try:
        user = "\u4f18\u9999\uff0c\u6211\u4eca\u5929\u53c8\u6c2a\u91d1\u4e86\u3002"
        text, meta = b.complete(system, [], user)
        print("ttft=%.3fs total=%.2fs tok=%d tps=%.1f"
              % (meta.get("ttft") or -1, meta.get("total") or -1,
                 meta.get("tokens") or -1, meta.get("tps") or -1))
        print("raw reply:\n%s" % text.strip()[:600])
        lines, rep = contract.parse_reply(text)
        print("\nparsed %d line(s); objects_found=%d notes=%d"
              % (len(lines), rep["objects_found"], len(rep["notes"])))
        for ln in lines:
            print("  ja | %s" % ln.ja)
            print("  zh | %s   [%s/%s/%s]" % (ln.zh, ln.emotion, ln.motion, ln.gaze))
            d = contract.check_drift(ln)
            if d:
                print("  !! drift: %s" % "; ".join(d))
        if not lines:
            print("  ** NO LINES PARSED - contract failure **")
            print("  unparseable: %s" % rep["unparseable_json"])
            print("  rejected: %s" % rep["rejected"])
    finally:
        b.stop()

    # ------------------------------------------------------------------ tts
    print("\n--- tts ---")
    eng = tts_mod.TTSEngine(verbose=True)
    try:
        t0 = time.time()
        eng.start()
        print("tts worker ready in %.1fs" % (time.time() - t0))
        ja1 = "\u5148\u751F\u3001\u307E\u305F\u7121\u99C4\u9063\u3044\u3067\u3059\u304B\u3002"
        ja2 = "\u4ECA\u6708\u306E\u4E88\u7B97\u3001\u3082\u3046\u6B8B\u3063\u3066\u307E\u305B\u3093\u3088\u3002"
        for i, ja in enumerate((ja1, ja2), 1):
            t0 = time.time()
            rec = eng.synthesize(ja, os.path.join(eng.out_dir, "smoke_%d.wav" % i))
            print("  sentence %d: %.2fs audio in %.2fs (rtf %.2f) wall %.2fs -> %s"
                  % (i, rec["seconds"], rec["gen_seconds"], rec["rtf"],
                     time.time() - t0, os.path.basename(rec["out"])))
    finally:
        eng.stop()

    print("\nSMOKE TEST DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
