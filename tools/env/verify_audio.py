# -*- coding: utf-8 -*-
"""
verify_audio.py - inspect a synthesized wav: duration, loudness, silence,
clipping, and an optional waveform + spectrogram PNG.

This exists because a synthesized file can be "successfully written" while
being silent, clipped, or truncated. Checking it numerically is the only
verification available without listening.

ASCII-only source: it is launched by Windows PowerShell 5.1, which reads
BOM-less files as the ANSI codepage.

Usage:
    python verify_audio.py out.wav [more.wav ...] [--png]
"""

import argparse
import os
import sys

import numpy as np


def load(path):
    try:
        import soundfile as sf
        data, sr = sf.read(path, dtype="float32", always_2d=True)
        return data, sr, "soundfile"
    except Exception:
        import wave
        with wave.open(path, "rb") as w:
            sr = w.getframerate()
            n = w.getnframes()
            ch = w.getnchannels()
            raw = w.readframes(n)
        a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        return a.reshape(-1, ch), sr, "wave"


def report(path, make_png=False):
    if not os.path.exists(path):
        print("MISSING  %s" % path)
        return None
    data, sr, backend = load(path)
    mono = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]
    dur = len(mono) / float(sr)
    peak = float(np.max(np.abs(mono))) if len(mono) else 0.0
    rms = float(np.sqrt(np.mean(mono ** 2))) if len(mono) else 0.0
    # frame-level loudness, 50 ms frames
    fl = max(1, int(sr * 0.05))
    nf = max(1, len(mono) // fl)
    frames = mono[:nf * fl].reshape(nf, fl)
    frms = np.sqrt((frames ** 2).mean(axis=1))
    silent = int((frms < 1e-4).sum())
    clip = float(np.mean(np.abs(mono) > 0.999) * 100)

    print("=" * 64)
    print("file      : %s" % path)
    print("bytes     : %d" % os.path.getsize(path))
    print("sr        : %d Hz   ch: %d   backend: %s" % (sr, data.shape[1], backend))
    print("duration  : %.3f s  (%d samples)" % (dur, len(mono)))
    print("peak      : %.4f      rms: %.5f   (~%.1f dBFS)" % (
        peak, rms, 20 * np.log10(max(rms, 1e-9))))
    print("silent    : %d / %d frames (%.1f%%) @50ms" % (
        silent, nf, 100.0 * silent / nf))
    print("clipping  : %.4f %% of samples" % clip)

    verdict = []
    if dur < 0.3:
        verdict.append("TOO SHORT - probably no speech")
    if peak < 0.01:
        verdict.append("NEAR-SILENT - synthesis produced nothing audible")
    if rms > 0 and 20 * np.log10(rms) < -45:
        verdict.append("VERY QUIET")
    if clip > 0.5:
        verdict.append("CLIPPING")
    if silent > 0.7 * nf:
        verdict.append("MOSTLY SILENCE")
    print("verdict   : %s" % ("; ".join(verdict) if verdict else "OK - looks like speech"))

    # crude pitch-free envelope so a human can eyeball the rhythm
    bars = 60
    step = max(1, len(mono) // bars)
    env = [float(np.max(np.abs(mono[i * step:(i + 1) * step]))) if len(mono[i * step:(i + 1) * step]) else 0.0
           for i in range(bars)]
    mx = max(env) if max(env) > 0 else 1.0
    print("envelope  : |" + "".join(" .:-=+*#@"[min(8, int(v / mx * 8.999))] for v in env) + "|")

    if make_png:
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            fig, ax = plt.subplots(2, 1, figsize=(11, 5.5), dpi=110)
            t = np.arange(len(mono)) / sr
            ax[0].plot(t, mono, linewidth=0.5, color="#2b6cb0")
            ax[0].set_title("waveform  %s" % os.path.basename(path), fontsize=9)
            ax[0].set_xlim(0, dur)
            ax[0].grid(alpha=0.25)

            nfft = 1024
            hop = 256
            if len(mono) > nfft:
                win = np.hanning(nfft)
                frames = 1 + (len(mono) - nfft) // hop
                S = np.empty((nfft // 2 + 1, frames), dtype=np.float32)
                for i in range(frames):
                    seg = mono[i * hop:i * hop + nfft] * win
                    S[:, i] = np.abs(np.fft.rfft(seg))
                S = 20 * np.log10(np.maximum(S, 1e-8))
                ax[1].imshow(S, origin="lower", aspect="auto", cmap="magma",
                             extent=[0, dur, 0, sr / 2 / 1000.0])
                ax[1].set_ylabel("kHz")
                ax[1].set_title("spectrogram", fontsize=9)
            ax[1].set_xlabel("seconds")
            fig.tight_layout()
            out = os.path.splitext(path)[0] + "_preview.png"
            fig.savefig(out)
            plt.close(fig)
            print("preview   : %s" % out)
        except Exception as exc:
            print("preview   : FAILED (%s)" % exc)
    return dict(dur=dur, peak=peak, rms=rms, silent=silent, nf=nf, clip=clip)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wavs", nargs="+")
    ap.add_argument("--png", action="store_true", help="also render a waveform+spectrogram PNG")
    a = ap.parse_args()
    for w in a.wavs:
        report(w, a.png)
    return 0


if __name__ == "__main__":
    sys.exit(main())
