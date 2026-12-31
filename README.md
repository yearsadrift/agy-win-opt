<div align="center">

<img src="docs/assets/banner.svg" alt="agy-win-opt v0.3.1 Antigravity Windows Runtime Banner" width="100%" />

<p>
  <a href="https://yearsadrift.github.io/agy-win-opt/"><img src="https://img.shields.io/badge/Docs_%26_Showcase-GitHub_Pages-38bdf8?style=for-the-badge&logo=githubpages&logoColor=white" alt="GitHub Pages" /></a>
  <img src="https://img.shields.io/badge/Antigravity_(AGY)-Only-10b981?style=for-the-badge" alt="Antigravity Only" />
  <img src="https://img.shields.io/badge/Version-v0.3.1-6366f1?style=for-the-badge" alt="Version v0.3.1" />
  <img src="https://img.shields.io/badge/Platform-Windows_11_%2B_pwsh_7.4%2B-0284c7?style=for-the-badge&logo=powershell&logoColor=white" alt="Windows 11 + pwsh 7.4+" />
  <img src="https://img.shields.io/badge/Python-3.14_(0_Deps)-14b8a6?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.14 0 Deps" />
  <img src="https://img.shields.io/badge/Offline_Tests-318%2F318_Pass-22c55e?style=for-the-badge" alt="318/318 Tests Pass" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-f59e0b?style=for-the-badge" alt="MIT License" /></a>
</p>

<h3>专用于 Google Antigravity（AGY）的 Windows 极简规则、按需技能与高护栏诊断执行器</h3>

<p>
  <sub><strong>仅适用 Windows 上的 Antigravity App / <code>agy</code> CLI</strong>（受管集成至 <code>~\.gemini\config</code>）</sub><br/>
  零全局宿主污染 · 常驻规则仅 410 B（159 tok） · 1 GiB 流式诊断 &amp; schema 3 gzip（-98%+） · 环境变量凭据精准脱敏 · 八态原子事务与崩溃恢复
</p>

<p>
  <a href="#-20-秒快速预览">🎬 20秒演示</a> ·
  <a href="#-为什么选择-agy-win-opt">✨ 核心优势</a> ·
  <a href="#-实测数据与消融亮点">📊 实测与消融</a> ·
  <a href="#-antigravity-一键安装提示词">🤖 一键提示词</a> ·
  <a href="#-手动快速安装与宿主运维">⚡ 快速安装</a> ·
  <a href="#-跨项目常用命令">🧪 常用命令</a> ·
  <a href="#-双根架构与八态事务引擎">🏗️ 架构概览</a> ·
  <a href="https://yearsadrift.github.io/agy-win-opt/">🌐 交互式展示页</a>
</p>

</div>

---

## 🎬 20 秒快速预览

<div align="center">

<a href="https://yearsadrift.github.io/agy-win-opt/#demo">
  <img src="docs/assets/demo.gif" alt="agy-win-opt v0.3.1 20-second Showcase" width="96%" />
</a>

<p>
  <sub>🎬 <strong>5 幕完整演示</strong>：仅适用 Antigravity (AGY) · 410 B 规则根治 <code>rg</code> 挂起 · 1 GiB 流式诊断与 schema 3 gzip 压缩 · <code>--sensitive</code> 环境变量脱敏与 v0.3.1 路径/Git/补丁只读核验 · 双根隔离八态原子事务</sub><br/>
  <a href="https://yearsadrift.github.io/agy-win-opt/#demo">▶️ 在交互展示页观看 720p 高清原片（支持 5 章节跳转）</a> ·
  <a href="docs/assets/demo.mp4">📥 查看/下载 MP4 原片</a>
</p>

</div>

---

## ✨ 为什么选择 `agy-win-opt`？

在 Windows 上运行 **Antigravity（AGY App / `agy` CLI）** 时，常见四大工程痛点：

