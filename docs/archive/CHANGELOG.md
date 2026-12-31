# 项目阶段变更归档（CHANGELOG）

> Layer 3 冷归档：仅按需查阅，严禁将历史段落回写至 [HANDOFF.md](../../HANDOFF.md)。单文件限 `≤ 40 KB / ≤ 700 行`，统一 UTF-8 无 BOM + LF。

---

## 2026-12-31 · v0.3.1 诊断与变更核验修复及真机升级

- `a4dd618` 归档 [W2-C / W2-H](ablation-w2c-w2h.md) 和[脱敏指标](../../benchmarks/reports/w2c-w2h.json)。v0.2.1 共 2 次预检与 36 次配对评分，保留 R0。`c7fdcc7` 补齐按需 Skill、5 份参考与 CLI 帮助，取消示例自动补读。常驻规则、发现元数据及 `wsl.md` 保持原样。
- 修复环境变量凭据跨窗及结构化诊断漏遮。`verify-change --head` 按提交树真实路径忽略大小写唯一匹配，冲突显式失败。单行首次建立 LF / CRLF 与末尾换行独立核对。项目 `runs gc` 报告确认归属的异常清单，隐藏其他项目和未知记录。
- [验收矩阵](../acceptance.md)新增 4 个编号及 2 个未编号用例。318/318 全过，0 失败、0 错误、0 跳过，含发现 689.821 s。静态 191 项、Ruff、mypy 27 个源码文件和阶段 4 回放 8/8 均返回 0。规则 410 B、159/160 tok，常驻 239/300 tok，Skill 模板 961/1200 tok，参考 6 份。
- 宿主从 v0.3.0 事务 `33f4b6d33b084829a53dc4dc2d905080` 升至 `6eb6ceb1de254a7bac13f742a8b3dce5`。升级 `planId` 为 `c12378a61badc714484f4b64a197c727a7809da462e0ccd0c067d7e15364e933`。新增 42 个发行文件，替换集成 Skill、5 份参考与活动指针。保留五个旧发行，短入口、规则和工具绑定未重写。
- `installedSha256 == sourceSha256 == release` 为 `082f670b26a4860e51a92f0b68298f45d586ab8b5734ed2d9bd80d1bc47b669f`。沿用 `bindingId` 为 `4796bebc2d4252c5fddfdb60bc262d3c20db45004390e4f9667ecc8d26db8b98`。`Verify` 与完整 `Doctor` 均为 `PASS / ACTIVE`，工具 18/18。
- 外部中文方括号项目验证敏感禁存盘、错写大小写的 HEAD 基线与契约、短入口 schema 3 诊断和按 ID 补读。定向清除 1 条冒烟记录，原有记录保留，临时目录已删除。复验 `PASS / ACTIVE`，再次预演 `0 changes`。本轮仅本地提交，交接时尚未推送。

## 2026-12-30 · v0.3.0（Wave 3 只读变更检查与 schema 3 存证）及真机升级

