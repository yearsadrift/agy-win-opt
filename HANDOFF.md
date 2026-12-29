# agywin 交接基线

2026-12-29 · `D:\Agent\agy-win-opt` · 阶段 5 真实宿主实装与回滚演练已完成（宿主 `ACTIVE`）。已初始化 Git 并发布至 `https://github.com/yearsadrift/agy-win-opt`（`main`），无活动接力单。

## 生产状态与发行证据

- **宿主实装态**：`ACTIVE`（`Verify` `PASS / ACTIVE`、`Doctor` `PASS`、`installedSha256 == sourceSha256`）。发行根 `C:\Users\Administrator\AppData\Local\AgyWin`，集成根 `C:\Users\Administrator\.gemini\config`（受管范围仅 `rules\agy-windows.md` 与 `skills\agy-windows\**`，渲染后 `SKILL.md` 为 `2,171 B`，绑定 `E:\c6_python\python.exe` 与当前发行入口）。
- **发行指纹与活动事务**：`sourceSha256` 为 `041b758f55f57aa4dd78ef86df076edd3d12d18763ef1f1f467e65c1a5a1aadb`（按 `config/managed-files.json` 计算，包内版本字段 `0.1.0`）。当前生产活动事务 ID：`c48cbee59d8643c5a27b95d231d4d090`。演练首笔事务 `002c9627119e45cb9b98350c73f57b7f` 已真机回滚至 `EMPTY` 并闭环归档于 `AgyWin\control\transactions\`。
- **独立离线门禁**：`tests/static.py`、隔离 `ruff`、隔离 `mypy`（13 模块）均 exit `0`。`tests/suite.py --report` 独立复跑 **156/156** 通过（`221.65 s`，0 fail / 0 error / 0 skip，见[验收记录](benchmarks/reports/acceptance.json)与[矩阵](docs/acceptance.md)）。`benchmarks/stage4_verify.py` **8/8** 通过。[阶段 4](docs/stage4-eval.md) 50 次基线（48/50，[报告](benchmarks/reports/stage4-eval.json) SHA-256 `6bb482d526fdc496335dba13b8f7598020ae3f747b62bb0a6dd67f9ea484eb53`）保持未变。静态估算规则 159/160、Skill 模板 765/1,200、常驻 239/300、参考 6 份。
- **真机实装、回滚与冒烟证据**：
  - 只读预检：`Doctor -HostTarget -Quick`（`PASS / EMPTY`）、`Verify -HostTarget`（`Empty`）、`Plan -HostTarget`（`EMPTY`，36 项创建，指纹一致）。
  - 跨项目运行：在独立外部中文与方括号目录调用已安装 `releases\<sha256>\agywin.py --workspace <ext>` 完成 `doctor`/`inspect`/`read`/`run --mode diagnostic`/`show` 及跨项目隔离拒绝（rc `125`）；日志落入 `%LOCALAPPDATA%\AgyWin\runs`，发行目录 27 个文件零漂移，`Verify` 保持 `PASS`。
  - 真机回滚与重装：回滚 `002c9627119e45cb9b98350c73f57b7f` 后回到 `EMPTY`，受管规则/Skill/指针/发行目录已清除，归档与运行日志按约保留；既有 38 项非受管配置与 PowerShell 7 `$PROFILE`（仍不存在）零变化（仅 Antigravity 后台周期更新的 `remote_plugin_sync_state.json` 于实装前变动）。重新 `Plan` + `Apply` 落盘生产态，复跑 `Apply` 返回 `NoChange`。
  - `agy` 1.6.5 轻量冒烟：两次 `--no-server --model gemini-4-hydrogen-low --effort low --print`（0 工具调用）实测确认 `agy-windows.md` 常驻规则生效（`-LiteralPath`、`rg` 显式路径、输出不全补读不重跑）且 `/agy-windows` 展开读取到已绑定发行哈希 `041b758f55f5` 与 `--workspace` 前置约定；既有 2 插件与 2 MCP 服务完好。App GUI 多根与热重载仍待后续使用中观察。
  - 新旧版本配对消融（50 次真实 `agy 1.6.5` + 6 项离线护栏，见[消融归档](docs/archive/ablation-old-vs-new.md)）：移除旧版 5 项全局 HKCU 环境变量对准确率/耗时零退化（10/10，`160.87s` vs `172.00s`）；新版实测首轮常驻增量仅 `+300`（纯规则）/ `+412`（含技能）tokens/轮（较旧版 `+1,165` 降 64%–74%），且彻底根治裸基线 `Control` 2/2 的 `rg` 挂起，并在 `>16 MiB` 日志、双流隔离与 Job 孙进程超时护栏上全面胜出；唯一暴露的短板是阶段 4.5 规则下 `agy-windows` 自然读取仍 `0/8`、`agywin.py` 自然调用 `0/10`（旧版凭 1 跳直调在 `BigLog` 达 4/4），故当前维持生产态不回退，后续可按需立项评估无全局污染的 1 跳入口或进一步精简规则。

## 架构红线与运行边界

- **零全局污染**：不改系统 ACP=936、全局 PATH/环境变量、PowerShell 7 `$PROFILE`、用户 `.gitconfig` 或注册表；人类交互 UTF-8 仅使用独立 [HumanUtf8.ps1](management/HumanUtf8.ps1)。不立项 Go 编译版（B6）、不启用默认 Hook（B7）、不建常驻服务或新 MCP。
- **双根隔离**：`-HostTarget` 经 Win32 Known Folder 定位 `%LOCALAPPDATA%\AgyWin` 与 `~\.gemini\config`，仅操作受管规则与专属 Skill 子树，不枚举同级配置，不触碰其他插件、Hook 或 MCP。`-Sandbox <name>` 与 `-HostTarget` 互斥。
- **跨项目约束**：源码默认 `.work\runs`，安装版默认 `%LOCALAPPDATA%\AgyWin\runs`。子命令前传 `--workspace` 隔离项目输入与补读归属，同一项目升级后可读旧日志。原始日志可能含明文，有凭据时使用 `--redact-strict`；子进程按自身权限运行。

## 离线验收与宿主日常运维

```powershell
Set-Location -LiteralPath 'D:\Agent\agy-win-opt'
$py = 'E:\c6_python\python.exe'
# 离线门禁
& $py -I -B -S -X utf8 tests/static.py
& 'E:\ANACONDA\Scripts\ruff.exe' check --isolated --no-cache --no-respect-gitignore --target-version py314 --output-format concise agywin.py src management benchmarks tests
& 'E:\ANACONDA\python.exe' -B -I -S -X utf8 -c "import sys,runpy;sys.path.append(r'E:\ANACONDA\Lib\site-packages');runpy.run_module('mypy',run_name='__main__')" --no-incremental --cache-dir=nul --config-file= --python-version 3.14 --no-site-packages --check-untyped-defs --show-error-codes src/agywin
& $py -I -B -S -X utf8 tests/suite.py --report
& $py -I -B -S -X utf8 benchmarks/stage4_verify.py
# 宿主状态巡检
.\management\Verify.ps1 -HostTarget -PythonExe $py
.\management\Doctor.ps1 -HostTarget -PythonExe $py
```

日常升级、回滚、恢复与卸载按[完整 SOP](docs/transactions.md)执行（每次写操作前先停用相关任务并现场生成新鲜 `planId`，不复用历史计划）：

```powershell
# 源码改动后升级（与首次安装同流程；无改动则 Apply 返回 NoChange）
$p = .\management\Plan.ps1 -HostTarget -PythonExe $py | ConvertFrom-Json
if ($LASTEXITCODE -or !$p.planId) { throw 'Plan failed' }
$p | Select-Object state,roots,release,planId; $p.changes
$tx = .\management\Apply.ps1 -HostTarget -PythonExe $py -PlanId $p.planId | ConvertFrom-Json
.\management\Verify.ps1 -HostTarget -PythonExe $py
.\management\Doctor.ps1 -HostTarget -PythonExe $py

# 回滚当前活动事务（当前生产事务 c48cbee59d8643c5a27b95d231d4d090；省略 -TransactionId 则回滚最新一笔）
.\management\Rollback.ps1 -HostTarget -TransactionId c48cbee59d8643c5a27b95d231d4d090 -PythonExe $py
# 中断态（APPLYING/ROLLING_BACK/UNINSTALLING/CLEANUP_PENDING）使用恢复，不手工删标记
.\management\Rollback.ps1 -HostTarget -Recover -PythonExe $py

# 完整卸载（归档与 AgyWin\runs 保留）
$u = .\management\Plan.ps1 -HostTarget -Uninstall -PythonExe $py | ConvertFrom-Json
.\management\Uninstall.ps1 -HostTarget -PlanId $u.planId -PythonExe $py
.\management\Verify.ps1 -HostTarget -PythonExe $py
```

跨项目调用示例见 [README](README.md)。历史归档见[变更归档](docs/archive/CHANGELOG.md)与[阶段 5 接力归档](docs/archive/relays/20261229-stage5-verify-deploy.md)。接力模板见 [TEMPLATE](docs/relay/TEMPLATE.md)。
