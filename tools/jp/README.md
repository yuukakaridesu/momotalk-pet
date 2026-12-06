# `tools/jp/` · 日服语料处理流水线

> 目标：把**日服客户端的原始数据**变成 `core/data/canon/jp/` 下**干净可用的语料**。
> 全流程离线、可复现、不依赖游戏安装，也不依赖 .NET/AssetRipper。

---

## 数据从哪来

| 项 | 值 |
|---|---|
| 客户端 | 日服 `com.YostarJP.BlueArchive` |
| 文件 | `TableBundles/ExcelDB.db`（**89.5 MB**，明文 SQLite） |
| 地址 | `https://prod-clientpatch.bluearchiveyostar.com/<版本号>/TableBundles/ExcelDB.db` |
| 访问 | 公开 AmazonS3，**无需登录** |
| 版本 | 已验证 `r76_d32k9xg20divs4806ybp_2`（2025-02 构建） |
| 本地位置 | `D:\dev\ba-jp\TableBundles\ExcelDB.db`（**不入工作区**，体积大且可再生） |

自动解析版本号的工具：[ZM-Kimu/Blue-Archive-Asset-Downloader](https://github.com/ZM-Kimu/Blue-Archive-Asset-Downloader)
（`ba-downloader assets sync --region jp --resources table`）。

---

## 一句话流程

```
ExcelDB.db
   │  extract_scenario_jp.py      ← FlatBuffers 解析 + 说话人还原 + 标记清洗
   ▼
scenario_lines.jsonl  (150,748 条全部日语对白)
   │  build_yuuka_corpus.py       ← 筛优香 + 统计风格 + 场景标题
   ▼
yuuka_lines.jsonl (1,493) / scenes.json (698) / yuuka_style_stats.json
   │  compact_corpus.py           ← 去冗余（63 MB → 28 MB）、统一字段名
   ▼
core/data/canon/jp/   ← 最终产物
```

---

## 脚本清单

| 脚本 | 作用 | 备注 |
|---|---|---|
| `fb_introspect.py` | **勘探**：打印一条 blob 的 FlatBuffers 结构（嵌套表/向量/字符串） | 逆向 schema 用 |
| `locate_fields.py` | **定位**：统计每个字段是"文本"还是"数值"，定位对白列 | 只读，不产出 |
| `dump_group.py` | **看一条场景的脚本流**（含嵌套字段） | 排查说话人用 |
| `extract_scenario_jp.py` | **抽取**：全库 → `scenario_lines.jsonl` | 主脚本，约 2 分钟 |
| `build_yuuka_corpus.py` | **筛优香** + 风格统计 + 场景索引 | 只读中间产物 |
| `compact_corpus.py` | **精简**字段、统一命名、报告体积 | 幂等 |

复现全部：

```bat
set PY=D:\dev\venvs\gsv\Scripts\python.exe
%PY% tools\jp\extract_scenario_jp.py
%PY% tools\jp\build_yuuka_corpus.py
%PY% tools\jp\compact_corpus.py
```

---

## 逆向出来的数据结构（重要，别再重新踩）

`ScenarioScriptDBSchema(GroupId, Bytes)`，`Bytes` 是 FlatBuffers 表，**两个字段承载全部信息**：

- **`f8` = 脚本行**（韩文母语），形如 `5;하루카;09;용서못해……`
  - 格式：`<角色ID>;<韩文名>;<表情码>;<韩文台词>`
  - 旁白以 `[s]` / `[ns1]` / `[ns2]` 开头，**没有**说话人前缀
  - 一行可能含多条语句（用 `\n` 分隔），也可能有多个角色同时说话
  - 以 `#` 开头的是**命令**（`#wait` / `#st` / `#na` / `#clearST` / `#title`…）
- **`f9` = 同一行的日语文本**

**说话人不需要 `.fbs` schema**——它就是 `f8` 前缀里的 `<角色ID>;<韩文名>`。这是整条流水线的关键发现。

### 踩过的三个坑

| 坑 | 现象 | 原因 |
|---|---|---|
| **字符串终止符** | 所有字段都读不出字符串，看起来像"这张表没文本" | FlatBuffers 是 `[uint32 len][bytes][0x00]`，**len 不含终止符**；我误把切片末字节当终止符，导致全部判负 |
| **字段索引不是固定的** | 逐行 dump 时同一字段含义不同 | 每行是多种命令形状的**并集**，未出现的字段 offset=0 |
| **说话人不在数值列** | 拿 `ScenarioCharacterNameDBSchema` 的 1,856 个哈希去比对，0 命中 | 说话人是 `f8` 里的**名字前缀**，不是哈希列 |

### 命令词表（实测 top）

`#wait` 14849 · `#all` 12916 · `#st` 10578 · `#na` 9606 · `#clearST` 9333 · `#zmc` 2923 · `#title` 1047 · `#place` 744

---

## 名称约定（韩文说话人 → 中文/日文）

说话人用的是**开发期韩文名**，且**服装形态单独成条**：

| 韩文 | 对应 | 备注 |
|---|---|---|
| `유우카` | 优香 / ユウカ | 基础形态 |
| `유우카 체육복ND` | 体操服优香 | 264 条 |
| `유우카 파자마` | 睡衣优香 | 231 条 |
| `통신유우카` | 通信优香 | 137 条 |
| `유우카 승무원` | 乘务员优香 | 57 条 |
| `노아` | 诺亚 / ノア | |
| `코유키` | 小雪 / コユキ | **用户常说"小雪"** |
| `리오` | 莉音 / リオ | |
| `아리스` | 爱丽丝 / アリス | |

> 完整的 1,272 位说话人见 `core/data/canon/jp/speakers.json`。
> ⚠️ 这份对照表应作为 `relations.json`（M1 关系网）的**输入**，而不是散落在提示词里。

---

## 版权

解包数据**仅本地个人使用**，不分发、不公开（[07 R4](../../docs/07-风险清单与未决问题.md)）。