- **本地提交 `1853685`** 共 25 个文件。新增 `inspect --path-info`、`git-status`、`patch --check` 与 `verify-change`，支持路径风险识别、Git 状态、统一差异预检及按摘要、快照或 HEAD 核验改动。schema 3 分别记录接收、原文和落盘的长度与 SHA-256，支持 gzip、索引补读和项目级 `runs gc`，兼读 schema 2。见[执行契约](../execution.md)与[事务 SOP](../transactions.md)。
- **回归与门禁**恢复宿主 `runs`、P08、P09、D19、D24 的真实 `mklink /J` 夹具。全量 [312/312](../../benchmarks/reports/acceptance.json) 通过，原 261 项保留，新增 51 项，0 失败、0 错误、0 跳过，含发现耗时 618.930 s。静态矩阵 187 项、隔离 Ruff、mypy（27 个源码文件）和阶段 4 回放 8/8 全过。规则 159/160、Skill 模板 765/1200、常驻 239/300，6 份参考未变。
- **真机原子升级**由 v0.2.1 事务 `6c9ad4dd0ecb482abb545cb6caf4c75a` 升级至 `33f4b6d33b084829a53dc4dc2d905080`。不传 `-PythonExe` 或 `-Tool`，`planId` 为 `b8ededef6255462c13c00bd9cf9461f135b07352e39dec2ccb03f9256fc2269c`。44 项变更包括新增 42 个发行文件、替换集成 `SKILL.md` 和 `active.json`。保留四个旧发行，短入口、集成规则、参考和绑定文件均未重写。
  - `release`、`sourceSha256`、`installedSha256` 一致，均为 `668a345fc59dac1e9cef6517d963720b5e111b62e8143582d4e66bf17a5dfbc3`。沿用 `bindingId` 为 `4796bebc2d4252c5fddfdb60bc262d3c20db45004390e4f9667ecc8d26db8b98`，18/18 项工具通过校验。`Verify` 和完整 `Doctor` 均为 `PASS / ACTIVE`。
  - 外部中文方括号目录实测短入口和哈希入口。schema 3 将 1,200,023 B 的 stdout 存为 12,280 B gzip 和 16 B 索引。元数据、诊断、错误上下文、原始字节和运行列表核验通过。GBK 回溯显式指定编码后与 `python -X utf8` 默认补读均定位到第 3 行。路径边界、独立仓库 `git-status`、补丁只读预检和 `verify-change --head` 通过。
  - 项目 GC 回收 1 条模拟过期记录（287 B），保留 2 条新记录。按项目核对两条运行 ID 后经 `RunsPrune` 回收 25,068 B，原有宿主记录保留。外部目录已删除，复验 `Verify` 为 `PASS / ACTIVE`，`Plan` 为 `0 changes`。

## 2026-12-30 · v0.2.1（Wave 2B 多生态结构化诊断、索引补读、管道强化与冷启动优化）与真机升级

- **实施范围**（提交 `648c611`，共 29 个文件，零常驻规则/Skill 变更、零在线模型消耗）：
  - **W2-D 多生态结构化诊断**：新增 `src/agywin/parsers/{__init__,generic,python,javascript,native_build,dotnet,jvm}.py`，仅消费脱敏后展示窗，惰性解析 Python/pytest/mypy/ruff、TS/Node/Vite/Webpack/ESLint、Rust/cargo、Go、.NET/MSBuild、C++/MSVC/CMake/Ninja、Java/Maven/Gradle、PowerShell 与 Git/Docker；保留 `firstError` 兼容并新增 `firstDiagnostic`、`rootCause`、`diagnostics` 与全任务 `Budget` 去重/JSON 总预算保护（离线语料正例 32/32、对抗负例 0/32 误报、既有合成根因 6/6，16 段管道 JSON `16,133 B < 16 KiB`）。
  - **W2-E 多流编码、稀疏索引与并发补读**：新增 [replay.py](../../src/agywin/replay.py)、`run --stream-encoding`、超长行字节/字符偏移与未闭合 ANSI 控制串标记 `terminalSequenceIncomplete`；捕获期流式写出紧凑二进制稀疏索引（32 MiB 仅 `496–512 B`、`0.0015%`，纳入 `managedFiles` 与身份核验，`show` 保持整流 SHA-256 校验后再定位）；新增 `show --around-error`/`--context`/`--bytes`/`--diagnostics` 与 `runs list --limit` 及 `latest` 并发歧义提示。
  - **W2-F 脚本分级适配、内联管道与结构化退出码**：新增受控 Node CLI 适配器（不放宽通用 `.cmd` 特殊字符拒绝表）、`--pipeline-json` 与 `--pipeline` 清单大小限制；[exit-codes.json](../../config/exit-codes.json) 升级为结构化 `class`/`isFailure` 分类并加固带值选项与 `--` 解析。
  - **W2-G 按需加载冷启动优化**：按子命令惰性构建解析器与延迟系统查询/模块导入，优化 `Capture` 初始化；[bench.py](../../benchmarks/bench.py) 交错对照 v0.2.0 → v0.2.1：`--help` 降 27.2%、`raw --no-store` 降 11.4%、`diagnostic` 默认降 10.6%、512 条记录初始化降 60.9%（32 MiB 峰值工作集 `≤32.1 MiB`）。同步更新 [execution.md](../execution.md)、[transactions.md](../transactions.md) 与 [acceptance.md](../acceptance.md)。