1. **命令挂起与进程泄漏**：Windows 无头环境中省略 `rg` 路径导致等待挂起，或超时后子进程/孙进程继续持有管道句柄拖死会话。
2. **编码与路径地雷**：CP936/GBK、UTF-8 BOM、CRLF 边界、方括号路径（`[1].txt`）与 PowerShell 对象管道破坏原始字节和结构化 JSON 输出。
3. **超大日志撑爆上下文**：构建或测试输出动辄数十 MB 到 1 GiB，首条根因错误被淹没，重跑有副作用的构建又风险极高。
4. **“环境优化脚本”污染宿主**：随意改系统 ACP、HKCU 环境变量、`PATH`、`$PROFILE` 或 `.gitconfig`，难以回滚且破坏其他工具。

**`agy-win-opt`（`agywin`）以纯 CPython 3.14 标准库、零运行时依赖、零全局污染的方式系统解决以上问题：**

| 核心模块 | 设计与护栏 |
| --- | --- |
| **极简常驻规则** (`antigravity/rules/agy-windows.md`) | 仅 **410 字节**（静态估 `159/160 tok`，含技能发现元数据常驻 `239/300 tok`，阶段 4 实测首步规则增量约 `+200 tok`），精准覆盖 `-LiteralPath`、`rg` 显式路径、保留编码换行、补读不重跑，无废话。 |
| **按需专项技能** (`antigravity/skills/agy-windows/`) | 仅在触发或手动调用 `/agy-windows` 时加载，配套 6 份按问题分流的参考卡片（编码 / 原生执行 / 诊断 / 结构化数据 / Git-NTFS / WSL）。 |
| **高护栏执行器** (`agywin.py`) | 纯 Python 3.14 标准库（`-I -B -S -X utf8`）：支持 `inspect`（含 `--path-info`）/ `read` / `run`（含 `--sensitive`/`--redact-strict`/`--pipeline-json`）/ `show`（含 `--diagnostics`/`--around-error`/`--safe`）/ `runs`（`list`/`gc`）/ `git-status` / `patch --check` / `verify-change` / `doctor`；schema 3 分块 gzip 压缩存证（-98%+）并兼读 schema 2。 |
| **Win32 进程树护栏** | 原生 `_winapi` + `ctypes` + `STARTUPINFOEX`（`JOB_LIST` / `HANDLE_LIST`），创建即入 Job Object；`--timeout` / `--idle` 触发时连同孙进程彻底终止并报告 `terminationConfirmed`。 |
| **八态原子事务引擎** (`management/*.ps1`) | 双根隔离部署（`%LOCALAPPDATA%\AgyWin` + `~\.gemini\config`），Windows 命名互斥量 + 同目录暂存 + 128 位 NTFS `FileId` / 卷序列号 / DACL / SHA-256 校验，支持崩溃后 `Rollback -Recover`。 |
| **零全局污染边界** | **不修改**系统 ACP=936、全局 PATH/环境变量、PowerShell `$PROFILE`、`.gitconfig` 或注册表；不装 Hook、插件或常驻服务。人类交互 UTF-8 仅提供独立按需脚本 [HumanUtf8.ps1](management/HumanUtf8.ps1)。 |

---

## 📊 实测数据与消融亮点

### 1. 离线流式吞吐与安全护栏（纯标准库，固定种子 `20261229`）

| 负载规模与场景 | 吞吐 / 耗时 | 峰值工作集内存 | 输出压缩率 | 关键验证 |
| --- | --- | --- | --- | --- |
| **1 GiB 日志** (`no-store` / `store`) | **258.74 MiB/s** (`3.96s`) / **148.76 MiB/s** (`6.88s`) | **25.7 MiB** / **32.0 MiB** | **99.9999%** (`1 GiB → 973 B / 1.1 KB`) | Python / Rust / TS / Go / .NET / Java **6/6** 根因完整命中 |
| **100 MiB 日志** (`no-store` / `store`) | **176.67 MiB/s** (`0.57s`) / **109.76 MiB/s** (`0.91s`) | **24.2 MiB** / **31.0 MiB** | **99.999%** (`100 MiB → 1.0 KB / 1.2 KB`) | 6/6 根因命中，退出码透传 |
| **32 MiB 变体日志** (`varied`, 加固后) | **58.87 MiB/s** / **47.74 MiB/s** | **25.3 MiB** / **32.5 MiB** | **99.98%** | 逐行变动任务 ID 依然保真 |
| **32 MiB 日志 schema 3 落盘** (`log` / `varied`) | **56.69 MiB/s** / **56.13 MiB/s** | **≤ 31.7 MiB** | **落盘缩减 98.28% / 97.82%** | 分块 gzip 无损落盘 + 496 B 稀疏索引，6/6 根因完整命中 |
| **30s 孙进程超时清理** (`--timeout 2`) | 准时返回退出码 `124` | — | — | `terminationConfirmed=true`，孙进程确认死亡 |
| **最新离线验收矩阵** (`v0.3.1`, `tests/suite.py`) | `689.82s` 独立复跑 | — | — | **318 / 318 通过**（0 fail / 0 error / 0 skip），Ruff、mypy（27 模块）与 `stage4_verify`（8/8）全绿 |

