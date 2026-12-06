#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
inspect_gguf.py - read a GGUF file's header and metadata WITHOUT loading it
into llama.cpp. Verifies the download is a real GGUF (not an HTML error page),
reports architecture, quantisation, context length and the chat template.

Zero dependencies (parses the GGUF container directly).

Usage:
    python inspect_gguf.py <model.gguf> [--template-file out.txt]
"""

import argparse
import os
import struct
import sys

# GGUF metadata value type ids
UINT8, INT8, UINT16, INT16, UINT32, INT32, FLOAT32, BOOL, STRING, ARRAY, UINT64, INT64, FLOAT64 = range(13)

_SCALAR = {
    UINT8: ("<B", 1), INT8: ("<b", 1), UINT16: ("<H", 2), INT16: ("<h", 2),
    UINT32: ("<I", 4), INT32: ("<i", 4), FLOAT32: ("<f", 4), BOOL: ("<?", 1),
    UINT64: ("<Q", 8), INT64: ("<q", 8), FLOAT64: ("<d", 8),
}


class Reader:
    def __init__(self, data):
        self.d = data
        self.o = 0

    def read(self, n):
        b = self.d[self.o:self.o + n]
        self.o += n
        return b

    def u32(self):
        return struct.unpack_from("<I", self.d, self._adv(4))[0]

    def u64(self):
        return struct.unpack_from("<Q", self.d, self._adv(8))[0]

    def _adv(self, n):
        off = self.o
        self.o += n
        return off

    def string(self):
        n = self.u64()
        return self.read(n).decode("utf-8", "replace")

    def value(self, t):
        if t in _SCALAR:
            fmt, size = _SCALAR[t]
            return struct.unpack_from(fmt, self.d, self._adv(size))[0]
        if t == STRING:
            return self.string()
        if t == ARRAY:
            et = self.u32()
            n = self.u64()
            if et == STRING and n > 64:
                return "<array of %d strings>" % n
            if et == ARRAY:
                return "<array of %d arrays>" % n
            return [self.value(et) for _ in range(n)]
        return "<unknown type %d>" % t


def inspect(path, template_out=None):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        data = f.read(16 * 1024 * 1024)  # metadata lives near the front

    if data[:4] != b"GGUF":
        print("NOT A GGUF FILE. first bytes: %r" % data[:16])
        print("(if this looks like HTML, the download failed)")
        return 2

    r = Reader(data)
    magic = r.read(4)
    version = r.u32()
    n_tensors = r.u64()
    n_kv = r.u64()

    print("file      : %s" % path)
    print("size      : %.2f GB (%d bytes)" % (size / 1024 ** 3, size))
    print("magic     : %s" % magic.decode("ascii", "replace"))
    print("gguf ver  : %d" % version)
    print("tensors   : %d" % n_tensors)
    print("kv pairs  : %d" % n_kv)
    print()

    kv = {}
    for _ in range(n_kv):
        try:
            k = r.string()
            t = r.u32()
            v = r.value(t)
        except Exception as e:
            print("  (stopped reading metadata: %s)" % e)
            break
        kv[k] = v

    interesting = [
        "general.architecture", "general.name", "general.license",
        "general.file_type", "general.quantization_version",
        "general.size_label", "general.basename",
    ]
    print("--- general ---")
    for k in interesting:
        if k in kv:
            print("  %-32s %s" % (k, kv[k]))
    arch = kv.get("general.architecture", "")
    if arch:
        for suf in ("context_length", "embedding_length", "block_count",
                    "attention.head_count", "attention.head_count_kv",
                    "rope.freq_base", "vocab_size"):
            k = "%s.%s" % (arch, suf)
            if k in kv:
                print("  %-32s %s" % (k, kv[k]))
    print()

    tpl_key = "%s.chat_template" % arch
    tpl = kv.get(tpl_key)
    if tpl is None:
        # some files store it under tokenizer.chat_template
        tpl = kv.get("tokenizer.chat_template")
        tpl_key = "tokenizer.chat_template"
    if tpl:
        print("--- chat template (%s, %d chars) ---" % (tpl_key, len(str(tpl))))
        s = str(tpl)
        print("  mentions 'enable_thinking': %s" % ("enable_thinking" in s))
        print("  mentions 'think':           %s" % ("think" in s))
        print("  mentions 'im_start':        %s" % ("im_start" in s))
        if template_out:
            with open(template_out, "w", encoding="utf-8") as f:
                f.write(s)
            print("  written to: %s" % template_out)
    else:
        print("--- no chat template found in metadata ---")
    print()

    print("--- all metadata keys ---")
    for k in sorted(kv):
        if k.endswith("chat_template"):
            continue
        v = kv[k]
        if isinstance(v, list) and len(v) > 8:
            v = "%s ... (%d items)" % (v[:8], len(v))
        print("  %-44s %s" % (k, v))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gguf")
    ap.add_argument("--template-file")
    a = ap.parse_args()
    return inspect(a.gguf, a.template_file)


if __name__ == "__main__":
    sys.exit(main())
