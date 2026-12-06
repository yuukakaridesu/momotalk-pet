#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
inspect_glb.py — 解析 .glb 模型文件结构，输出可读报告（M0/S4 用）

回答这几个对桌宠至关重要的问题：
  1. 是普通 glTF/GLB，还是 VRM？（VRM 有标准表情名与 humanoid 骨骼，会省很多事）
  2. 有骨骼蒙皮吗？（没有骨骼就只能当静态摆件）
  3. 有动画吗？几段、多长、叫什么名字？
  4. 有 BlendShape / morph target 吗？叫什么名字？（决定表情与口型能不能做）
  5. 贴图是内嵌还是外链？体积多大？
  6. 模型大致尺寸（判断是不是二头身 SD）

只依赖标准库。用法：
    python tools/inspect_glb.py <模型.glb> [--out 报告.md]
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path


def read_glb(path: Path):
    data = path.read_bytes()
    if len(data) < 12:
        raise ValueError("文件太小，不是 GLB")
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF":
        raise ValueError(f"magic 不是 glTF，而是 {magic!r}")
    chunks = []
    off = 12
    while off + 8 <= min(total, len(data)):
        clen, ctype = struct.unpack_from("<I4s", data, off)
        body = data[off + 8: off + 8 + clen]
        chunks.append((ctype, body))
        off += 8 + clen
    gltf = None
    bin_len = 0
    for ctype, body in chunks:
        if ctype == b"JSON":
            gltf = json.loads(body.decode("utf-8"))
        elif ctype.rstrip(b"\x00") == b"BIN":
            bin_len = len(body)
    if gltf is None:
        raise ValueError("没有找到 JSON chunk")
    return version, total, gltf, bin_len, chunks


