# Yuuka Pet / MomoTalk 3D AI 桌宠引擎

一款轻量、有生命感、支持**本地永久语义 RAG 记忆**与**全语音对话闭环**的 3D AI 桌面陪伴框架。  
默认以《蔚蓝档案》**早濑优香（Hayase Yuuka）**与 **MomoTalk 风格控制中心**作为完整示范人设，底层架构支持自由替换为任意 **GLB 3D 角色模型、自定义人设 Prompt 与自定义 GPT-SoVITS 声线**。

> **免责声明（Disclaimer）**：本项目为非官方粉丝开源技术框架，**不包含任何游戏版权素材**（3D 模型、立绘头像、角色原声、剧情文本及第三方模型权重均已从本仓库剔除），也**不包含任何个人隐私数据**。请使用者自行合法获取并按下方目录清单放置所需素材。

---

## 核心特性

- **零边框 3D 透明桌宠（Electron + Three.js）**
  - 卡通平涂着色 + CAS 纹理锐化 + 背面法线外扩动画描边 + 光环悬浮动画 + 接地软阴影。
  - 实时音频 RMS 驱动口型同步（Lip-Sync）、表情/全身动作/眼神跟随鼠标（LookAt）、按住拖动触发拎起悬空动画（`Formation_Pickup`）、滚轮无级缩放、双击戳一戳互动、透明区域动态点击穿透。
  - 系统托盘常驻、记忆窗口位置与服装、Windows 开机自启、全局快捷键 **`Alt + Y`**（唤出对话）与 **`Alt + V`**（全局语音输入）。
- **四层永久语义 RAG 记忆系统（SQLite + 本地 `bge-small-zh-v1.5` ONNX）**
  - **L1 短期对话流**：带真实时间锚点（`[今天 11:35]`、`[昨天 23:20]`）的跨会话对话历史。
  - **L2 48h 近期情景台**：近期发生过的事情免检索常驻，彻底杜绝重复问刚聊过的话题。
  - **L3 永久档案 & 置顶记忆**：结构化档案（所在地、作息、偏好等）增量维护，严谨统计不乱覆盖。
  - **L4 永久语义向量 RAG + 共同回忆日记（`episodes`）**：纯 CPU 量化 ONNX（24 MB，0 显存，单次检索 ~4 ms），永不过期，零字面重合也能精准想起数月前的约定与共同经历。
- **双模大脑 + 全本地语音闭环**
  - **云端 DeepSeek / OpenAI 兼容流式接口**（0.3s 首字、0 显存）与 **本地 Qwen3 GGUF（llama.cpp）** 一键热切换；大脑 0.35s 异步秒启，TTS 后台热身。
  - **本地语音输入（ASR）**：基于 `sherpa-onnx` + `SenseVoice-Small int8`（0 显存，~40 ms 识别），内置高发同音词上下文纠偏与静音门限。
  - **日语原声合成（TTS）**：可选接入 GPT-SoVITS v2，严格音字同步（音频 `onplay` 瞬间弹出气泡与口型）。
- **MomoTalk 风格原生控制中心**
  - 联系人与 3D 换装档案页、MomoTalk 实时聊天页、长期记忆管理与召回调试页、心情半衰期/主动搭话/联网搜索/本地前台窗口感知页，以及**研讨会小秘书**（到点开口提醒的番茄钟 + 月度预算记账本）。

---

## 目录结构

```text
.
├── core/
│   ├── persona.py              # 角色人设 Prompt 与逐句 JSONL 输出契约（换人设改这里）
│   └── yuuka/
│       ├── engine.py           # 对话主编排：时间锚点、四层记忆、算术校验、流式 TTS
│       ├── memory.py           # SQLite 四层永久语义 RAG 记忆 + 共同回忆日记 + 后台抽取器
│       ├── embedder.py         # 本地 BAAI/bge-small-zh-v1.5 ONNX 向量引擎
│       ├── brain.py            # 云端 DeepSeek / 本地 llama.cpp 双模大脑
│       ├── asr.py              # 本地 SenseVoice-Small int8 语音识别 + 热词消歧
│       ├── tts.py              # GPT-SoVITS v2 语音合成客户端
│       ├── mood.py             # 心情半衰期回稳与多维情绪
│       ├── proactive.py        # 客观状态驱动的主动搭话调度器
│       ├── secretary.py        # 番茄钟/定时提醒 + 月度预算记账本（SQLite）
│       ├── websearch.py        # 按需实时联网搜索
│       ├── desktop_sense.py    # 纯本地 Windows 前台窗口活动感知
│       └── config.py           # 路径与引擎配置（支持 .env / 环境变量）
├── shell/prototype/
│   ├── server.py               # 本地 HTTP 服务（默认端口 18765）
│   ├── electron/               # Electron 透明桌宠外壳与托盘主进程（main.js / preload.js）
│   └── web/
│       ├── index.html          # Three.js 3D 桌宠渲染器与气泡/语音交互
│       ├── console.html        # MomoTalk 风格原生控制中心
│       └── voice.js            # 浏览器端 16kHz PCM WAV 录音模块
├── tools/
│   └── launcher/               # Windows 无黑框原生启动器源码（YuukaPetLauncher.cs）
├── .env.example                # 环境变量配置模板
├── requirements.txt            # Python 依赖清单
└── LICENSE                     # MIT 开源协议
```

