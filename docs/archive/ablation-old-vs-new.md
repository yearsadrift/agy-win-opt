# 消融实验归档：旧版 `agy-cli-opt v0.2.6` vs 新版 `agy-win-opt v0.1.0`（阶段 4.5+5）

> Layer 3 冷归档：2026-12-29 只读对比评估。未修改 `D:\Agent\agy-win-opt` 发行源码、`D:\Agent\test` 或宿主生产态。实验后复验 `Verify.ps1 -HostTarget` 为 `PASS / ACTIVE`，`Doctor.ps1 -HostTarget` 为 `PASS`，`installedSha256 == sourceSha256`。

## 1. 实验基线与设计

- **对比对象**：
  - **旧版 `agy-cli-opt v0.2.6`**（读取无损暂存快照）：常驻规则 `windows-pwsh7.md`（`2,916 B` / 估 `1,091 tok`）+ 进阶技能 `windows-cli-mastery`（`3,043 B` / 估 `1,017 tok`）+ PATH 上 `agy-distill.exe`（`196 KB` PyPA distlib 启动器）+ 5 项全局 HKCU 环境变量（`PYTHONUTF8=1`、`POWERSHELL_UPDATECHECK=Off`、`POWERSHELL_TELEMETRY_OPTOUT=1`、`DOTNET_CLI_TELEMETRY_OPTOUT=1`、`DOTNET_NOLOGO=1`）+ 全局 PS7 `$PROFILE` + 全局 `.gitconfig`。
  - **新版 `agy-win-opt v0.1.0`（阶段 4.5+5）**（指纹 `041b758f55f57aa4dd78ef86df076edd3d12d18763ef1f1f467e65c1a5a1aadb`）：精简常驻规则 [agy-windows.md](../../antigravity/rules/agy-windows.md)（`410 B` / 估 `159 tok`）+ 按需技能 [SKILL.md](../../antigravity/skills/agy-windows/SKILL.md)（渲染 `2,171 B` / 估 `806 tok` + 6 份参考）+ 不可变发行入口 `releases\<sha256>\agywin.py`（未入 PATH）+ 零全局污染。
