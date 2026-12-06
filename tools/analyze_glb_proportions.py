#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analyze_glb_proportions.py  -  Yuuka.glb 真实头身比 / 尺寸 / 网格归属实测

背景
----
`core/data/avatar/_avatar_analysis.md` 用「Neck 骨 -> Head 骨」长度当作「头长」，
算出 21.3 头身。这在 3ds Max Biped 骨架上是**错的**：Biped 的 Head 骨节点只覆盖
颅底到颅顶的一小段，不是整个头部体块。该数字不能用来判断模型是不是 Q 版。

本脚本改用**几何实测**：
  1. 解析 GLB 的 JSON + BIN chunk（零第三方依赖）
  2. 计算每个网格 primitive 在**世界空间**下的包围盒（含节点变换）
  3. 取全部顶点的世界坐标，按 Y 高度切片分析体量分布
  4. 用「颅顶 -> 下巴」的高度作为真实头长，给出真实头身比
  5. 输出全部节点世界坐标，供定位骨骼

用法：
    python analyze_glb_proportions.py <model.glb> [--out report.md] [--json out.json]
"""

import argparse
import json
import math
import os
import struct
import sys
from collections import defaultdict

# ---------------------------------------------------------------- GLB 解析


def read_glb(path):
    """返回 (gltf_json_dict, bin_bytes)。"""
    with open(path, "rb") as f:
        data = f.read()
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF":
        raise ValueError("不是 GLB 文件（magic=%r）" % magic)
    if version != 2:
        raise ValueError("只支持 glTF 2.0，实际 %d" % version)
    offset = 12
    js, binc = None, b""
    while offset < length:
        clen, ctype = struct.unpack_from("<II", data, offset)
        offset += 8
        chunk = data[offset:offset + clen]
        offset += clen
        if ctype == 0x4E4F534A:      # b'JSON'
            js = json.loads(chunk.decode("utf-8"))
        elif ctype == 0x004E4942:    # b'BIN\0'
            binc = chunk
    if js is None:
        raise ValueError("缺少 JSON chunk")
    return js, binc


# ------------------------------------------------------- 矩阵 / 变换工具

def mat_identity():
    return [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def mat_mul(a, b):
    """列主序 4x4 相乘，返回 a*b（与 glTF 一致：结果 = a 作用于 b 的结果）。"""
    out = [0.0] * 16
    for c in range(4):
        for r in range(4):
            s = 0.0
            for k in range(4):
                s += a[k * 4 + r] * b[c * 4 + k]
            out[c * 4 + r] = s
    return out


def mat_from_trs(node):
    if "matrix" in node:
        return list(node["matrix"])
    t = node.get("translation", [0.0, 0.0, 0.0])
    r = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
    s = node.get("scale", [1.0, 1.0, 1.0])
    x, y, z, w = r
    rm = [
        1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w), 0,
        2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w), 0,
        2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y), 0,
        0, 0, 0, 1,
    ]
    for c in range(3):
        for r_ in range(3):
            rm[c * 4 + r_] *= s[c]
    rm[12], rm[13], rm[14] = t[0], t[1], t[2]
    return rm


def xform_point(m, p):
    x, y, z = p
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


# ------------------------------------------------------------ 访问器读取

_CTYPE = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2),
          5125: ("I", 4), 5126: ("f", 4)}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4,
          "MAT2": 4, "MAT3": 9, "MAT4": 16}


def read_accessor(gltf, binc, idx):
    acc = gltf["accessors"][idx]
    n = acc["count"]
    ncomp = _NCOMP[acc["type"]]
    fmt, size = _CTYPE[acc["componentType"]]
    if "bufferView" not in acc:
        return [tuple([0.0] * ncomp) for _ in range(n)]
    bv = gltf["bufferViews"][acc["bufferView"]]
    base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = bv.get("byteStride") or (ncomp * size)
    out = []
    for i in range(n):
        off = base + i * stride
        out.append(struct.unpack_from("<" + fmt * ncomp, binc, off))
    return out


# --------------------------------------------------------------- 主分析

def analyze(path):
    gltf, binc = read_glb(path)
    nodes = gltf.get("nodes", [])
    meshes = gltf.get("meshes", [])
    report = {"file": path, "size_bytes": os.path.getsize(path)}

    # --- 世界矩阵：递归遍历所有 node，兼容多父（取第一个遇到的父）
    world = {}
    parent_of = {}
    for i, nd in enumerate(nodes):
        for c in nd.get("children", []):
            parent_of.setdefault(c, i)

    def world_matrix(i, seen=None):
        if i in world:
            return world[i]
        seen = seen or set()
        if i in seen:                      # 防御循环
            return mat_identity()
        seen.add(i)
        local = mat_from_trs(nodes[i])
        p = parent_of.get(i)
        m = mat_mul(world_matrix(p, seen), local) if p is not None else local
        world[i] = m
        return m

    for i in range(len(nodes)):
        world_matrix(i)

    # --- 全部顶点世界坐标 + 每网格包围盒
    all_pts = []
    mesh_boxes = {}
    for i, nd in enumerate(nodes):
        if "mesh" not in nd:
            continue
        m = world[i]
        mesh = meshes[nd["mesh"]]
        name = mesh.get("name", "mesh%d" % nd["mesh"])
        pts = []
        for prim in mesh.get("primitives", []):
            if "POSITION" not in prim.get("attributes", {}):
                continue
            for p in read_accessor(gltf, binc, prim["attributes"]["POSITION"]):
                pts.append(xform_point(m, p))
        if not pts:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        zs = [p[2] for p in pts]
        key = name if name not in mesh_boxes else "%s#node%d" % (name, i)
        mesh_boxes[key] = {
            "node": nodes[i].get("name", "node%d" % i),
            "verts": len(pts),
            "min": [min(xs), min(ys), min(zs)],
            "max": [max(xs), max(ys), max(zs)],
        }
        all_pts.extend(pts)

    if not all_pts:
        raise ValueError("没有找到任何 POSITION 顶点")

    report["mesh_boxes"] = mesh_boxes

    # --- 整体包围盒（世界空间）
    xs = [p[0] for p in all_pts]
    ys = [p[1] for p in all_pts]
    zs = [p[2] for p in all_pts]
    bbox = {"min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]}
    bbox["size"] = [bbox["max"][k] - bbox["min"][k] for k in range(3)]
    report["bbox_world"] = bbox

    # --- 判断 up 轴：高度最大的轴
    up = max(range(3), key=lambda k: bbox["size"][k])
    report["axis_up"] = "XYZ"[up]

    # --- 切片体量分布（沿 up 轴，20 层）
    Slices = 20
    lo, hi = bbox["min"][up], bbox["max"][up]
    span = hi - lo
    hist = [0] * Slices
    for p in all_pts:
        k = int((p[up] - lo) / span * Slices) if span > 0 else 0
        k = min(max(k, 0), Slices - 1)
        hist[k] += 1
    report["slice_histogram"] = {
        "axis": "XYZ"[up], "lo": lo, "hi": hi, "span": span,
        "bins": hist, "bin_height": span / Slices,
    }

    # --- 关键骨骼世界坐标
    bones = {}
    for i, nd in enumerate(nodes):
        nm = nd.get("name", "")
        if not nm:
            continue
        m = world[i]
        bones[nm] = [m[12], m[13], m[14]]
    report["bone_world"] = bones

    # --- 头身比估算
    head_joint = None
    neck_joint = None
    for k in ("Bip001 Head", "Head", "Bip001_Head"):
        if k in bones:
            head_joint = bones[k]
            break
    for k in ("Bip001 Neck", "Neck", "Bip001_Neck"):
        if k in bones:
            neck_joint = bones[k]
            break

    top = bbox["max"][up]
    bottom = bbox["min"][up]
    total_h = span

    est = {"total_height_units": total_h, "axis_up": "XYZ"[up]}
    if neck_joint is not None:
        est["neck_up_coord"] = neck_joint[up]
        est["head_top_above_neck"] = top - neck_joint[up]
        est["neck_to_ground"] = neck_joint[up] - bottom
        # 头长候选 1：颅顶 - 颈骨（Biped 的 Head 骨就在颈上方一点，
        # 所以这个量通常明显小于真实头长，仅供下界参考）
        est["head_len_lowerbound_top_minus_neck"] = top - neck_joint[up]
        est["heads_tall_using_that"] = total_h / (top - neck_joint[up]) if top > neck_joint[up] else None

    # 头长候选 2：几何法 —— 头部体块通常是最上层连续、X 横向较宽的团块。
    # 用「每层顶点的 X 宽度」找头颅与颈部的收窄点。
    widths = []
    for s in range(Slices):
        a = lo + span * s / Slices
        b = lo + span * (s + 1) / Slices
        sel = [p[0] for p in all_pts if a <= p[up] < b] if up == 1 else None
        if up == 1:
            sel = [p[0] for p in all_pts if a <= p[up] < b]
        elif up == 2:
            sel = [p[0] for p in all_pts if a <= p[up] < b]
        else:
            sel = [p[1] for p in all_pts if a <= p[up] < b]
        widths.append((max(sel) - min(sel)) if sel else 0.0)
    report["slice_width_x"] = widths

    # 从顶部往下找第一个局部极小（颈/肩收窄），作为下巴位置估计
    chin_idx = None
    for s in range(Slices - 2, 1, -1):
        if widths[s] < widths[s + 1] and widths[s] <= widths[s - 1]:
            chin_idx = s
            break
    if chin_idx is not None:
        chin_coord = lo + span * (chin_idx + 1) / Slices
        head_h = top - chin_coord
        est["chin_estimate_coord"] = chin_coord
        est["head_height_geometric"] = head_h
        est["heads_tall"] = total_h / head_h if head_h > 0 else None
    report["proportions"] = est

    # --- 贴图清单
    report["textures"] = [
        {"name": im.get("name", "image%d" % i), "mime": im.get("mimeType", "?")}
        for i, im in enumerate(gltf.get("images", []))
    ]
    report["animations"] = [
        {"name": a.get("name", "anim%d" % i), "channels": len(a.get("channels", []))}
        for i, a in enumerate(gltf.get("animations", []))
    ]
    return report


# ------------------------------------------------------------------ 输出

def to_markdown(rep):
    L = []
    A = L.append
    A("# GLB 几何实测：`%s`" % os.path.basename(rep["file"]))
    A("")
    A("> 由 `tools/analyze_glb_proportions.py` 自动生成（零第三方依赖）。")
    A("")
    B = rep["bbox_world"]
    A("## 1. 世界空间整体包围盒（已含节点变换）")
    A("")
    A("| 轴 | min | max | 尺寸 |")
    A("|---|---|---|---|")
    for k, ax in enumerate("XYZ"):
        A("| %s | %.4f | %.4f | **%.4f** |" % (ax, B["min"][k], B["max"][k], B["size"][k]))
    A("")
    A("- 判定 **up 轴 = %s**（尺寸最大轴）" % rep["axis_up"])
    A("- **全身高 = %.4f 单位**" % B["size"]["XYZ".index(rep["axis_up"])])
    A("")
    A("## 2. 各网格世界空间包围盒")
    A("")
    A("| 网格 | 节点 | 顶点数 | Y min | Y max | 高 |")
    A("|---|---|---|---|---|---|")
    for k, v in rep["mesh_boxes"].items():
        A("| `%s` | %s | %d | %.4f | %.4f | %.4f |" % (
            k, v["node"], v["verts"], v["min"][1], v["max"][1], v["max"][1] - v["min"][1]))
    A("")
    st = rep["slice_histogram"]
    A("## 3. 沿 %s 轴切片体量分布（%d 层，每层 %.4f 单位）" % (st["axis"], len(st["bins"]), st["bin_height"]))
    A("")
    A("| 层 | 高度区间 | 顶点数 | X 宽度 |")
    A("|---|---|---|---|")
    lo, bh = st["lo"], st["bin_height"]
    for i, cnt in enumerate(st["bins"]):
        w = rep["slice_width_x"][i]
        A("| %d | %.3f ~ %.3f | %d | %.4f |" % (i, lo + i * bh, lo + (i + 1) * bh, cnt, w))
    A("")
    pr = rep["proportions"]
    A("## 4. 头身比")
    A("")
    A("- 全身高：**%.4f 单位**" % pr["total_height_units"])
    if "head_len_lowerbound_top_minus_neck" in pr:
        v = pr["head_len_lowerbound_top_minus_neck"]
        A("- 颅顶 − 颈骨 = %.4f 单位（**下界**，Biped 的 Head 骨节点不覆盖整个头部）" % v)
        if pr.get("heads_tall_using_that"):
            A("  - 若误当作头长 → %.1f 头身（**这就是 _avatar_analysis.md 的 21.3 头身的来源，不可用**）"
              % pr["heads_tall_using_that"])
    if "heads_tall" in pr:
        A("- 几何法下巴位置 %.4f，头高 **%.4f 单位**" % (pr["chin_estimate_coord"], pr["head_height_geometric"]))
        A("- ✅ **真实头身比 ≈ %.1f 头身**" % pr["heads_tall"])
        A("  - 判定：%s" % ("**Q 版 / SD（2–3 头身）**" if pr["heads_tall"] <= 3.6
                            else ("半 Q 版（3.5–5 头身）" if pr["heads_tall"] <= 5.5 else "**等身比例（≥5.5 头身）**")))
    A("")
    A("## 5. 关键骨骼世界坐标")
    A("")
    A("| 骨骼 | X | Y | Z |")
    A("|---|---|---|---|")
    for k in ("Bip001 Pelvis", "Bip001 Spine", "Bip001 Spine1", "Bip001 Neck", "Bip001 Head",
              "Bip001 L Foot", "Bip001 R Foot"):
        if k in rep["bone_world"]:
            c = rep["bone_world"][k]
            A("| `%s` | %.4f | %.4f | %.4f |" % (k, c[0], c[1], c[2]))
    A("")
    A("## 6. 动画与贴图")
    A("")
    A("- 动画 %d 条；贴图 %d 张" % (len(rep["animations"]), len(rep["textures"])))
    A("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("glb")
    ap.add_argument("--out", default=None, help="写 Markdown 报告")
    ap.add_argument("--json", default=None, help="写原始 JSON")
    a = ap.parse_args()

    rep = analyze(a.glb)
    md = to_markdown(rep)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(md)
        print("wrote %s" % a.out)
    else:
        print(md)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
        print("wrote %s" % a.json)


if __name__ == "__main__":
    main()
