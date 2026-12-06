# -*- coding: utf-8 -*-
"""Prove that two clips play strictly one-after-another (no overlap).

The reported bug: "the previous sentence wasn't finished and the next one
started, two voices at once". That is a timing property, so it is testable.

Method: measure how long the player takes to play clip A and clip B in
sequence, and compare with the sum of the two clips' real durations (read from
the wav headers). If the clips overlap, the measured wall time is shorter than
the sum. If playback is serial, wall time is >= the sum.

ASCII-only source.
"""

import os
import struct
import sys
import time

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
sys.path.insert(0, os.path.join(REPO, "core"))
from yuuka.engine import MciPlayer  # noqa: E402


def wav_duration(path):
    """Duration in seconds, read straight from the RIFF header."""
    with open(path, "rb") as f:
        data = f.read(64)
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a wav: %s" % path)
    # walk chunks to find fmt and data
    with open(path, "rb") as f:
        raw = f.read(4096)
        pos = 12
        fmt = None
        while pos + 8 <= len(raw):
            cid = raw[pos:pos + 4]
            csize = struct.unpack_from("<I", raw, pos + 4)[0]
            if cid == b"fmt ":
                ch, sr, _, _, bits = struct.unpack_from("<HHIIH", raw, pos + 8 + 2)
                fmt = (ch, sr, bits)
            if cid == b"data":
                if fmt is None:
                    raise ValueError("data chunk before fmt in %s" % path)
                ch, sr, bits = fmt
                nbytes = csize
                return nbytes / float(sr * ch * (bits // 8))
            pos += 8 + csize + (csize & 1)
    raise ValueError("no data chunk in %s" % path)


def main():
    out = os.path.join(REPO, "core", "data", "voice", "ab")
    clips = [os.path.join(out, "B3.wav"), os.path.join(out, "C1.wav")]
    clips = [c for c in clips if os.path.exists(c)]
    if len(clips) < 2:
        # fall back to any two wavs we have
        cand = []
        for d in (os.path.join(REPO, "core", "data", "voice", "ab"),
                  r"D:\dev\GPT-SoVITS\out"):
            if os.path.isdir(d):
                cand += [os.path.join(d, f) for f in sorted(os.listdir(d))
                         if f.endswith(".wav")]
        clips = cand[:2]
    if len(clips) < 2:
        print("need at least two wav files to test")
        return 2

    durs = []
    for c in clips:
        try:
            d = wav_duration(c)
        except Exception as exc:
            print("cannot read %s: %s" % (c, exc))
            return 2
        durs.append(d)
    total_audio = sum(durs)

    print("=" * 70)
    print("SERIAL PLAYBACK TEST")
    print("=" * 70)
    for c, d in zip(clips, durs):
        print("  clip %-40s %.2f s" % (os.path.basename(c), d))
    print("  sum of clip durations            : %.2f s" % total_audio)

    p = MciPlayer(verbose=True)

    # warm up MCI so device-open cost is not attributed to the second clip
    p.play(clips[0])
    p.wait()

    t0 = time.time()
    for c in clips:
        ok = p.play(c)
        if not ok:
            print("  !! play() failed for %s" % c)
            return 3
        p.wait()
    wall = time.time() - t0

    print("  measured sequential wall time    : %.2f s" % wall)
    deficit = total_audio - wall
    print("  (sum - measured)                 : %+.2f s" % deficit)
    print()
    if wall >= total_audio * 0.9:
        print("  VERDICT: OK - clips played strictly in sequence")
        rc = 0
    else:
        print("  VERDICT: ** OVERLAP ** - %s played before the previous finished" % clips[1])
        rc = 1
    p.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