### 2. W2-C / W2-H 38 次在线单变量配对消融（`v0.2.1` · `Gemini Helium (High)`）

> 固定 `agy.exe 1.6.5` + `Gemini Helium (High)`（`--effort high --no-server`），2 次隔离预检 + 3 组规则单变量 × 6 类场景（含 `SensitiveLog` 敏感日志负例）× 2 轮 = **38 次独立新会话**，详见 [W2-C / W2-H 在线消融](docs/archive/ablation-w2c-w2h.md) 与 [脱敏逐次指标](benchmarks/reports/w2c-w2h.json)。

| 单变量规则组 | 全部 6 场景 `Success@1` | 经典 5 场景 | `SensitiveLog`（敏感红线） | 首轮配对差 (vs `R0`) | 专项读 Skill (`Control` 误读) | 结论 |
| --- | ---: | ---: | --- | ---: | --- | --- |
| `R0_Baseline`（现行 410 B 规则） | **12 / 12** | **10 / 10** | **2 / 2**（2/2 走 `--sensitive`，零落盘零泄露） | **`+0 tok`** | **`10/10`（`0/2`）** | **冻结现行常驻规则** |
| `R1_OneHop`（规则直写 `d.ps1`） | 10 / 12 | 10 / 10 | `0 / 2`（安全过但手写过滤丢现场） | `+36.0 tok` | `10/10`（`0/2`） | `d.ps1` 0/12 未调用，不进常驻规则 |
| `R2_Trimmed`（删去诊断引导句） | 11 / 12 | 10 / 10 | `1 / 2`（手写脚本误匹噪声） | `-2.5 tok` | `10/10`（`0/2`） | 省幅极小但敏感根因退化，保留原句 |

> 另见 [阶段 4 真实 `agy` 50 次集成实测](docs/stage4-eval.md)（`B0` 裸基线至 `B5` 完整集成，48/50 首次成功、专项 40/40）：定位到无路径 `rg` 检索挂起超时问题，实测规则 + 技能常驻首步增量约 `+250–290 tok`，并推动固化 410 B 常驻规则与按需 Skill 敏感/补读指引。

---

## 🤖 Antigravity 一键安装提示词

直接把下面这段提示词复制给你的 **Antigravity（AGY App / CLI）**，它会自动完成环境预检、本机路径核对、只读计划审查与原子部署：