- **离线门禁与真机升级验证**：
  - 独立复跑 `tests/static.py`、`ruff`、`mypy`（22 个源码文件）、`benchmarks/stage4_verify.py`（8/8）及 `tests/suite.py`（**261/261** 通过，`572.27 s`，0 fail / 0 error / 0 skip，原 218 项全保留 + 新增 43 项）。新发行指纹 `cdce44ec8acad4468f6f93ad50c42f43d456fd347bdfebaf8f6a56f8117724b9`。
  - 真机由 v0.2.0（事务 `108db07c1a6748c8a77cdaf829054c00`）经不带 `-PythonExe`/`-Tool` 的 `Plan -HostTarget`（`planId=7802e097b04366d621744b364a21c3af6095d2630390fa20b217a873f2db0b21`，39 项增量变更，自动沿用 18 项绑定 `4796bebc...`）原子升级至 v0.2.1（新活动事务 `6c9ad4dd0ecb482abb545cb6caf4c75a`），`Verify` 与完整 `Doctor` 均为 `PASS / ACTIVE`。
  - 外部中文方括号目录跨项目冒烟通过：`d.ps1 python .\boom.py` 精准定位 Python Traceback 根因、`show --diagnostics`/`--around-error`/`--bytes`、`--pipeline-json` 与 `runs list` 全过，冒烟记录经 `RunsPrune` 清理后复验 `Verify` 为 `PASS / ACTIVE` 且 `Plan` 返回 `0 changes`。

## 2026-12-30 · v0.2.0（Wave 2A 跨机工具锁解耦 + 受管短入口 `d.ps1`）与真机升级

- **实施范围**（提交 `3670c3f`，共 28 个文件，零常驻规则/Skill 变更、零在线模型消耗）：
  - **W2-A 跨机器工具锁解耦**：[tool-policy.json](../../config/tool-policy.json) 升级为 schema 3 纯能力声明（核心 4 项 `python`/`pwsh`/`cmd`/`git`，可选 14 项含 `node`/`rg`，零本机盘符硬编码），实现跨 Windows 机器一致 `sourceSha256`；新增 [bindings.py](../../src/agywin/bindings.py) 生成以 SHA-256 命名的不可变绑定快照 `bindings/<bindingId>.json`，记录 `path`/`resolvedPath`/`volumeSerial`/`fileId`/`sha256`/`source`；新增 [Discover.ps1](../../management/Discover.ps1) 与 `Plan.ps1 -Rebind` / `Apply.ps1 -Rebind`（`RebindPlan`/`RebindApply`）；[management/_common.ps1](../../management/_common.ps1) 通过 `Get-AgyBoundPython` 解除对硬编码路径的依赖；运行时 `running()` 持命名读租约并 pin 住可执行文件句柄，任何身份漂移立报 `TOOL_DRIFT`。
  - **W2-B 无全局 PATH 污染受管短入口 `d.ps1` 与双向迁移**：新增 [d.ps1](../../src/agywin/d.ps1) 模板并纳入八态原子事务（`releases/** → bindings/** → gemini/config/** → d.ps1 → active.json → ownership.json`），当前 pwsh 进程内直调绑定 Python、Win32 命名 `EventWaitHandle` 读写租约互斥、全链路重解析点与 SHA-256 核验、PowerShell AST 还原裸 `--`、维护态返回 `TRANSACTION_PENDING`（rc `125`）；新版事务归档独立存放在 `binding-transactions/` 保持旧 `control/transactions/` 洁净，确保 v0.1.1 ↔ v0.2.0 升级与原子回滚后旧管理器 `Verify` 仍为 `PASS / ACTIVE`。同步更新 [execution.md](../execution.md)、[transactions.md](../transactions.md)、[acceptance.md](../acceptance.md)、[AGENT_INSTALL_PROMPT.md](../AGENT_INSTALL_PROMPT.md) 与 [README.md](../../README.md)。
