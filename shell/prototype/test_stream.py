# -*- coding: utf-8 -*-
"""Measure how fast the streamed chat endpoint delivers its first usable event.

The point of the streaming endpoint is perceived latency: the subtitle should
appear in a second or two, not after the whole synthesis + playback cycle. This
records the arrival time of every NDJSON event so the claim is measured rather
than assumed.

ASCII-only source.
"""

import json
import sys
import time
import urllib.request

URL = "http://127.0.0.1:8765/api/chat/stream"
TEXT = "\u4f18\u9999\uff0c\u6211\u4eca\u5929\u53c8\u6c2a\u91d1\u4e86\u3002"


def main():
    body = json.dumps({"text": TEXT}).encode("utf-8")
    req = urllib.request.Request(URL, data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    print("POST", URL)
    first_lines = None
    events = []
    with urllib.request.urlopen(req, timeout=300) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            dt = time.time() - t0
            try:
                ev = json.loads(line)
            except Exception:
                print("  %6.2fs  <unparsable> %s" % (dt, line[:80]))
                continue
            t = ev.get("type")
            events.append((dt, t))
            if t == "lines":
                first_lines = dt
                print("  %6.2fs  lines  (%d sentence(s))" % (dt, len(ev.get("lines") or [])))
                for ln in ev.get("lines") or []:
                    print("            ja | %s" % ln.get("ja"))
                    print("            zh | %s" % ln.get("zh"))
            elif t == "audio":
                print("  %6.2fs  audio  #%s  %ss  %s" % (dt, ev.get("index"),
                                                         ev.get("seconds"), ev.get("url")))
            elif t == "done":
                print("  %6.2fs  done   errors=%s" % (dt, ev.get("errors")))
            elif t == "error":
                print("  %6.2fs  ERROR  %s" % (dt, ev.get("error")))
            else:
                print("  %6.2fs  %s" % (dt, t))

    total = time.time() - t0
    print()
    print("=" * 60)
    if first_lines is not None:
        print("time to subtitle      : %.2fs" % first_lines)
    print("time to stream finished: %.2fs" % total)
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