def human(n: int | float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("glb")
    ap.add_argument("--out", default=None)
    ai = ap.parse_args()

    path = Path(ai.glb)
    if not path.is_file():
        print(f"ERROR: not found: {path}")
        return 2
    out_path = Path(ai.out) if ai.out else path.with_name("_glb_report.md")

    version, total, g, bin_len, chunks = read_glb(path)
    L: list[str] = []
    A = L.append

    A(f"# GLB 模型结构报告：`{path.name}`")
    A("")
    A(f"- 文件大小：{human(path.stat().st_size)}")
    A(f"- glTF 容器版本：**{version}**")
    A(f"- 声明的总长度：{human(total)}；BIN chunk 实际大小：{human(bin_len)}")
    A(f"- chunk 数：{len(chunks)}（类型：{', '.join(repr(c[0]) for c in chunks)}）")
    A("")

    asset = g.get("asset", {})
    A("## 1. 来源信息")
    A("")
    A(f"- `generator`：**{asset.get('generator', '(未标注)')}**")
    A(f"- `version`：{asset.get('version')}")
    if asset.get("copyright"):
        A(f"- `copyright`：{asset['copyright']}")
    A("")

    ext_used = g.get("extensionsUsed", [])
    ext_req = g.get("extensionsRequired", [])
    A("## 2. 扩展（判断是否 VRM 的关键）")
    A("")
    A(f"- `extensionsUsed`：{ext_used or '（无）'}")
    A(f"- `extensionsRequired`：{ext_req or '（无）'}")
    top_ext = list((g.get("extensions") or {}).keys())
    A(f"- 顶层 `extensions`：{top_ext or '（无）'}")
    A("")

    is_vrm0 = "VRM" in top_ext
    is_vrm1 = "VRMC_vrm" in top_ext
    if is_vrm1:
        A("> ✅ **这是 VRM 1.0 模型**（`VRMC_vrm`）。有标准表情名（`happy/angry/sad/relaxed/surprised/aa/ih/ou/ee/oh/blink/...`）"
          "与 humanoid 骨骼映射 —— 表情、口型、动作都能直接用现成工具链。")
    elif is_vrm0:
        A("> ✅ **这是 VRM 0.x 模型**（`VRM`）。有 `BlendShapeMaster` 与 humanoid 骨骼。"
          "注意 0.x 的朝向是 **+Z 正面**（three-vrm 会自动处理），表情名是 `Joy/Angry/Sorrow/Fun/...`。")
    else:
        A("> ⚠️ **这不是 VRM，是普通 glTF/GLB。** 没有标准表情名与 humanoid 骨骼约定，"
          "表情/口型/动作需要按**实际的 morph target 名与骨骼名**逐个适配。")
    A("")

    # ---- VRM 细节 ----
    if is_vrm1 or is_vrm0:
        A("### VRM 细节")
        A("")
        if is_vrm1:
            v = g["extensions"]["VRMC_vrm"]
            A(f"- specVersion：{v.get('specVersion')}")
            meta = v.get("meta", {})
            for k in ("name", "version", "authors", "licenseUrl", "avatarPermission",
                      "commercialUsage", "creditNotation", "allowRedistribution", "modification"):
                if k in meta:
                    A(f"- meta.{k}：{meta[k]}")
            exp = (v.get("expressions") or {}).get("preset") or {}
            if exp:
                A(f"- 预设表情：{sorted(exp.keys())}")
            hb = (v.get("humanoid") or {}).get("humanBones") or {}
            if hb:
                A(f"- humanoid 骨骼数：**{len(hb)}** → {sorted(hb.keys())[:12]} ...")
            A(f"- 是否有 lookAt 配置：{'lookAt' in v}")
        else:
            v = g["extensions"]["VRM"]
            A(f"- specVersion：{v.get('specVersion')}")
            meta = v.get("meta", {})
            for k in ("title", "author", "licenseName", "otherPermissionUrl", "allowedUserName"):
                if k in meta:
                    A(f"- meta.{k}：{meta[k]}")
            bsm = ((v.get("blendShapeMaster") or {}).get("blendShapeGroups")) or []
            A(f"- BlendShapeGroup 数：{len(bsm)}")
            if bsm:
                A(f"- 表情名：{[x.get('presetName') or x.get('name') for x in bsm]}")
            hb = ((v.get("humanoid") or {}).get("humanBones")) or []
            A(f"- humanoid 骨骼数：**{len(hb)}**")
        A("")

    # ---- 计数 ----
    A("## 3. 总体计数")
    A("")
    counts = {k: len(g.get(k, []) or []) for k in
              ("scenes", "nodes", "meshes", "materials", "textures", "images",
               "animations", "skins", "cameras", "accessors", "bufferViews")}
    A("| 项目 | 数量 |")
    A("|---|---|")
    for k, v in counts.items():
        flag = ""
        if k == "animations" and v == 0:
            flag = " ⚠️ 没有动画"
        if k == "skins" and v == 0:
            flag = " ⚠️ 没有骨骼蒙皮"
        A(f"| {k} | {v}{flag} |")
    A("")

    # ---- 骨骼 ----
    A("## 4. 骨骼 / 蒙皮")
    A("")
    if g.get("skins"):
        for i, sk in enumerate(g["skins"]):
            A(f"- skin[{i}] 名称：`{sk.get('name', '')}`，**关节数 {len(sk.get('joints', []))}**，"
              f"skeleton 根节点：{sk.get('skeleton')}")
        joint_names = []
        for sk in g["skins"]:
            for j in sk.get("joints", []):
                nm = (g["nodes"][j] or {}).get("name")
                if nm:
                    joint_names.append(nm)
        A(f"- 骨骼名样例（前 40）：")
        A(f"  `{', '.join(joint_names[:40])}`")
    else:
        A("⚠️ **没有任何 skin —— 模型没有骨骼蒙皮，只能作为静态模型展示，无法做动作动画。**")
    A("")

    # ---- 网格与 morph target ----
    A("## 5. 网格 / Morph Target（表情与口型的基础）")
    A("")
    total_targets = 0
    target_names_all: list[str] = []
    for i, mesh in enumerate(g.get("meshes", [])):
        prims = mesh.get("primitives", [])
        tgt = max((len(p.get("targets", []) or []) for p in prims), default=0)
        total_targets += tgt
        names = (mesh.get("extras") or {}).get("targetNames") or []
        if names:
            target_names_all.extend(names)
        vtx = 0
        for p in prims:
            ai_ = p.get("attributes", {}).get("POSITION")
            if ai_ is not None:
                vtx += g["accessors"][ai_].get("count", 0)
        A(f"- `{mesh.get('name', f'mesh{i}')}`：{len(prims)} 个 primitive，"
          f"约 {vtx} 顶点，**morph target 数 {tgt}**"
          + (f"，名称：{names}" if names else ""))
    A("")
    A(f"**合计 morph target 数：{total_targets}**"
      + ("（⚠️ 为 0 —— 没有 BlendShape，无法做口型与表情，只能整体换模型或做骨骼级表情）" if total_targets == 0 else ""))
    if target_names_all:
        A("")
        A(f"**全部 morph target 名**：`{', '.join(sorted(set(target_names_all)))}`")
    A("")

    # ---- 动画 ----
    A("## 6. 动画")
    A("")
    anims = g.get("animations", []) or []
    if not anims:
        A("⚠️ **模型不含任何动画。** 需要自己准备（VRMA / Mixamo 重定向 / 手写骨骼关键帧）。")
    else:
        A("| # | 名称 | 通道数 | 时长(秒) |")
        A("|---|---|---|---|")
        for i, an in enumerate(anims):
            dur = 0.0
            for s in an.get("samplers", []):
                acc = g["accessors"][s["input"]]
                if acc.get("max"):
                    dur = max(dur, float(acc["max"][0]))
            A(f"| {i} | `{an.get('name', '')}` | {len(an.get('channels', []))} | {dur:.2f} |")
    A("")

    # ---- 材质与贴图 ----
    A("## 7. 材质与贴图")
    A("")
    mats = g.get("materials", []) or []
    A(f"- 材质数：{len(mats)}")
    for i, mt in enumerate(mats[:12]):
        pbr = mt.get("pbrMetallicRoughness", {})
        has_tex = "baseColorTexture" in pbr
        ext = list((mt.get("extensions") or {}).keys())
        A(f"  - `{mt.get('name', f'mat{i}')}`｜baseColor贴图:{'✓' if has_tex else '✗'}"
          f"｜transparent:{mt.get('alphaMode', 'OPAQUE')}｜doubleSided:{mt.get('doubleSided', False)}"
          + (f"｜ext:{ext}" if ext else ""))
    A("")
    imgs = g.get("images", []) or []
    A(f"- 贴图数：{len(imgs)}")
    total_img = 0
    for i, im in enumerate(imgs[:20]):
        if "bufferView" in im:
            bv = g["bufferViews"][im["bufferView"]]
            sz = bv.get("byteLength", 0)
            total_img += sz
            A(f"  - `{im.get('name', f'img{i}')}`｜{im.get('mimeType', '?')}｜{human(sz)}｜内嵌")
        else:
            A(f"  - `{im.get('name', f'img{i}')}`｜**外链**：{im.get('uri')}")
    A(f"- 内嵌贴图合计：{human(total_img)}")
    A("")

    # ---- 尺寸估计 ----
    A("## 8. 尺寸估计（判断是否 SD 二头身）")
    A("")
    import math
    gmin = [math.inf] * 3
    gmax = [-math.inf] * 3
    for mesh in g.get("meshes", []):
        for p in mesh.get("primitives", []):
            ai_ = p.get("attributes", {}).get("POSITION")
            if ai_ is None:
                continue
            acc = g["accessors"][ai_]
            if acc.get("min") and acc.get("max"):
                for k in range(3):
                    gmin[k] = min(gmin[k], float(acc["min"][k]))
                    gmax[k] = max(gmax[k], float(acc["max"][k]))
    if gmin[0] != math.inf:
        size = [gmax[k] - gmin[k] for k in range(3)]
        A(f"- 所有网格 POSITION 的**局部空间**包围盒（未含节点变换）：")
        A(f"  - min = ({gmin[0]:.3f}, {gmin[1]:.3f}, {gmin[2]:.3f})")
        A(f"  - max = ({gmax[0]:.3f}, {gmax[1]:.3f}, {gmax[2]:.3f})")
        A(f"  - 尺寸 = ({size[0]:.3f}, {size[1]:.3f}, {size[2]:.3f})"
          f" → **高 {size[1]:.3f} 单位**（若为米，则约 {size[1]*100:.1f} cm）")
        A("")
        A("> ⚠️ 这只是局部包围盒，**未乘节点变换**。真实世界尺寸需在渲染器里量。"
          "判断是否 Q 版应看**头身比**：")
        A("> - 等身（正常比例）≈ 6–7 头身")
        A("> - **SD / Q 版 ≈ 2–3 头身**（正是你要的）")
    else:
        A("（未能从 accessor 读到包围盒）")
    A("")

    A("## 9. 场景根节点")
    A("")
    scene = g.get("scenes", [{}])[g.get("scene", 0)] if g.get("scenes") else {}
    for idx in scene.get("nodes", []):
        nd = g["nodes"][idx]
        A(f"- `{nd.get('name', f'node{idx}')}`｜scale={nd.get('scale')}｜"
          f"rotation={nd.get('rotation')}｜children={len(nd.get('children', []) or [])}")
    A("")

    # ---- 结论 ----
    A("## 10. 对桌宠的结论")
    A("")
    checks = [
        ("有骨骼蒙皮（能做动作）", bool(g.get("skins"))),
        ("有动画数据（有待机动作）", bool(g.get("animations"))),
        ("有 BlendShape（能做口型/表情）", total_targets > 0),
        ("是 VRM（有标准表情名与 humanoid）", is_vrm0 or is_vrm1),
        ("贴图内嵌（单文件即可分发）", all("bufferView" in im for im in imgs) if imgs else False),
    ]
    for label, ok in checks:
        A(f"- {'✅' if ok else '❌'} {label}")
    A("")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(L), encoding="utf-8")

    print("=" * 72)
    print("inspect_glb.py done")
    print(f"  file            : {path.name}  ({human(path.stat().st_size)})")
    print(f"  generator       : {asset.get('generator', '(none)')}")
    print(f"  is VRM 1.0      : {is_vrm1}")
    print(f"  is VRM 0.x      : {is_vrm0}")
    print(f"  nodes / meshes  : {counts['nodes']} / {counts['meshes']}")
    print(f"  skins           : {counts['skins']}")
    print(f"  animations      : {counts['animations']}")
    print(f"  morph targets   : {total_targets}")
    print(f"  materials/images: {counts['materials']} / {counts['images']}")
    print(f"  report          : {out_path}")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