- **离线门禁与真机升级验证**：
  - 独立复跑 `tests/static.py`、`ruff`、`mypy`（14 个模块）、`benchmarks/stage4_verify.py`（8/8）及 `tests/suite.py`（**218/218** 通过，`544.78 s`，0 fail / 0 error / 0 skip，原 191 项全保留 + 新增 27 项）；[launcher.py](../../benchmarks/launcher.py) 实测 `d.ps1` 暖样本额外启动耗时中位数 `+17.30 ms`（逐轮配对 `+24.20 ms`），达标 `≤25 ms`。新发行指纹 `dad90e314f987f0c432ebf727c62854328c855f89f185262d3862c33de5342c9`。
  - 真机由 v0.1.1（事务 `18fd76b4d9174f5d9a3f844247ced1e3`）经 `Discover -HostTarget` → `Plan -HostTarget -Tool 'node=D:\node.js\node.exe'`（`planId=86d030a52f1d5676c3e9e74122883bc88e14e0971a18b7850ac50310998405c6`，33 项增量变更）原子升级至 v0.2.0（新活动事务 `108db07c1a6748c8a77cdaf829054c00`，`bindingId=4796bebc2d4252c5fddfdb60bc262d3c20db45004390e4f9667ecc8d26db8b98`，18/18 工具全验通过）；不传 `-PythonExe` 的 `Verify` 与完整 `Doctor` 均为 `PASS / ACTIVE`。
  - 外部中文方括号目录跨项目冒烟通过：`d.ps1` 精准透传裸 `--`/`-Verbose`/`中文[1]` 与退出码、`d.ps1 node` 命中绑定 `v24.22.3`、旧哈希入口 `doctor` 与 `show --encoding utf-8 --lines 1:5 --safe` 均正常，冒烟记录经 `RunsPrune` 清理后宿主复验 `Verify` 为 `PASS / ACTIVE` 且不带 `-Tool` 的 `Plan` 返回 `0 changes`。

## 2026-12-30 · v0.1.1（Wave 1 生产安全、事务恢复与证据加固）与真机升级

- **实施范围**（提交 `2bc984e`，共 32 个文件，零常驻规则/Skill 变更、零在线模型消耗）：
  - **W1-A 事务恢复加固**：修复 `Host.pending_id()` 在控制区暂存落盘后误判未知控制文件的恢复盲区，按活动事务状态精确推导唯一合法暂存路径；`preflight()` 与 `check_cleanup()` 补齐完整前驱链历史目录身份预检；`recover_unmarked()` 受控闭合未开始孤立归档与 `.pending-*` 暂存中断窗口。
  - **W1-B 跨项目日志治理**：`store.py` 改为四级淘汰优先级，解决他项目过期日志饿死新项目问题且严守未过期跨项目隔离；回收删除前以 Win32 `FileDispositionInfo` 绑定已通过清单/大小/SHA-256/FileId/ADS 核验的句柄消除 TOCTOU 竞争（漂移拒删报 `evidence_drift`）；收紧 `--hours`/`--max-bytes` 不突破区域硬上限；`management/admin.py`（及 `manage.py`）新增 `RunsPlan` 与 `RunsPrune`。
  - **W1-C 取消与 Job 收尾**：`runner.py` 主线程将 `SIGINT` 转为取消事件并统一进入终止、排空、存证收尾，返回退出码 `130` 与可查询取消元数据；`native.py` 接入 `QueryInformationJobObject` 核验 `jobActiveProcesses == 0`；区分队列背压与 `--idle` 空闲超时，并将运行区锁等待纳入总超时预算。
  - **W1-D 脱敏与安全补读**：统一 `diagnostics.py` 的 `Filter` 跨窗/裸 `\r` 状态机，修复多行 PEM 跨 4096 扫描窗切分泄漏，扩展 URL 认证/Authorization 头/常见合成令牌识别；新增 `show --safe` 文本补读脱敏通道（从流首推进跨行状态，与 `--raw` 互斥）；通过无凭据块形状缓存将 32 MiB 变化日志耗时在同机配对测量中降低 34%–37%。
  - **W1-E / W1-F 边界与评测修复**：收敛 `-Sandbox` 及无目标 `Doctor` 与 `benchmarks/stage4_*` 脚本对非受管共享配置的枚举；修复 `stage4_cases.py` 副作用计数、`.agents` 过滤与 `stage4_verify.py` 前缀放行漏洞，补充 `bench.py` 四模式启动及慢路径指标并新增 [test_benchmarks.py](../../tests/test_benchmarks.py)。同步更新 [execution.md](../execution.md)、[transactions.md](../transactions.md)、[acceptance.md](../acceptance.md)。