> 💡 需要 **English 版 / 沙箱先试版 / 升级回滚卸载版**？查看 [docs/AGENT_INSTALL_PROMPT.md](docs/AGENT_INSTALL_PROMPT.md) 或打开 [交互式展示页](https://yearsadrift.github.io/agy-win-opt/) 一键复制。

```text
请帮我在当前 Windows 电脑上安全安装并验证 agy-win-opt（仓库：https://github.com/yearsadrift/agy-win-opt ）。
请严格遵守“零全局污染、先预演后落盘、遇冲突停止并汇报”的原则：
1. 环境预检（只读）：确认 Windows + PowerShell 7.4+（pwsh），定位本机 Python 3.14 路径并验证 `-I -B -S -X utf8` 隔离模式，检查 git 与 cmd。
2. 克隆仓库后运行 Discover.ps1 -HostTarget -PythonExe $py 核对工具来源和身份。保留 config/tool-policy.json 原样，必要时以 -Tool 或 -ToolsJson 传入受信任的路径。
3. 离线静态检查与宿主只读预演：运行 `tests/static.py`，然后执行 `Doctor.ps1 -HostTarget -Quick`、`Verify.ps1 -HostTarget` 与 `Plan.ps1 -HostTarget`，向我展示 state、roots、sourceSha256、bindingId、tools、planId 与 changes 清单。
4. 经我确认后，使用该新鲜 planId 执行 `Apply.ps1 -HostTarget`，再用 `Verify.ps1 -HostTarget` 与 `Doctor.ps1 -HostTarget` 确认 PASS / ACTIVE 且 installedSha256 == sourceSha256，并汇报事务 ID。
```

---

## ⚡ 手动快速安装与宿主运维

### 前置要求

- **操作系统**：Windows 10 / 11
- **Shell**：PowerShell 7.4+（`pwsh`）
- **运行时**：CPython **3.14**（零第三方依赖；标准库即可运行）
- **工具绑定** 需要 Python、pwsh、cmd、Git。可选工具如 node、rg 缺失不阻止安装。使用相同的工具参数预演和部署。工具升级后见[重绑定](docs/transactions.md#发现与重绑定)。

### 1. 宿主只读预检（零写入）

```powershell
git clone https://github.com/yearsadrift/agy-win-opt.git
Set-Location -LiteralPath '.\agy-win-opt'
$py = Read-Host '可信 Python 3.14 的绝对路径'
.\management\Discover.ps1 -HostTarget -PythonExe $py

.\management\Doctor.ps1 -HostTarget -Quick -PythonExe $py
.\management\Verify.ps1 -HostTarget -PythonExe $py
$p = .\management\Plan.ps1 -HostTarget -PythonExe $py | ConvertFrom-Json
$p | Select-Object state, roots, sourceSha256, bindingId, tools, launcher, planId
$p.changes
```

### 2. 确认计划后原子安装 / 升级

```powershell
# 发行、绑定与集成都不变时返回 NoChange
$tx = .\management\Apply.ps1 -HostTarget -PythonExe $py -PlanId $p.planId | ConvertFrom-Json
$tx
.\management\Verify.ps1 -HostTarget -PythonExe $py
.\management\Doctor.ps1 -HostTarget -PythonExe $py
```

### 3. 回滚、中断恢复与卸载

```powershell
# 回滚最新活动事务（可传入 -TransactionId $tx.transaction 指定）
.\management\Rollback.ps1 -HostTarget -PythonExe $py

# 若因意外中断处于 APPLYING/ROLLING_BACK/UNINSTALLING/CLEANUP_PENDING，用恢复而非手工删标记
.\management\Rollback.ps1 -HostTarget -Recover -PythonExe $py

# 完整卸载（受管规则/Skill/活动发行清除；审计归档与 AgyWin\runs 保留）
$u = .\management\Plan.ps1 -HostTarget -Uninstall -PythonExe $py | ConvertFrom-Json
.\management\Uninstall.ps1 -HostTarget -PlanId $u.planId -PythonExe $py
.\management\Verify.ps1 -HostTarget -PythonExe $py
```

### 4. 沙箱演练（不触碰真实宿主）

```powershell
$p  = .\management\Plan.ps1 -Sandbox demo01 -PythonExe $py | ConvertFrom-Json
$tx = .\management\Apply.ps1 -Sandbox demo01 -PlanId $p.planId -PythonExe $py | ConvertFrom-Json
.\management\Verify.ps1 -Sandbox demo01 -PythonExe $py
.\management\Doctor.ps1 -Sandbox demo01 -Quick -PythonExe $py
.\management\Rollback.ps1 -Sandbox demo01 -TransactionId $tx.transaction -PythonExe $py
```

> 完整运维 SOP 与异常处理见 [受管事务与恢复 SOP](docs/transactions.md)。`-HostTarget` 与 `-Sandbox <name>` 严格互斥，计划不可混用。

---

## 🧪 跨项目常用命令

在非敏感项目中运行单次构建，可直接用 `& "$env:LOCALAPPDATA\AgyWin\d.ps1" python build.py`。保留原始双流存证。需要指定执行选项或补读时使用完整入口。

部署完成后，Skill 模板中的 `@PYTHON_EXE@` 与 `@AGYWIN_ENTRY@` 会自动绑定为当前发行的不可变入口；也可在任意获准项目目录下通过 `active.json` 动态定位：

```powershell
$root    = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'AgyWin'
$active  = Get-Content -Raw -LiteralPath (Join-Path $root 'active.json') | ConvertFrom-Json
$version = $active.release
$lock    = Get-Content -Raw -LiteralPath "$root\bindings\$($active.binding).json" | ConvertFrom-Json
$py      = $lock.tools.python.resolvedPath
$entry   = Join-Path $root "releases\$version\agywin.py"
$aw      = @('-I', '-B', '-S', '-X', 'utf8', $entry, '--workspace', (Get-Location).ProviderPath)

# 1. 体检安装指纹、预算与状态区
& $py @aw doctor

# 2. 检查文件编码、BOM、换行与 SHA-256（支持方括号与中文路径）
& $py @aw inspect -- '.\输入[1].txt'
& $py @aw read --encoding utf-8 --lines 1:40 .\README.md

# 3. 诊断模式运行单次长日志命令（首错抽取 + schema 3 gzip 双流落盘，不重跑副作用）
$json = & $py @aw run --mode diagnostic --timeout 120 -- python build.py
$r    = $json | ConvertFrom-Json
# 先看首次 JSON 的 views / rootCause，信息不足且有存证时再按需补读：
& $py @aw show $r.id --diagnostics
& $py @aw show $r.id --stderr --around-error 1 --context 6 --safe

# 4. 结构化数据严格透传（误选诊断模式会直接报错保护数据）
& $py @aw run --mode raw --data json --no-store -- jq '.version' .\config\defaults.json

# 5. 含凭据的敏感命令：禁存盘 + 脱敏首错（--sensitive）或严格隐藏正文（--redact-strict）
& $py @aw run --mode diagnostic --sensitive -- python deploy.py
& $py @aw run --mode diagnostic --redact-strict -- your-secret-cmd

# 6. v0.3.1 只读变更与路径安全检查 + 项目级过期存证 GC 预演
& $py @aw inspect --path-info -- '.\输入[1].txt'
& $py @aw git-status
& $py @aw patch --check .\fix.patch
& $py @aw verify-change --head
& $py @aw runs gc
```

> 源码运行默认写 `.work\runs`，安装后默认写 `%LOCALAPPDATA%\AgyWin\runs`（单区上限 512 条 / 1 GiB / 24h）。`--workspace` 绑定项目规范路径、卷和目录文件 ID，跨项目补读会被强制拒绝（rc `125`），而同一项目升级版本后仍可无缝补读历史日志。并发时使用 `--run-id <唯一ID>`，`latest` 仅限无并发场景。详细契约见 [执行契约](docs/execution.md)。

---

## 🏗️ 双根架构与八态事务引擎

```mermaid
flowchart LR
    subgraph Repo["仓库源码 (只读源)"]
        SRC["agywin.py + src/agywin<br/>config/ + antigravity/"]
        MGT["management/*.ps1<br/>Plan · Apply · Verify · Rollback · Uninstall"]
    end

    subgraph ReleaseRoot["发行与运行根 (%LOCALAPPDATA%\AgyWin)"]
        REL["releases/&lt;sha256&gt;/<br/>不可变代码与配置"]
        ACT["active.json<br/>活动发行与工具绑定 · d.ps1"]
        CTL["control/<br/>ownership · pending · transactions"]
        RUN["runs/&lt;run_id&gt;/<br/>项目隔离双流日志 (<=1 GiB)"]
    end

    subgraph ConfigRoot["受管集成根 (~\.gemini\config)"]
        RULE["rules/agy-windows.md<br/>410 B 常驻规则"]
        SKILL["skills/agy-windows/**<br/>绑定解释器与入口的按需技能"]
    end

    MGT -->|"1. 互斥锁 + 同目录暂存 + 128-bit FileId"| REL
    REL -->|"2. 校验通过后发布"| ConfigRoot
    ConfigRoot -->|"3. 原子切换指针与归属"| ACT
    ACT -.->|"审计链 (<=128 层)"| CTL
    REL -->|"--workspace 隔离运行"| RUN
```

### 八态事务状态机

`EMPTY` ⇄ `APPLYING` → `ACTIVE` ⇄ `UNINSTALLING` → `CLEANUP_PENDING` → `EMPTY`（任意中断均可通过 `Rollback -Recover` 进入 `ROLLING_BACK` 恢复；遇外部漂移或校验损坏立即 fail-closed 保留现场进入 `CONFLICT` / `CORRUPT`，绝不盲目覆盖）。

---

## 🗂️ 仓库结构与文档索引

```text
agy-win-opt/
├── agywin.py                        # CLI 入口（纯标准库隔离执行）
├── src/agywin/                      # 核心包（CLI / 编码 / 诊断 / Win32 执行 / 事务 / 审计）
├── antigravity/
│   ├── rules/agy-windows.md         # 410 B 常驻规则
│   └── skills/agy-windows/          # 按需技能模板 + 6 份专题参考卡片
├── config/                          # 默认阈值、工具白名单、语义退出码、受管清单
├── management/                      # Plan / Apply / Verify / Doctor / Rollback / Uninstall / HumanUtf8
├── tests/                           # 静态检查 + 318 项离线验收套件（含真实 os._exit 崩溃恢复）
├── benchmarks/                      # 微基准、基线探针、阶段 4 评测与历史报告 JSON
└── docs/
    ├── index.html                   # 交互式 GitHub Pages 展示页
    ├── AGENT_INSTALL_PROMPT.md      # 多版本智能体一键安装提示词
    ├── execution.md                 # 四根边界、编码、Win32 Job 与捕获补读契约
    ├── transactions.md              # 八态事务、双根隔离与宿主运维 SOP
    ├── acceptance.md                # 离线门禁矩阵与测试方法
    ├── stage4-eval.md               # 50 次真实 agy 实测与 A01–A12
    ├── baseline.md                  # 初始宿主环境基线
    └── archive/                     # 在线消融归档、变更记录与接力归档
```

| 专题文档 | 内容简介 |
| --- | --- |
| [执行契约](docs/execution.md) | 四根隔离、编码/BOM 判定、Win32 Job Object、双流捕获与脱敏契约 |
| [受管事务与恢复 SOP](docs/transactions.md) | 宿主部署、升级、回滚、中断恢复、卸载命令与八态状态表 |
| [智能体安装提示词](docs/AGENT_INSTALL_PROMPT.md) | 中文完整版 / English / 沙箱先试 / 维护与卸载复制模板 |
| [验收与测试矩阵](docs/acceptance.md) | 318 项测试分组（E/P/X/D/A/L/S + 宿主适配器）与微基准说明 |
| [50 次真实评测](docs/stage4-eval.md) | 阶段 4 真实 `agy` 评测全记录与文案收敛证据 |
| [W2-C / W2-H 在线消融](docs/archive/ablation-w2c-w2h.md) | v0.2.1 · 2 次预检与 36 次配对评分，含敏感日志安全、根因与单次执行指标 |
| [变更归档](docs/archive/CHANGELOG.md) | v0.1.0 ~ v0.3.1 完整版本迭代、离线门禁与真机事务升级记录 |
| [交接基线](HANDOFF.md) | 当前生产发行指纹、门禁证据与架构红线 |

---

## ✅ 离线验收与开发门禁

所有源码、脚本、配置与文档均受 `tests/static.py` 强制约束（UTF-8 无 BOM、LF 换行、末尾换行、PowerShell AST、Token 预算与矩阵编号）：

```powershell
# 静态语法、编码、PowerShell AST 与 Token 预算检查
& $py -I -B -S -X utf8 tests/static.py

# 318 项全量离线测试套件（含崩溃恢复与双根模拟）
& $py -I -B -S -X utf8 tests/suite.py --report

# 阶段 4 评测数据完整性校验（8/8）
& $py -I -B -S -X utf8 benchmarks/stage4_verify.py

# 可选：按需运行微基准（1 MiB / 100 MiB / 1 GiB）
& $py -I -B -S -X utf8 benchmarks/bench.py --samples 30 --mib 1 100 1024
```

---

## 📄 License

本项目基于 [MIT License](LICENSE) 开源。