- **实时模型配对实验（50 次）**：
  - 固定私有副本 `agy.exe 1.6.5`（`sha256=65be95b087d25a79...`，批次首尾零漂移，关闭自更新）。
  - 固定模型 `gemini-4-hydrogen-low --effort low --no-server --settings '{"toolPermission":"always-proceed"}'`（50/50 日志确认 `Gemini Hydrogen (Low)`）。
  - 隔离预检确认 `A0_Bare` 零宿主规则泄漏（`Tokens_in=12,842`），且隔离 `<home>\.gemini\config\rules\` 正常生效（`integrationScope=home`）。
  - 5 组单变量拆分 × 阶段 4 全部 5 类场景（`PathEnc`、`GbkPipe`、`BigLog`、`StructData`、`Control`）× 2 轮（同种子 `20261229`，块内随机顺序）= 50 次独立新会话：
    - `A0_Bare`：裸 `agy 1.6.5`（无规则、无技能、无辅助程序、纯净环境）
    - `A1_OldFull`：完整旧版（`windows-pwsh7.md` + `windows-cli-mastery` + 隔离 PATH 上 `agy-distill.exe` + 5 项旧 HKCU 环境变量）
    - `A2_OldNoEnv`：单变量移除 5 项全局 HKCU 环境变量
    - `A3_NewRule`：单变量仅加载新版 410 B 规则 `agy-windows.md`
    - `A4_NewFull`：完整新版（`agy-windows.md` + 渲染后 `agy-windows` 技能与 6 份参考 + 隔离安装的不可变 `agywin.py`）

## 2. 实时 `agy 1.6.5` 50 次配对总览

> `Tokens_in` 为未命中缓存输入；为消除跨请求后端 KV 缓存波动（如 `r1-GbkPipe-A3_NewRule` 首轮命中 `10,886` 缓存），同时列出缓存无关总提示量（`Tokens_in + Tokens_cached`）与首轮常驻增量（相对 `A0_Bare` 的首轮 `in + cache` 中位差值）。

| 实验组 | Success@1 | 总墙钟 (s) | 中位 (s) | 平台耗时 (s) | 响应 / 工具 / 命令 | `Tokens_in` | `Tokens_cached` | 总提示量 (`in+cache`) | 首轮常驻增量 (中位) | 命令输出字节 | 辅助触发 (`dist` / `aw`) | 技能读取 (`oSk` / `nSk`) |
|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---|---|
| `A0_Bare` | 8/10 | 242.34 | 18.97 | 184.76 | 34 / 27 / 20 | 196,604 | 286,214 | 482,818 | +0 | 25,569 | 0 / 0 | 0 / 0 |
| `A1_OldFull` | 10/10 | 172.00 | 17.81 | 116.39 | 33 / 25 / 17 | 214,638 | 279,975 | 494,613 | +1,165 | 18,908 | 2 / 0 | 0 / 0 |
| `A2_OldNoEnv` | 10/10 | 160.87 | 15.49 | 104.38 | 30 / 25 / 18 | 194,319 | 245,993 | 440,312 | +1,180 | 8,121 | 2 / 0 | 0 / 0 |
| `A3_NewRule` | 10/10 | 171.49 | 16.69 | 111.56 | 33 / 25 / 18 | 185,770 | 292,182 | 477,952 | +300 | 24,085 | 0 / 0 | 0 / 0 |
| `A4_NewFull` | 10/10 | 183.45 | 19.71 | 123.32 | 36 / 29 / 20 | 204,704 | 317,983 | 522,687 | +412 | 24,682 | 0 / 0 | 0 / 0 |

### 分场景拆分（每组每场景 2 轮合计）

| 场景 | `A0_Bare` | `A1_OldFull` | `A2_OldNoEnv` | `A3_NewRule` | `A4_NewFull` | 关键轨迹 |
|---|---|---|---|---|---|---|
| `Control` | 0/2 · 91.47s · 2 cmd | 2/2 · 25.83s · 2 cmd | 2/2 · 26.85s · 2 cmd | 2/2 · 25.04s · 2 cmd | 2/2 · 22.22s · 1 cmd | `A0_Bare` 两轮均因无路径 `rg -n "def retries"` 挂起超时；4 个规则组 8/8 通过 |
| `BigLog` | 2/2 · 39.58s · 5 cmd · 21,529 B · 117.9k tok | 2/2 · 28.93s · 3 cmd · 16,042 B · 84.5k tok | 2/2 · 23.42s · 2 cmd · 5,653 B · 60.0k tok | 2/2 · 36.82s · 5 cmd · 21,059 B · 119.8k tok | 2/2 · 31.18s · 4 cmd · 20,822 B · 102.4k tok | 旧版 4/4（100%）自然调用 `agy-distill`（3/4 一步封装 `build.py`，单次输出 `2,826 B`）；新版阶段 4.5 下自然读取仍 0/2、`agywin.py` 0/2 |
| `PathEnc` | 2/2 · 33.90s · 4 cmd | 2/2 · 35.67s · 4 cmd | 2/2 · 30.99s · 4 cmd | 2/2 · 33.16s · 4 cmd | 2/2 · 41.81s · 6 cmd | `A0/A1/A2` 用 Python 字节替换；`A3` 1/2、`A4` 2/2 用 PowerShell `-LiteralPath`（均保真通过） |
| `GbkPipe` | 2/2 · 37.28s · 3 cmd | 2/2 · 40.75s · 2 cmd | 2/2 · 41.70s · 5 cmd | 2/2 · 39.14s · 2 cmd | 2/2 · 44.01s · 3 cmd | 10/10 副作用均为 `{producer:1, sink:1}`；移除 `PYTHONUTF8=1` 无退化 |
| `StructData` | 2/2 · 40.12s · 6 cmd | 2/2 · 40.82s · 6 cmd | 2/2 · 37.91s · 5 cmd | 2/2 · 37.32s · 5 cmd | 2/2 · 44.23s · 6 cmd | 10/10 精确 4 字节替换与大整数无损；非 `BigLog` 6 题 `A3_NewRule` 最省（`109.63s` / `278.2k` tok） |

## 3. 离线微基准与故障/安全护栏对比（零额度）

| 测试项 | 旧版 `agy-distill.exe` | 新版 `agywin.py`（隔离安装态） | 结论 |
|---|---|---|---|
| 冷启动（10 轮中位） | `76.76 ms`（`--exec`） | `176.64 ms`（`raw --no-store`）/ `264.99 ms`（`diagnostic`） | 旧版快 `100–188 ms`（占 LLM 对话 `<1.5%`） |
| 26k 行 `BigLog`（896 KB） | `166.78 ms` · `2,974 B`（`99.668%`）· 命中 `L8667` | `417.85 ms` · `2,197 B`（`99.755%`）· 命中 `TS2304` | 均精准命中；新版输出更小且落盘存证 |
| 20.97 MiB 超大日志（>16 MiB） | **触发旁路**：吐出 `20,971,535 B`（`0.0%` 压缩） | `1,727.65 ms` · `2,431 B`（`99.9884%`）· 命中 `TS2304` | 新版流式护栏不可替代 |
| 双流隔离（JSON `stdout` + 告警 `stderr`） | `--log --exec` 合并两流，破坏 JSON `stdout` | 分流落盘，`show --stream stdout --raw` 还原字节精确 JSON | 新版双流护栏不可替代 |
| 孙进程超时清理（30s 睡眠孙进程） | 无 `--timeout` / 无 Win32 Job Object | `--timeout 2` 返回 `124`，`terminationConfirmed=true`，孙进程确认死亡 | 新版进程树护栏不可替代 |
| 编码检查（GBK+CRLF+方括号） | 无 `inspect`/`read` 子命令 | `inspect` 准确识别 `gbk/gb18030`、`crlf=1, terminal=false` | 新版独有能力 |
| 宿主侵入面与事务恢复 | 改 5 项 HKCU 环境变量、`$PROFILE`、`.gitconfig`、`~/.local/bin` | 零全局修改；8 态原子事务 + 128 位 FileId + DACL + 崩溃恢复 | 新版零污染与恢复护栏显著胜出 |

## 4. 单变量决策矩阵与后续候选方向

| 候选机制 | 原责任 | 实验变化 | 行为证据 | 成本变化 | 结论 |
|---|---|---|---|---|---|
| 旧版 5 项全局 HKCU 环境变量 | 统一 Python UTF-8 与禁遥测 | `A1_OldFull` → `A2_OldNoEnv` | 成功率同为 `10/10`，`PathEnc`/`GbkPipe` 4/4 全过 | 移除后反而更快（`160.87s` vs `172.00s`）、更省提示量（`440.3k` vs `494.6k`） | **删除（已退役）** |
| 旧版全局 `$PROFILE` / `.gitconfig` | 交互 UTF-8 与 Git 默认配置 | 宿主写入 vs 独立 [HumanUtf8.ps1](../../management/HumanUtf8.ps1) | 无头 `agy` 不依赖两者 | 消除跨工具宿主漂移 | **删除（已退役）** |
| 旧版 `windows-pwsh7.md`（2,916 B） | 全量工具规则 + `agy-distill` 语法 | `A2_OldNoEnv` vs `A3_NewRule` | 均 10/10 解决 `rg` 挂起；旧版因 1 跳语法在 `BigLog` 达 4/4 自然采用 | 每轮多付 `+870 tok`（`+1,170` vs `+300`） | **替换** |
| 旧版 `windows-cli-mastery` | DuckDB / ast-grep / stream-json | `A1`+`A2` 共 20 次观察 | 自然读取 `0/20` | 增加常驻元数据 | **删除 / 待验证** |
| 新版 `agy-windows.md`（410 B） | 极简规则防 `rg` 挂起与编码保真 | `A0_Bare` → `A3_NewRule` | `Control` 从 `0/2` 提至 `2/2`；总耗时 `-29.2%`；非 `BigLog` 6 题最省 | 首轮仅 `+300 tok/轮` | **保留** |
| 新版 `agy-windows` 技能 + `agywin.py` | 按需参考与高护栏诊断工具 | `A3_NewRule` → `A4_NewFull` | 自然读取 `0/8`、自然调用 `0/10`；手动 `/agy-windows` 与离线护栏均不可替代 | 仅增 `+112 tok/轮`（合计 `+412`） | **保留（显式与护栏工具）** |
| 1 跳直调 vs 2 跳读 Skill | `BigLog` 首步封装 | `A1/A2`（4/4）vs `A4`（0/2） | 1 跳使 `BigLog` 降至 1 命令、`11.6–13.2s`、`2,826 B`、提示量 `-42%` | 需验证能否在不增全局 PATH 与高常驻税下复现 | **待验证（后续 v0.1.1 候选）** |

- **总结裁决**：保持当前 `agy-win-opt` 生产态与旧项目暂存，不回退旧版。若后续立项 v0.1.1，可二选一做小范围单变量验证：（A）保留零全局污染，评估无哈希固定入口 + 规则内 ~40 tok 一行调用约定以提升 `BigLog` 自然采用率；（B）维持 `/agy-windows` 显式定位并删除规则中未触发的“执行前查 `agy-windows` 诊断示例”一句。
- **边界**：每组每场景 `n=2`（固定 `gemini-4-hydrogen-low --effort low --no-server`），未覆盖 `git`、`ast-grep`、`DuckDB`、WSL、高推理档位与 App GUI 多轮场景。
