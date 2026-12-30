# agywin 交接基线

2026-12-30 · `D:\Agent\agy-win-opt` · **v0.2.1（Wave 2B 多生态结构化诊断、索引补读、管道/脚本强化与冷启动优化）**已合入 `main` 并完成真机原子升级（宿主 `ACTIVE`，完整保留 v0.1.0 / v0.1.1 / v0.2.0 历史发行供原子回滚）。仓库地址 `https://github.com/yearsadrift/agy-win-opt`（`main`），无活动接力单。

## 生产状态与发行证据

- **宿主实装态**：`ACTIVE`（不传 `-PythonExe` 的 `Verify` `PASS / ACTIVE`、`Doctor` `PASS`、`installedSha256 == sourceSha256`）。发行根 `C:\Users\Administrator\AppData\Local\AgyWin`，受管短入口 `C:\Users\Administrator\AppData\Local\AgyWin\d.ps1`，集成根 `C:\Users\Administrator\.gemini\config`（受管范围仅 `rules\agy-windows.md` 与 `skills\agy-windows\**`，渲染后 `SKILL.md` 为 `2,171 B`，绑定 `E:\c6_python\python.exe` 与当前发行入口）。
- **发行指纹、工具锁与活动事务**：
  - `sourceSha256`：`cdce44ec8acad4468f6f93ad50c42f43d456fd347bdfebaf8f6a56f8117724b9`（按 `config/managed-files.json` 计算，包内版本字段 `0.2.1`，任意 Windows 机器一致）。
  - `bindingId`：`4796bebc2d4252c5fddfdb60bc262d3c20db45004390e4f9667ecc8d26db8b98`（落盘于 `AgyWin\bindings\<bindingId>.json`，升级自动沿用 18/18 全部工具，`missingOptional: []`）。
  - 当前生产活动事务 ID：`6c9ad4dd0ecb482abb545cb6caf4c75a`（存于 `AgyWin\binding-transactions\`，升级自 v0.2.0 事务 `108db07c1a6748c8a77cdaf829054c00`；历史发行与旧 `control\transactions\` 完整保留）。
- **独立离线门禁**：`tests/static.py`、隔离 `ruff`、隔离 `mypy`（**22 个源码文件**）均 exit `0`。`tests/suite.py` 独立复跑 **261/261** 通过（`572.27 s`，0 fail / 0 error / 0 skip，原 218 项全保留 + 新增 43 项，见[验收记录](benchmarks/reports/acceptance.json)与[矩阵](docs/acceptance.md)）。`benchmarks/stage4_verify.py` **8/8** 通过。静态预算保持规则 159/160、Skill 模板 765/1,200、常驻 239/300、参考 6 份。
- **Wave 2B（v0.2.1）交付与真机升级证据**：
  - 核心落地（提交 `648c611`）：新增 `src/agywin/parsers/*`（7 模块惰性解析 Python/pytest/mypy/ruff、TS/Node/Vite/Webpack/ESLint、Rust、Go、.NET/MSBuild、MSVC/CMake/Ninja、JVM、PowerShell、Git/Docker；离线正例 32/32、负例 0/32 误报、原有合成根因 6/6，16 段管道 JSON `16,133 B < 16 KiB`）；新增 `src/agywin/replay.py`、多流 `--stream-encoding`、`show --around-error`/`--bytes`/`--diagnostics`、`runs list --limit` 与二进制稀疏索引（`496–512 B / 32 MiB`，`0.0015%`，不绕过整流 SHA-256 核验）；新增受控 Node CLI 适配器、`--pipeline-json` 与结构化 `config/exit-codes.json`；惰性加载使 `--help` 降 27.2%、`raw --no-store` 降 11.4%、`diagnostic` 默认降 10.6%、512 条历史初始化降 60.9%。
  - 真机原子升级：不传 `-PythonExe`/`-Tool` 直接执行 `Plan -HostTarget`（`planId=7802e097b04366d621744b364a21c3af6095d2630390fa20b217a873f2db0b21`），自动沿用 18 项工具绑定并生成 39 项增量变更（新建 37 个发行文件 + 替换 `SKILL.md` 与 `active.json`，`d.ps1`、规则与 6 份参考零重写）；`Apply` 事务 `6c9ad4dd0ecb482abb545cb6caf4c75a` 一次成功，`Verify` 与完整 `Doctor` 均为 `PASS / ACTIVE`。
  - 跨项目端到端冒烟：在外部中文方括号目录实测 `d.ps1 python .\boom.py` 精准提取 Python Traceback 根因（`boom.py:2`）、`show --diagnostics`/`--around-error 1 --context 2`/`--bytes 0:32 --raw`、`--pipeline-json` 两段管道与 `runs list --limit 5` 全过；冒烟记录经 `RunsPrune` 清理，复验宿主 `Verify` 为 `PASS / ACTIVE` 且 `Plan` 返回 `0 changes`。
  - 后续演进：App GUI 多根与热重载仍待使用观察；Wave 2 剩余在线 1-hop 规则与 `d.ps1` 配对消融实验（W2-C/W2-H，需授权模型额度）以及 Wave 3（`patch --check`/`verify-change`、`git-status`、`inspect --path-info`、归档 schema 3 压缩/GC）待按需立项。

## 架构红线与运行边界

- **零全局污染**：不改系统 ACP=936、全局 PATH/环境变量、PowerShell 7 `$PROFILE`、用户 `.gitconfig` 或注册表；人类交互 UTF-8 仅使用独立 [HumanUtf8.ps1](management/HumanUtf8.ps1)。不立项 Go 编译版（B6）、不启用默认 Hook（B7）、不建常驻服务、Junction `current` 或新 MCP。
- **双根隔离**：`-HostTarget` 经 Win32 Known Folder 定位 `%LOCALAPPDATA%\AgyWin` 与 `~\.gemini\config`，仅操作受管规则与专属 Skill 子树，不枚举同级配置，不触碰其他插件、Hook 或 MCP。`-Sandbox <name>` 与 `-HostTarget` 互斥。
- **跨项目与日志边界**：源码默认 `.work\runs`，安装版默认 `%LOCALAPPDATA%\AgyWin\runs`。普通短入口 `& 'C:\Users\Administrator\AppData\Local\AgyWin\d.ps1' <程序> <参数>` 仅限非敏感诊断任务；完整能力经哈希入口前置 `--workspace`。敏感任务使用 `--sensitive` 或 `--redact-strict`，文本补读可加 `show --safe`；区域存证治理使用 `admin.py RunsPlan/RunsPrune`；工具漂移报 `TOOL_DRIFT` 后经 `Plan/Apply -Rebind` 更新绑定。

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
# 宿主状态、工具发现与存证巡检（已激活后 Verify/Doctor/Plan 自动使用已绑定 Python）
.\management\Verify.ps1 -HostTarget
.\management\Doctor.ps1 -HostTarget
.\management\Discover.ps1 -HostTarget
& $py -I -B -S -X utf8 management/admin.py RunsPlan --host --expired
```

日常升级、重绑定、回滚、恢复与卸载按[完整 SOP](docs/transactions.md)执行（每次写操作前先停用相关任务并现场生成新鲜 `planId`，不复用历史计划）：

```powershell
# 源码改动后升级（沿用已有绑定；无改动则 Apply 返回 NoChange）
$p = .\management\Plan.ps1 -HostTarget | ConvertFrom-Json
if ($LASTEXITCODE -or !$p.planId) { throw 'Plan failed' }
$p | Select-Object state,roots,release,bindingId,launcher,planId; $p.changes
$tx = .\management\Apply.ps1 -HostTarget -PlanId $p.planId | ConvertFrom-Json
.\management\Verify.ps1 -HostTarget; .\management\Doctor.ps1 -HostTarget

# 本机工具升级导致 TOOL_DRIFT 时重绑定（不改变 sourceSha256）
$rp = .\management\Plan.ps1 -HostTarget -Rebind | ConvertFrom-Json
.\management\Apply.ps1 -HostTarget -Rebind -PlanId $rp.planId

# 回滚当前活动事务（当前生产事务 6c9ad4dd0ecb482abb545cb6caf4c75a，回滚将退回 v0.2.0；省略 -TransactionId 则回滚最新一笔）
.\management\Rollback.ps1 -HostTarget -TransactionId 6c9ad4dd0ecb482abb545cb6caf4c75a
# 中断态（APPLYING/ROLLING_BACK/UNINSTALLING/CLEANUP_PENDING）使用恢复，不手工删标记
.\management\Rollback.ps1 -HostTarget -Recover

# 完整卸载（归档与 AgyWin\runs 保留）
$u = .\management\Plan.ps1 -HostTarget -Uninstall | ConvertFrom-Json
.\management\Uninstall.ps1 -HostTarget -PlanId $u.planId
.\management\Verify.ps1 -HostTarget
```

跨项目调用示例见 [README](README.md)。历史归档见[变更归档](docs/archive/CHANGELOG.md)与[阶段 5 接力归档](docs/archive/relays/20261229-stage5-verify-deploy.md)。接力模板见 [TEMPLATE](docs/relay/TEMPLATE.md)。