- **离线门禁与真机升级验证**：
  - 独立复跑 `tests/static.py`、`ruff`、`mypy`（13 模块）、`benchmarks/stage4_verify.py`（8/8）及 `tests/suite.py`（**191/191** 通过，`347.95 s`，0 fail / 0 error / 0 skip，原 156 项全保留 + 新增 35 项）。新发行指纹 `2b4a607fb264b72687a0063b6f55c8911241ba27e03fa67bf8b2fed7b03a8c51`。
  - 真机由 v0.1.0（事务 `c48cbee59d8643c5a27b95d231d4d090`）经 `Plan -HostTarget`（`planId=58a126928f4986d0d97af7e1ce57a0d9ceff2d1ee6c847d8cc2eb8ec76c77abb`，29 项增量变更）原子升级至 v0.1.1（新活动事务 `18fd76b4d9174f5d9a3f844247ced1e3`），`Verify` 与完整 `Doctor` 均为 `PASS / ACTIVE`（`installedSha256 == sourceSha256`）。
  - 外部中文方括号目录跨项目冒烟验证通过：`doctor`、`run --mode diagnostic`、`show --safe`、`show --safe --raw`（rc `125`）及 `RunsPlan/RunsPrune` 定向清理均通过，复验宿主 `Verify` 保持 `PASS / ACTIVE` 且幂等 `Plan` 零变更。

## 2026-12-29 · 新旧版本配对消融验证（只读评估）

- **实验范围**：在用户明确解除旧项目只读禁令后，执行 `agy-cli-opt v0.2.6` vs `agy-win-opt v0.1.0`（阶段 4.5+5）5 组单变量 × 5 场景 × 2 轮共 50 次真实 `agy 1.6.5` 配对实测（`gemini-4-hydrogen-low --effort low --no-server`，`integrationScope=home`）与 6 项离线微基准/故障护栏对比；全程只读，发行源码、指纹与宿主生产态零改动。详表见[消融归档](ablation-old-vs-new.md)。
- **核心结论**：
  - 证伪旧版 5 项全局 HKCU 环境变量（`A1_OldFull` vs `A2_OldNoEnv` 同为 10/10，移除后更快更省：`160.87s / 440.3k` vs `172.00s / 494.6k` 总提示量）。
  - 验证新版常驻税直降 64%–74%（首轮增量 `+300/+412` vs 旧版 `+1,165` tokens/轮），彻底消除裸基线 `Control` 2/2 `rg` 挂起，且在 `20.97 MiB`（>16 MiB）超大日志、双流 JSON 隔离与 Win32 Job 孙进程超时清理护栏上完胜旧版 `agy-distill.exe`。
  - 暴露新版唯一短板：阶段 4.5 文案下自然读取 `agy-windows` 仍 `0/8`、自然调用 `agywin.py` `0/10`，而旧版凭 1 跳直调在 `BigLog` 达 `4/4`（单命令 `2,826 B`、`11.6–13.2s`）。维持当前生产态不回退，后续可按需评估无全局污染的 1 跳入口融合或进一步精简规则。

