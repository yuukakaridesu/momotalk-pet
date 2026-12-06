# -*- coding: utf-8 -*-
"""Measure which Vulkan device llama-server actually uses, and how fast.

Why this exists: the machine exposes TWO Vulkan devices -
  Vulkan0 = Radeon RX 7900 XT   (the discrete card we want)
  Vulkan1 = Radeon(TM) Graphics (the iGPU)
and the iGPU reports MORE free memory (15371 MiB vs 19653 MiB free on a larger
total). A device picker that sorts by free VRAM would choose the slow iGPU.
This script records the device list and measures decode speed, so the choice
is measured rather than assumed.

ASCII-only source.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
LLAMA = r"D:\dev\llama.cpp"
MODEL = r"D:\dev\models\llm\Qwen3-8B-Q4_K_M.gguf"
PORT = 8099
OUT = os.path.join(REPO, "core", "data", "brain", "_device_probe.md")


def run(cmd, timeout=120):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    return p.stdout or "", p.stderr or ""


def list_devices():
    out, err = run([os.path.join(LLAMA, "llama-cli.exe"), "--list-devices"])
    return (out + err).strip()


def bench(extra_args, label, log_path):
    env = dict(os.environ)
    env["PATH"] = LLAMA + os.pathsep + env.get("PATH", "")
    args = [os.path.join(LLAMA, "llama-server.exe"), "-m", MODEL,
            "--port", str(PORT), "--host", "127.0.0.1",
            "-c", "2048", "-ngl", "99", "-b", "512", "-ub", "512", "-fa", "on"] + extra_args
    log = open(log_path, "w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, env=env,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    url = "http://127.0.0.1:%d/health" % PORT
    t0 = time.time()
    ready = False
    while time.time() - t0 < 300:
        if proc.poll() is not None:
            break
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status == 200:
                    ready = True
                    break
        except Exception:
            pass
        time.sleep(0.6)
    if not ready:
        proc.terminate()
        log.close()
        return {"label": label, "ok": False, "error": "server never became ready"}

    prompt = ("<|im_start|>system\nYou are Yuuka.<|im_end|>\n"
              "<|im_start|>user\n" + ("hello " * 40) + "<|im_end|>\n"
              "<|im_start|>assistant\n<think>\n\n</think>\n\n")
    payload = {"prompt": prompt, "max_tokens": 128, "temperature": 0.5,
               "stream": False, "cache_prompt": False}
    req = urllib.request.Request("http://127.0.0.1:%d/completion" % PORT,
                                data=json.dumps(payload).encode(),
                                headers={"Content-Type": "application/json"})
    ttft = None
    t0 = time.time()
    ntok = 0
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            body = json.loads(r.read().decode("utf-8", "replace"))
        total = time.time() - t0
        content = body.get("content") or ""
        ntok = body.get("tokens_predicted") or len(content)
        tim = body.get("timings") or {}
        ttft = tim.get("prompt_ms")
        res = {"label": label, "ok": True, "total": round(total, 2),
               "tokens": ntok,
               "tps": round((ntok / total), 2) if total else None,
               "prompt_ms": tim.get("prompt_ms"),
               "prompt_per_s": tim.get("prompt_per_second"),
               "predicted_per_s": tim.get("predicted_per_second")}
    except Exception as exc:
        res = {"label": label, "ok": False, "error": str(exc)}
    proc.terminate()
    try:
        proc.wait(timeout=15)
    except Exception:
        proc.kill()
    log.close()
    # scrape which devices the server loaded onto
    txt = open(log_path, "r", encoding="utf-8", errors="replace").read()
    devs = re.findall(r"(Vulkan\d|Radeon[^\n,\]]{0,40})", txt)
    res["device_mentions"] = sorted(set(d.strip() for d in devs))[:6]
    # backend buffer sizes per device
    bufs = re.findall(r"(Vulkan\d).{0,120}?buffer size\s*=\s*([\d.]+)\s*MiB", txt, re.S)
    res["buffers"] = bufs[:8]
    return res


def main():
    devs = list_devices()
    print("=== devices ===")
    print(devs)
    results = []
    print("\n=== timing: default device selection ===")
    r1 = bench([], "default", os.path.join(os.path.dirname(OUT), "_dev_default.log"))
    print(json.dumps(r1, ensure_ascii=False, indent=2))
    results.append(r1)

    print("\n=== timing: forced Vulkan0 (dGPU) ===")
    r0 = bench(["--device", "Vulkan0"], "Vulkan0 (7900 XT)",
               os.path.join(os.path.dirname(OUT), "_dev_vk0.log"))
    print(json.dumps(r0, ensure_ascii=False, indent=2))
    results.append(r0)

    print("\n=== timing: forced Vulkan1 (iGPU) ===")
    r2 = bench(["--device", "Vulkan1"], "Vulkan1 (iGPU)",
               os.path.join(os.path.dirname(OUT), "_dev_vk1.log"))
    print(json.dumps(r2, ensure_ascii=False, indent=2))
    results.append(r2)

    L = ["# Vulkan device selection probe", "",
         "## `llama-cli --list-devices`", "", "```", devs, "```", "",
         "## timings", "",
         "| label | ok | tokens | total s | tok/s | prompt tok/s | predicted tok/s | device mentions |",
         "|---|---|---|---|---|---|---|---|"]
    for r in results:
        L.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            r.get("label"), r.get("ok"), r.get("tokens"), r.get("total"),
            r.get("tps"), r.get("prompt_per_s"), r.get("predicted_per_s"),
            ", ".join(r.get("device_mentions") or []) or "-"))
    L += ["", "## raw", "", "```json",
          json.dumps(results, ensure_ascii=False, indent=2), "```"]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print("\nwrote", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
