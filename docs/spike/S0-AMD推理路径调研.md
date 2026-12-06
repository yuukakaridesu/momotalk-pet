# S0 · AMD 显卡推理路径调研（风险 R1 的前置侦察）

> 文档状态：v0.1 ｜ 2026-10-14
> 性质：**M0/S1 的前置调研笔记**。目的是在动手装环境之前，先确定 RX 7900 XT 上"哪条推理路径是官方支持的"。
> 关联：[01 环境](./../01-环境现状与准备清单.md) · [03 选型](./../03-技术选型与决策记录.md) · [06 路线图](./../06-实施路线图与里程碑.md) · [07 风险 R1](./../07-风险清单与未决问题.md)

---

## 1. 结论速览

> **关键结论：在 RX 7900 XT 上，官方支持的 GPU 推理路径是「WSL2 + ROCm」，而不是「Windows 原生 ROCm」。**

| 路径 | RX 7900 XT 官方支持 | 依据 | 评价 |
|---|---|---|---|
| **Windows 原生 PyTorch + ROCm 7.1.1** | ❌ **未列入**（只列 RX 7900 **XTX**、W7900 等） | [AMD Windows 支持矩阵](https://rocm.docs.amd.com/projects/radeon-ryzen/en/docs-7.1.1/docs/compatibility/compatibilityrad/windows/windows_compatibility.html) | ⚠️ 同架构（gfx1100）**很可能能跑，但属"官方未认证"** |
| **WSL2 + ROCm 6.4.2** | ✅ **明确列出 RX 7900 XT** | [AMD WSL 支持矩阵](https://rocm.docs.amd.com/projects/radeon-ryzen/en/docs-7.1.1/docs/compatibility/compatibilityrad/wsl/wsl_compatibility.html) | ✅ **推荐路径** |
| **DirectML / ONNX Runtime DirectML** | 架构无关，可用 | — | 🟡 可用但算子覆盖与性能不稳定，适合"轻量模型" |
| **CPU 推理** | — | — | 🟡 兜底方案，Ryzen 7 9700X 性能尚可 |
| **ZLUDA（CUDA 翻译层）** | 非官方 | — | 🟠 不稳定，最后手段 |

---

## 2. 详细依据

### 2.1 Windows 原生：支持的显卡列表里**没有 7900 XT**

AMD 官方文档（ROCm 7.1.1，Windows）给出的 GPU 支持矩阵：

| ROCm 版本 | 支持的架构 | 支持的显卡 |
|---|---|---|
| 7.1.1 | gfx1201 / gfx1200 / gfx1100 | RX 9070、RX 9070 XT、Radeon AI PRO R9700、RX 9060 XT、**RX 7900 XTX**、PRO W7900、PRO W7900 Dual Slot |

**观察**：
- 支持矩阵里出现的是 **RX 7900 XTX**，我们的机器是 **RX 7900 XT**。
- 但两者都是 **gfx1100（Navi 31）** 架构，ROCm 编译目标相同。因此 7900 XT **大概率能跑**，只是 AMD 没有把它列进认证清单（通常是市场定位而非技术限制）。
- ⚠️ **这是一个必须实测的点，不能想当然。** 若失败，就要考虑 WSL 路径或强制指定 `HSA_OVERRIDE_GFX_VERSION=11.0.0`。

同时注意框架版本约束：

| PyTorch | ROCm | **Python** |
|---|---|---|
| 2.9 | 7.1.1 | **3.12** |

> ⚠️ **这条修正了 [01 文档](./../01-环境现状与准备清单.md) 中"装 Python 3.11"的建议**：
> 若走 Windows 原生 ROCm 路线，官方 wheel 对应 **Python 3.12**。
> 具体装哪个版本，取决于最终选定的推理路径（见 §4 决策）。**先定路径，再定 Python 版本。**

### 2.2 WSL2：**明确支持 RX 7900 XT** ✅

AMD 官方文档（WSL 支持矩阵，ROCm 6.4.2）给出的 GPU 支持列表**包含 `AMD Radeon RX 7900 XT`**（同列还有 RX 7900 XTX、7900 GRE、7800 XT、W7800 等）。

前置条件：

| 项目 | 要求 |
|---|---|
| 操作系统 | **Ubuntu 24.04.2 Desktop (HWE)** 或 **Ubuntu 22.04 / 22.04 LTS** |
| WSL 内核 | WSL2-Linux-Kernel 5.15 |
| Windows 侧驱动 | **AMD Software: Adrenalin Edition 25.8.1 for WSL2**（专用驱动，不是普通 Adrenalin） |
| Linux 侧 | Radeon Software for Linux 22.04 / 24.04 / 25.10.1 for WSL |

框架支持（WSL + ROCm 6.4.2）：

| 框架 | 版本 | 状态 |
|---|---|---|
| PyTorch | **2.6.0 + ROCm 6.4.2** | ✅ 官方生产支持 |
| PyTorch | 2.8 / nightly + ROCm 6.4 | 🟡 存在但 AMD 未充分测试 |
| PyTorch | 2.7 stable | ❌ **不支持 Radeon 7000 系列** |
| ONNX Runtime | **1.21 + ROCm 6.4.2** | ✅ 官方生产支持 |
| TensorFlow | 2.18.1 | ✅ |
| Triton | 3.0.0 | ✅ |

支持的数据类型：FP32 / FP16 / 混合精度 / INT8。

> 💡 **`PyTorch 2.6.0 + ROCm 6.4.2` 是当前 WSL 路径上的"甜点组合"**。选定这个组合可以避开版本坑。
> ⚠️ 注意 **PyTorch 2.7 明确不支持 Radeon 7000 系列** —— 这是一个很容易踩的坑（很多教程默认装最新版）。

---

## 3. 对架构的影响：一个重要的设计问题

如果 GPU 推理必须跑在 WSL2 里，而**桌宠窗口必须在 Windows 上**，那么架构需要调整：

```
方案 A：全部原生 Windows
  Core(Python/Windows) ── 推理用 DirectML 或 CPU
  ✅ 部署简单（单一环境）      ❌ 性能/兼容性不确定，PyTorch 生态支持差

方案 B：全部在 WSL2，Windows 只做显示
  WSL2: Core + TTS + ASR ──localhost──▶ Windows: Shell
  ✅ 拿到官方 ROCm 支持        ❌ WSLg 音频延迟；麦克风设备透传麻烦

方案 C：混合（推荐先验证）
  Windows: Core(编排/对话/记忆/服务器) + Shell(桌宠) + Console
  WSL2   : 推理服务(TTS/ASR) ── localhost HTTP/gRPC ──▶ Windows
  ✅ GPU 重的部分拿到官方支持，编排与显示留在原生 Windows
  ✅ 音频设备访问留在 Windows（避免 WSLg 音频问题）
  ❌ 多一层进程与通信（但只是本地 socket，开销小）
```

> **建议：优先验证方案 C 的可行性，同时并行试方案 B 的音频链路。**
> 方案 C 的一个额外好处：推理服务可以独立重启/换模型，不影响桌宠窗口。
> ⚠️ 注意 WSL2 ↔ Windows 的 localhost 互通：Windows 访问 WSL2 的服务需要端口转发（WSL2 有 localhost 转发机制，但**方向和历史版本有关，必须实测**）。

---

## 4. M0/S1 的实测顺序（建议）

按"代价从低到高"排，每步都有明确的通过/失败判定：

| 步骤 | 做什么 | 通过判定 | 大概耗时 |
|---|---|---|---|
| **1** | 装 WSL2 + Ubuntu 22.04，装 Adrenalin 25.8.1 for WSL2，装 `torch 2.6.0+rocm6.4.2` | `torch.cuda.is_available() == True` 且 `torch.cuda.get_device_name()` 返回 7900 XT | 2–4 h |
| **2** | 跑一个最小 PyTorch 矩阵乘法，测 FP16 吞吐 | 无报错，速度明显快于 CPU | 10 min |
| **3** | 在 WSL 里跑通目标 TTS 框架的**最小推理**（不做实时，先出一段音频） | 能生成一个能播放的 wav | 2–6 h |
| **4** | 测**实时性**：合成一句 15 字日语，测耗时 | 首块音频 < 1.5 s **或** RTF < 1 | 30 min |
| **5** | 打通 WSL → Windows 的音频链路（两种都试）<br>① WSLg PulseAudio ② 把 PCM 流写到 Windows 侧播放 | 能听到无爆音、无明显延迟 | 1–2 h |
| **6** | （备选）试 Windows 原生 ROCm 7.1.1 + Python 3.12 | `torch.cuda.is_available()` 为 True | 2–4 h |
| **7** | （备选）试 DirectML 路径 | `torch_directml.device_count() >= 1` 且能出音频 | 2–4 h |

**任一步通过即可进入 M1；第 1–5 步是主线。**

---

## 5. 待验证清单（不要当成已知事实）

- [ ] **RX 7900 XT 在 Windows 原生 ROCm 7.1.1 上到底能不能跑**（官方未列，但同架构）
- [ ] WSL2 + ROCm 6.4.2 在本机（Windows 10 Pro 25H2 / Build 26200）的实际表现——注意官方 WSL 矩阵写的是 **Windows 11**，本机虽为 26200 内核，但**显示为 Windows 10 Pro**，需确认 WSL2 功能完整
- [ ] **Adrenalin 25.8.1 for WSL2** 是否与本机现状兼容（本机当前 Adrenalin 驱动为 32.0.31041.1004，需核对其对应版本号）
- [ ] 目标 TTS 框架是否能在 `torch 2.6.0 + ROCm 6.4.2` 下跑通（框架可能有 `torch>=2.x` 的版本约束冲突）
- [ ] WSL2 能否访问 Windows 的音频**输入**设备（麦克风）——影响 ASR 放在哪一侧
- [ ] 通过 Parsec/GameViewer 远程会话时，WSLg 音频是否正常（见 [07 R7](./../07-风险清单与未决问题.md)）

---

## 6. 其他已验证的线索

| 线索 | 来源 | 状态 |
|---|---|---|
| 社区已有人为 **GPT-SoVITS 提交 AMD 显卡支持的 PR** | [RVC-Boss/GPT-SoVITS PR #2076](https://github.com/RVC-Boss/GPT-SoVITS/pull/2076)（标题：更新对 amd 显卡的支持） | ⚠️ **未能抓取正文**（网络抓取失败），**仅凭搜索结果标题判断，内容未核实**。值得在 M0 时亲自查看该 PR 是否已合并、改了什么 |
| **whisper.cpp 有 ROCm 移植** | [lemonade-sdk/whisper.cpp-rocm](https://github.com/lemonade-sdk/whisper.cpp-rocm) | ⚠️ 未核实细节。另有资料提到 whisper.cpp 的 **Vulkan 后端**对非 N 卡友好，可作为 ASR 的备选 |
| **Vulkan 后端是 AMD 上的另一条实用路径** | llama.cpp / whisper.cpp 均支持 Vulkan；搜索结果中有 RX 7900 XT 上用 llama.cpp Vulkan 跑模型的记录 | 🟡 未核实具体数据。**Vulkan 不难装、跨厂商、且不需要 ROCm**，作为 ASR/本地 LLM 的备选很合适 |
| **ComfyUI 有 Windows 原生 ROCm 方案** | [ComfyUI-ROCm-Windows-Native](https://github.com/pedrodenovo/ComfyUI-ROCm-Windows-Native) | ⚠️ 未核实。说明"Windows 原生 ROCm 跑 PyTorch"在社区是有人实践的，佐证 §2.1 的推测 |

---

## 7. ✅ M0/S1 实测结果（2026-10-15 —— 本笔记已冻结）

> 🎯 **核心结论：这条路线根本不用走。** **Windows CPU（PyTorch float32）直接跑通了 GPT-SoVITS v2 微调推理，RTF 0.529–0.781 —— 比实时快 1.3–1.9 倍。**
> **既不需要 ROCm，不需要 WSL2，也不需要 DirectML，更不需要 ONNX 转换。** §4 的 7 步实测顺序**第 1 步就被跳过了**。

### 7.1 实际走通的路径

| 项 | 实测 |
|---|---|
| **路径** | **Windows 原生 + CPU + PyTorch float32**（`device: cpu` / `is_half: false`） |
| 框架 | **GPT-SoVITS v2**（commit `1b47ca07`，2026-10-09） |
| PyTorch | **`2.14.1+cpu`**（`download.pytorch.org/whl/cpu`），`torch.cuda.is_available() == False`（符合预期） |
| TorchAudio | **`2.11.0+cpu`** |
| 权重 | `YouXiang-e10.ckpt` + `YouXiang_e8_s192.pth`（优香微调） |
| 参考音频 | `Yuuka_MemorialLobby_6_2.wav`（4.92 s，44.1 kHz 单声道） |

### 7.2 实测延迟数字（§4 步骤 4 的判定项）

| 指标 | 实测 | 判定（§4 要求 RTF < 1） |
|---|---|---|
| 模型加载 | 1.4–1.9 s（一次性） | — |
| **冷启动首句** | 5.49 s 生成 5.56 s 音频 → **RTF 0.987** | ✅ 通过 |
| **稳态 RTF（5 连跑）** | **0.781 / 0.568 / 0.560 / 0.529 / 0.556** | ✅ **大幅通过** |
| 单句 T2S | ≈ 3.2 s（音频 5.4–6.4 s） | — |
| VITS | ≈ 0.6 s | — |
| 内存 | ⚠️ 未单独测量（预算 4–8 GB） | — |

> 📌 **与官方基准对照**：官方唯一的第一方 CPU 数字是 **v2ProPlus 在 Apple M4 CPU 上 RTF 0.526**。本机 **9700X 的 0.529–0.781 与之同量级** —— 说明"现代 8 核桌面 CPU 跑 GPT-SoVITS v2 能快于实时"这个判断成立，**AMD 显卡与否完全不影响**。

### 7.3 ✅ §5 待验证清单的结论更新

| 原待验证项 | 结论 |
|---|---|
| RX 7900 XT 在 Windows 原生 ROCm 7.1.1 能否跑 | ⏸️ **不再需要验证**（CPU 路径已达标） |
| WSL2 + ROCm 6.4.2 本机表现 | ⏸️ **降级为"可选加速项"**，不阻塞任何里程碑 |
| Adrenalin 25.8.1 for WSL2 兼容性 | ⏸️ 同上 |
| 目标 TTS 框架能否在 `torch 2.6.0 + ROCm 6.4.2` 下跑通 | ⏸️ 同上 |
| WSL2 能否访问 Windows 麦克风 | 🟡 **仍然相关** —— 但既然推理服务可以留在 Windows，**ASR 也留在 Windows 侧即可**，这个问题一并消解 |
| Parsec/GameViewer 下 WSLg 音频是否正常 | ⏸️ 同上（不用 WSLg 了） |

### 7.4 实际踩到的坑（详见 [11 §9.2](./../11-环境搭建执行方案.md)）

与 AMD/ROCm **无关**，全是 Windows + 新版 TorchAudio 的工程坑：

1. ⭐ **`jieba_fast` 让 `pip install -r requirements.txt` 整批失败**（需要 MSVC）→ 用 `jieba` + 自建 shim 解决
2. ⭐ **TorchAudio ≥2.9 经 TorchCodec，必须有 full-shared ffmpeg 且要显式 `os.add_dll_directory()`**
3. `pyopenjtalk` 只有源码包（要 MSVC）→ 改用 `pyopenjtalk-plus` 预编译 wheel
4. 上游 `requirements.txt` 漏了 `resampy`
5. `lid.176.bin` 不在 `lj1995/GPT-SoVITS` 里（在 `XXXXRT/GPT-SoVITS-Pretrained`）
6. 以及 4 条 PowerShell 5.1 / 中文路径 / 代理相关的坑

### 7.5 对 §3 架构结论的最终判定

§3 提出的三个架构方案，**最终答案是"方案 A 的 CPU 变体"**：

```
✅ 实际采用：全部原生 Windows + CPU 推理
   Windows: Core(编排/对话/记忆) + TTS(CPU) + ASR(CPU) + Shell + Console
   ✅ 单一环境、零 WSL 依赖、零 ROCm 依赖、音频设备全在原生侧
   ⏸️ 方案 B（全 WSL2）与方案 C（混合）均不再需要 —— 除非将来 CPU 性能成为瓶颈
```

> 💡 **保留的后备路径**（若将来要提速）：WSL2 + ROCm 6.4.2（§2.2 ✅ 官方支持 7900 XT）· llama.cpp/whisper.cpp 的 **Vulkan** 后端 · ONNX Runtime DirectML。
> 📄 **环境搭建的完整可复现步骤见 [11 环境搭建执行方案](./../11-环境搭建执行方案.md)**；TTS 选型冻结见 [03 §9](./../03-技术选型与决策记录.md)。