## 2026-12-29 · 阶段 5 独立复核、真机实装与回滚演练收口

- **独立离线门禁与抽审**：在 `D:\Agent\agy-win-opt` 独立复跑 `tests/static.py`、隔离 `ruff`、隔离 `mypy`（13 模块）、`tests/suite.py --report`（**156/156** 通过，`221.65 s`，0 fail / 0 error / 0 skip）与 `benchmarks/stage4_verify.py`（**8/8** 通过），抽审 `manage.py`/`targets.py`/`common.py`/`store.py`/`doctor.py` 及管理脚本确认无回归。发行指纹维持 `041b758f55f57aa4dd78ef86df076edd3d12d18763ef1f1f467e65c1a5a1aadb`。
- **只读预检与真机实装**：记录 `~\.gemini\config` 既有 39 项基线哈希后，通过 `Doctor -HostTarget -Quick`（`PASS / EMPTY`）、`Verify -HostTarget`（`Empty`）与 `Plan -HostTarget`（`EMPTY`，36 项创建，`planId=77461ac3205052861100332833391617706c0852d965a6546b067402bc2bd127`）。执行首次 `Apply -HostTarget`（事务 `002c9627119e45cb9b98350c73f57b7f`），`Verify`（`PASS / ACTIVE`）与完整 `Doctor`（`PASS`，`installedSha256 == sourceSha256`）通过。
- **跨项目运行与零漂移验证**：在独立外部中文与方括号目录实测已安装发行版 `doctor`/`inspect`/`read`/`run --mode diagnostic`/`show` 及跨项目隔离（rc `125`），确认日志落入 `%LOCALAPPDATA%\AgyWin\runs`（示例记录 `78e5ba3a2e6d4a7cbb0c281767daeffa`），临时项目与发行目录无额外状态文件，发行目录 27 个文件零漂移，`Verify` 仍为 `PASS`。
- **真机回滚与生产重装**：执行 `Rollback -HostTarget -TransactionId 002c9627119e45cb9b98350c73f57b7f` 回到 `EMPTY`，确认规则/Skill/指针/发行目录已清除、归档与运行日志按约保留、既有 38 项非受管配置与 PowerShell 7 `$PROFILE` 零变化（`remote_plugin_sync_state.json` 仅在实装前由 Antigravity 后台周期更新）。随后重新 `Plan` + `Apply` 完成最终生产实装（活动事务 `c48cbee59d8643c5a27b95d231d4d090`），`Verify`/`Doctor` 全绿且幂等 `Apply` 返回 `NoChange`。
- **真实 `agy` 1.6.5 轻量冒烟**：两次最小 `--no-server --model gemini-4-hydrogen-low --effort low --print`（0 工具调用）验证已加载 `agy-windows.md` 常驻规则及 `/agy-windows` 技能展开（返回绑定指纹前 12 位 `041b758f55f5` 与 `--workspace` 前置约定）；`agy plugin list` 与 `agy mcp list` 确认既有 2 插件与 2 MCP 服务完好。接力单归档至 [20261229-stage5-verify-deploy.md](relays/20261229-stage5-verify-deploy.md)。

## 2026-12-29 · 阶段 4.5 与阶段 5