---

## 已剔除的版权与模型素材清单（请自行准备并放置）

为了遵守开源合规与控制仓库体积，以下资产**未包含在仓库中**，请自行寻找/下载并按对应路径放置：

| 类别 | 项目内目标路径 | 是否必需 | 说明与获取方式 |
|---|---|---|---|
| **3D 角色模型（GLB）** | `core/data/avatar/Yuuka.glb`<br>`core/data/avatar/Yuuka__Pajama_.glb`<br>`core/data/avatar/Yuuka__Sportswear_.glb` | **必需（至少 1 套）** | 标准 glTF Binary（`.glb`）骨骼模型，可放原皮及换装模型；如仅使用 1 个自定义模型，命名为 `Yuuka.glb` 即可。 |
| **控制中心圆形头像** | `shell/prototype/web/assets/avatar_original.png`<br>`shell/prototype/web/assets/avatar_pajama.png`<br>`shell/prototype/web/assets/avatar_sportswear.png` | 可选（推荐） | MomoTalk 联系人与聊天气泡使用的角色头像（建议正方形 PNG）。 |
| **Electron 运行时** | `shell/prototype/electron/dist/electron.exe` | **必需** | 从 [Electron Releases](https://github.com/electron/electron/releases) 下载对应平台 ZIP 解压至 `shell/prototype/electron/dist/`。 |
| **语义 RAG 向量模型** | `D:\dev\models\embed\bge-small-zh-v1.5\`<br>（含 `model.onnx` 与 `tokenizer.json`） | 可选（强烈推荐） | 用于四层永久语义记忆检索；可从 HuggingFace / HF-Mirror 下载 `Xenova/bge-small-zh-v1.5`（`onnx/model_quantized.onnx` 重命名为 `model.onnx`，约 24 MB）。缺失时自动退化为词面检索。 |
| **本地语音识别（ASR）** | `D:\dev\models\asr\sensevoice-small\`<br>（含 `model.int8.onnx` 与 `tokens.txt`） | 可选 | 用于 `Alt + V` 本地语音输入；可下载 `csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17`（约 230 MB）。 |
| **日语语音合成（TTS）** | `D:\dev\GPT-SoVITS\` 及对应微调权重<br>（`GPT_weights_v2/*.ckpt` + `SoVITS_weights_v2/*.pth` + 参考音频） | 可选 | 可在控制中心关闭 TTS，使用纯文字极速模式；如需语音请自行部署 GPT-SoVITS v2 并在 `core/yuuka/config.py` 配置权重路径。 |
| **本地离线大模型** | `D:\dev\models\llm\Qwen3-8B-Q4_K_M.gguf` + `D:\dev\llama.cpp\llama-server.exe` | 可选 | 仅当需要完全离线对话时配置；默认使用云端 DeepSeek API（0 显存）。 |

> 以上所有 `D:\dev` 路径均可通过 `.env` 中的 `YUUKA_DEV_DIR`、`YUUKA_ASR_DIR`、`YUUKA_EMBED_DIR` 自由修改。

---

## 快速开始（Windows）

### 1. 安装依赖与配置 `.env`
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

Copy-Item .env.example .env
# 编辑 .env，填入你的 DEEPSEEK_API_KEY（或任意 OpenAI 兼容 API）
```

### 2. 放置 3D 模型与 Electron 运行时
- 将你的 `.glb` 模型放入 `core/data/avatar/Yuuka.glb`；
- 将 Electron 发行版解压至 `shell/prototype/electron/dist/`。

### 3. 启动桌宠
```powershell
# 终端 1：启动本地后端（纯文字极速模式可加 --no-tts）
python shell/prototype/server.py --model deepseek --no-tts

# 终端 2：启动 Electron 透明 3D 桌宠
.\shell\prototype\electron\dist\electron.exe .\shell\prototype\electron\main.js
```
> 如需编译无黑框原生启动器 `YuukaPet.exe`，可使用 Windows 自带 `csc.exe` 编译 `tools/launcher/YuukaPetLauncher.cs`。

---

## 适配其他 3D 模型与自定义人设

本框架的记忆、语音、情感与桌面交互层均与具体角色解耦，替换成你喜欢的任意角色只需 4 步：
1. **换 3D 模型**：将你的 `.glb` 模型放入 `core/data/avatar/`，在 `shell/prototype/server.py` 的 `OUTFITS` 字典注册即可；如骨骼名/嘴部变形目标（MorphTarget）不同，可在 `shell/prototype/web/index.html` 的骨骼与口型映射处按需微调。
2. **换角色人设**：修改 `core/persona.py` 中的 `build_system_prompt()`，保留 `OUTPUT_SCHEMA`（`ja/zh/emotion/motion/gaze` JSONL 契约）即可无缝驱动 3D 表情、动作与口型。
3. **换头像与文案**：替换 `shell/prototype/web/assets/` 头像并调整 `shell/prototype/web/console.html` 中的 `OUTFITS` 列表。
4. **换音色（可选）**：在 `core/yuuka/config.py` 的 `TTS_WEIGHTS` 与 `TTS_REF_WAV` 中指向新角色的 GPT-SoVITS 权重与参考音频。

---

## 开源协议

本项目代码基于 [MIT License](LICENSE) 开源。
