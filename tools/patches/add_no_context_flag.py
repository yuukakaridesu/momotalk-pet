# -*- coding: utf-8 -*-
"""One-off: add --no-context to the CLI and pass it to Engine."""

import io
import sys

P = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\__main__.py"


def main():
    t = io.open(P, encoding="utf-8").read()
    changed = []

    if "--no-context" not in t:
        old = '    ap.add_argument("-v", "--verbose", action="store_true")'
        new = ('    ap.add_argument("--no-context", action="store_true",\n'
               '                    help="disable retrieved canon/memory context (A/B)")')
        assert old in t, "argparse anchor missing"
        t = t.replace(old, old + "\n" + new, 1)
        changed.append("flag")

    old2 = ("    engine = Engine(model_key=args.model, use_tts=use_tts, weights=args.weights,\n"
            "                    max_sentences=args.max_sentences, verbose=args.verbose,\n"
            "                    inject_first_reply=args.inject_first_reply)")
    new2 = ("    engine = Engine(model_key=args.model, use_tts=use_tts, weights=args.weights,\n"
            "                    max_sentences=args.max_sentences, verbose=args.verbose,\n"
            "                    inject_first_reply=args.inject_first_reply,\n"
            "                    use_context=not args.no_context)")
    if old2 in t:
        t = t.replace(old2, new2, 1)
        changed.append("engine arg")
    else:
        # fall back: append the kwarg to whatever Engine(...) call exists
        print("WARN: exact Engine call not found; check manually")

    io.open(P, "w", encoding="utf-8", newline="\n").write(t)
    print("changed:", changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
