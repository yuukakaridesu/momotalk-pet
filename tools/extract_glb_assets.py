#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extract_glb_assets.py — 从 GLB 里提取贴图、映射「网格→材质→贴图」、并估算头身比。

用途：在不安装任何渲染器的前提下，回答「这个模型能不能做口型/表情」以及
「它到底是不是 SD 二头身」。

产出：
  <outdir>/textures/*.png          全部内嵌贴图
  <outdir>/_mouth_sheet.png        把 7 张嘴部贴图放大拼成对比图（人工看口型）
  <outdir>/_avatar_analysis.md     结构报告

依赖：Pillow（本机 bundled Python 已带），numpy 可选。
"""
from __future__ import annotations

import argparse
import json
import math
import struct
from pathlib import Path

from PIL import Image, ImageDraw

# ---------------------------------------------------------------------------
# GLB 读取
# ---------------------------------------------------------------------------

def read_glb(path: Path):
    data = path.read_bytes()
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF":
        raise ValueError("不是 GLB 文件")
    g = None
    binc = b""
    off = 12
    while off + 8 <= min(total, len(data)):
        clen, ctype = struct.unpack_from("<I4s", data, off)
        body = data[off + 8: off + 8 + clen]
        if ctype == b"JSON":
            g = json.loads(body.decode("utf-8"))
        elif ctype.rstrip(b"\x00") == b"BIN":
            binc = body
        off += 8 + clen
    return g, binc


def mat_from_node(nd: dict):
    """由 glTF node 的 TRS 或 matrix 构造 4x4（行主序，便于用 @ 连乘）。"""
    if "matrix" in nd:
        m = nd["matrix"]  # column-major
        return [[m[0], m[4], m[8], m[12]],
                [m[1], m[5], m[9], m[13]],
                [m[2], m[6], m[10], m[14]],
                [m[3], m[7], m[11], m[15]]]
    t = nd.get("translation", [0, 0, 0])
    q = nd.get("rotation", [0, 0, 0, 1])
    s = nd.get("scale", [1, 1, 1])
    x, y, z, w = q
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    r = [[1 - 2 * (yy + zz), 2 * (xy - wz), 2 * (xz + wy)],
         [2 * (xy + wz), 1 - 2 * (xx + zz), 2 * (yz - wx)],
         [2 * (xz - wy), 2 * (yz + wx), 1 - 2 * (xx + yy)]]
    return [[r[i][j] * s[j] for j in range(3)] + [t[i]] for i in range(3)] + [[0, 0, 0, 1]]


def matmul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("glb")
    ap.add_argument("--outdir", required=True)
    ai = ap.parse_args()

    g, binc = read_glb(Path(ai.glb))
    out = Path(ai.outdir)
    tex_dir = out / "textures"
    tex_dir.mkdir(parents=True, exist_ok=True)

    L: list[str] = []
    A = L.append

    # ---- 1. 提取贴图 ----
    A("# 优香 GLB 资产分析（自动生成）")
    A("")
    A("## 1. 内嵌贴图提取")
    A("")
    images = g.get("images", []) or []
    saved: list[tuple[str, Path, int]] = []
    for i, im in enumerate(images):
        name = im.get("name") or f"image_{i}"
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
        if "bufferView" in im:
            bv = g["bufferViews"][im["bufferView"]]
            start = bv.get("byteOffset", 0)
            blob = binc[start:start + bv["byteLength"]]
        elif "uri" in im and im["uri"].startswith("data:"):
            import base64
            blob = base64.b64decode(im["uri"].split(",", 1)[1])
        else:
            continue
        p = tex_dir / f"{i:02d}_{safe}.png"
        p.write_bytes(blob)
        saved.append((name, p, len(blob)))
    A(f"共提取 **{len(saved)}** 张贴图到 `textures/`：")
    A("")
    A("| 文件名 | 名称 | 大小 |")
    A("|---|---|---|")
    for name, p, sz in saved:
        A(f"| `{p.name}` | {name} | {sz:,} B |")
    A("")

    # ---- 2. 网格 → 材质 → 贴图 映射 ----
    A("## 2. 网格 → 材质 → 贴图 映射")
    A("")
    textures = g.get("textures", []) or []
    materials = g.get("materials", []) or []

    def tex_name(ti):
        if ti is None or ti >= len(textures):
            return None
        src = textures[ti].get("source")
        if src is None or src >= len(images):
            return None
        return images[src].get("name") or f"image_{src}"

    A("| 网格 | primitive | 材质 | baseColor 贴图 | alphaMode |")
    A("|---|---|---|---|---|")
    for mi, mesh in enumerate(g.get("meshes", [])):
        for pi, prim in enumerate(mesh.get("primitives", [])):
            mat = materials[prim["material"]] if prim.get("material") is not None else {}
            pbr = mat.get("pbrMetallicRoughness", {})
            bc = pbr.get("baseColorTexture", {}).get("index")
            A(f"| `{mesh.get('name')}` | {pi} | `{mat.get('name')}` | {tex_name(bc) or '—'} | {mat.get('alphaMode', 'OPAQUE')} |")
    A("")

    # ---- 3. 嘴部贴图对比图 ----
    A("## 3. 嘴部贴图对比图")
    A("")
    mouth_imgs = [s for s in saved if "Mouth" in s[0]]
    if mouth_imgs:
        scale, pad, label_h = 6, 8, 18
        thumbs = []
        for name, p, _ in mouth_imgs:
            try:
                im = Image.open(p).convert("RGBA")
            except Exception:
                continue
            im = im.resize((max(1, im.width * scale), max(1, im.height * scale)), Image.NEAREST)
            thumbs.append((name, im))
        if thumbs:
            w = sum(t[1].width for t in thumbs) + pad * (len(thumbs) + 1)
            h = max(t[1].height for t in thumbs) + pad * 2 + label_h
            sheet = Image.new("RGBA", (w, h), (40, 40, 48, 255))
            d = ImageDraw.Draw(sheet)
            x = pad
            for name, im in thumbs:
                sheet.alpha_composite(im, (x, pad + label_h))
                d.text((x, 3), name[:22], fill=(230, 230, 230, 255))
                x += im.width + pad
            sheet_path = out / "_mouth_sheet.png"
            sheet.save(sheet_path)
            A(f"已生成嘴部贴图对比图：`{sheet_path.name}`（{len(thumbs)} 张，放大 {scale} 倍）。")
            A("")
            A("顺序：" + " → ".join(n for n, _ in thumbs))
    else:
        A("（未发现名称含 Mouth 的贴图）")
    A("")

    # ---- 4. 骨架世界坐标与头身比 ----
    A("## 4. 骨架分析与头身比估算")
    A("")
    nodes = g.get("nodes", [])
    parent = {}
    for i, nd in enumerate(nodes):
        for c in nd.get("children", []) or []:
            parent[c] = i

    def world(i):
        m = mat_from_node(nodes[i])
        p = parent.get(i)
        while p is not None:
            m = matmul(mat_from_node(nodes[p]), m)
            p = parent.get(p)
        return m

    name_to_idx = {}
    for i, nd in enumerate(nodes):
        nm = nd.get("name")
        if nm and nm not in name_to_idx:
            name_to_idx[nm] = i

    key_bones = ["Bip001 Pelvis", "Bip001 Spine", "Bip001 Spine1", "Bip001 Neck",
                 "Bip001 Head", "Bip001 L Foot", "Bip001 R Foot", "Bip001 L Toe0", "Bip001 R Toe0"]
    A("| 骨骼 | 世界坐标 (x, y, z) |")
    A("|---|---|")
    pos = {}
    for b in key_bones:
        if b in name_to_idx:
            m = world(name_to_idx[b])
            pos[b] = (m[0][3], m[1][3], m[2][3])
            A(f"| `{b}` | ({m[0][3]:.4f}, {m[1][3]:.4f}, {m[2][3]:.4f}) |")
        else:
            A(f"| `{b}` | *(不存在)* |")
    A("")

    # 判断哪根轴是"上"
    if "Bip001 Head" in pos and "Bip001 Pelvis" in pos:
        delta = [pos["Bip001 Head"][k] - pos["Bip001 Pelvis"][k] for k in range(3)]
        up_axis = max(range(3), key=lambda k: abs(delta[k]))
        axis_name = "XYZ"[up_axis]
        A(f"- 头与骨盆的最大位移轴 = **{axis_name} 轴**（位移 {delta[up_axis]:.4f}）"
          f" → 模型是 **{'Y-up' if up_axis == 1 else ('Z-up' if up_axis == 2 else 'X-up')}**")
        if up_axis == 2:
            A("  - ⚠️ three.js 是 Y-up，载入后需要绕 X 轴旋转 **-90°**（`model.rotation.x = -Math.PI/2`）")
        A("")

    if "Bip001 Head" in pos and ("Bip001 L Toe0" in pos or "Bip001 L Foot" in pos):
        foot = pos.get("Bip001 L Toe0") or pos.get("Bip001 L Foot")
        head = pos["Bip001 Head"]
        pelvis = pos.get("Bip001 Pelvis", (0.0, 0.0, 0.0))
        k = max(range(3), key=lambda a: abs(head[a] - pelvis[a]))   # 复用上面的"上"轴判定
        total = head[k] - foot[k]
        # 头骨长度 ≈ Head 到 Neck 的距离
        head_len = None
        if "Bip001 Neck" in pos:
            head_len = math.dist(pos["Bip001 Neck"], head)
        A(f"- 地面(脚尖)到头部骨骼的垂直距离：**{total:.4f}** 单位")
        if head_len:
            # 头顶还要再加约一个头骨长度（Head 骨骼通常从颈到头骨中心）
            est_h = total + head_len * 0.6
            ratio = est_h / head_len
            A(f"- 头骨长度（Neck→Head）：**{head_len:.4f}** 单位")
            A(f"- 估算全身高 ≈ {est_h:.4f} 单位 → **头身比 ≈ {ratio:.1f} 头身**")
            A("")
            if ratio <= 3.6:
                A(f"  > ✅ **{ratio:.1f} 头身 = 典型的 SD / Q 版**，正是你要的。")
            elif ratio <= 4.8:
                A(f"  > 🟡 {ratio:.1f} 头身 = 半 Q 版（介于等身与 SD 之间）。")
            else:
                A(f"  > ⚠️ {ratio:.1f} 头身 = 接近等身比例。")
    A("")

    # ---- 5. 嘴部网格与 morph ----
    A("## 5. 嘴部网格与 morph target（口型机制判断）")
    A("")
    for mesh in g.get("meshes", []):
        nm = mesh.get("name", "")
        if "Mouth" not in nm:
            continue
        tgt = max((len(p.get("targets", []) or []) for p in mesh.get("primitives", [])), default=0)
        A(f"- `{nm}`：morph target 数 = {tgt}")
    A("")
    A("> **判读**：每个嘴部网格各带 1 个 morph target，且共有 7 张嘴部贴图 —— 这与 Blue Archive 的")
    A("> SD 小人实现方式一致：**用「切换嘴型网格 + 该网格的 morph 权重」做口型**，而不是用一套连续 BlendShape。")
    A("> 因此程序化口型的实现方式是：**显示其中一个嘴部网格（其余隐藏）+ 驱动它的 morph 权重 0→1 表示张嘴幅度**。")
    A("")
    A("## 6. 注意点")
    A("")
    A("- 模型**不是 VRM**，没有标准表情名 → 所有表情/口型都要按**实际网格名与 morph 名**适配")
    A("- 骨架是 **3ds Max Biped 命名**（`Bip001 ...`）→ 好处是**通用性好**，将来接 Mixamo/自制动作用重定向可行")
    A("- 含 `bone_skirt*`（裙摆）与 `bone_hair_*`（头发）骨骼 → 有物理/摆动需求")
    A("- 模型自带 `Yuuka_Original_Calculator`（计算器）、`_Weapon`（双持 SMG）、`_Halo`（光环）→ 可开关显示")

    (out / "_avatar_analysis.md").write_text("\n".join(L), encoding="utf-8")
    print("=" * 72)
    print("extract_glb_assets.py done")
    print(f"  textures saved : {len(saved)}")
    print(f"  output dir     : {out}")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