- [规则](../../antigravity/rules/agy-windows.md)明确 `rg` 搜内容时指定文件或 `.`，管道输入除外。单次长日志改为执行前查看诊断示例。[Skill](../../antigravity/skills/agy-windows/SKILL.md) 保留手动入口和 `--workspace`。估算规则 159、Skill 765、当前路径渲染后 806、常驻发现 239。
- 宿主和沙箱共用[八态事务](../transactions.md)。六个管理脚本支持 `-HostTarget`。双根按 Known Folder 定位，模板绑定已验证解释器和不可变入口。运行记录默认写入 `AgyWin\runs`，安装版按项目补读。
- 隔离测试增加宿主适配器全生命周期、文件身份和共享配置保护、PowerShell 参数、实际渲染示例、升级与卸载硬中断恢复。真实宿主只读预演 EMPTY，Doctor PASS，Verify Empty。独立复验窗口内 6 个授权位置未变，较早观察到配置父目录时间变化。见[只读证据](../../benchmarks/reports/stage5-readonly.json)。
- 发行指纹 `041b758f55f57aa4dd78ef86df076edd3d12d18763ef1f1f467e65c1a5a1aadb`。156/156 通过，耗时 248.89 秒，失败、错误和跳过均为 0。阶段 4 离线回放 8/8。无新增模型调用，未对真实宿主执行写操作。独立验收后再做宿主实装与回滚。

## 2026-12-29 · 阶段 4 实测

- [50 次真实调用与 A01–A12](../stage4-eval.md) 记录成功 48/50，专项 40/40，控制题 8/10。两次超时均在没有搜索路径的 `rg` 命令之后出现。专项自然读取 0/24，手动 A04 成功。版本证据分段，保留原始报告，不将耗时差归因于辅助程序。

## 2026-12-29 · 两轮加固

- 执行层补强工程隔离、编码、进程树、退出码和日志证据。事务层加入卷与 128 位 FileId、安全描述符、硬中断恢复、归档历史与目录归属。两次全量回归均为 151/151，上一发行指纹 `11da7d08b95e6ee272223839a3f285d5c57f114820960977d62f8c2dd8fecd9d`。

## 2026-12-29 · v0.1.0 阶段 1–3 工作区构建与验收

- **范围**：在空白目录 `D:\Agent\agy-win-opt` 内从零构建面向 Windows 上 Antigravity App 与 `agy` CLI 的运行底座（阶段 1–3，不修改真实宿主 `~/.gemini/config/`、注册表、PATH、全局环境变量或 PowerShell Profile）。
- **核心交付**：
  - 认知层：[agy-windows.md](../../antigravity/rules/agy-windows.md)（`348 B` / 估约 `134 tokens`）与 [SKILL.md](../../antigravity/skills/agy-windows/SKILL.md)（`1,431 B` / 估约 `532 tokens` + 6 份 `references/`，常驻合计估约 `214 tokens`）。
  - 核心辅助程序：[agywin.py](../../agywin.py) 与 [src/agywin/](../../src/agywin/)（CPython 3.14 标准库零依赖，覆盖 5 层编码契约、原生参数与路径安全、双流并发排空、Win32 Job Object 进程树与超时、`raw`/`text`/`diagnostic` 三模式、多语言根因首错提取、运行存证与 `show` 补读）。
  - 管理平面与基线：[management/](../../management/) 沙箱事务脚本（`Plan`/`Apply`/`Verify`/`Doctor`/`Rollback`/`Uninstall`/`HumanUtf8`），以及 [baseline.md](../baseline.md)、[execution.md](../execution.md)、[transactions.md](../transactions.md)、[acceptance.md](../acceptance.md)。
- **验证结果**：
  - `tests/static.py` 通过（57 项矩阵编号、Python AST、PowerShell Parser、JSON、frontmatter、预算与链接全部通过）。
  - `tests/suite.py --report` 通过 **72/72**（`21.83 s`，`sourceSha256=4e2865ad0712a6214a97e7a61614cc28b47830c6d6a5b711c833bffc832a86bc`）。
  - `benchmarks/bench.py` 完成 30 轮暖启动与 `1/100/1024 MiB` 日志压测（`1 GiB` 日志峰值工作集 `25.65–31.95 MiB`，压缩率 `99.9999%`，根因召回 `6/6`）。
- **交接体系**：初始化三层交接文档（[HANDOFF.md](../../HANDOFF.md)、[TEMPLATE.md](../relay/TEMPLATE.md)、本归档），并通过 `Check-HandoffBudget.ps1` 与 `tests/static.py` 双门禁。
