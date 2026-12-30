# agywin 交接基线

2026-12-30 · `D:\Agent\agy-win-opt` · **v0.2.0（Wave 2A 跨机工具锁解耦 + 受管短入口 `d.ps1`）**已合入 `main` 并完成真机原子升级（宿主 `ACTIVE`，保留 v0.1.0 / v0.1.1 历史发行供原子回滚）。仓库地址 `https://github.com/yearsadrift/agy-win-opt`（`main`），无活动接力单。

## 生产状态与发行证据

- **宿主实装态**：`ACTIVE`（不传 `-PythonExe` 的 `Verify` `PASS / ACTIVE`、`Doctor` `PASS`、`installedSha256 == sourceSha256`）。发行根 `C:\Users\Administrator\AppData\Local\AgyWin`，受管短入口 `C:\Users\Administrator\AppData\Local\AgyWin\d.ps1`，集成根 `C:\Users\Administrator\.gemini\config`（受管范围仅 `rules\agy-windows.md` 与 `skills\agy-windows\**`，渲染后 `SKILL.md` 为 `2,171 B`，绑定 `E:\c6_python\python.exe` 与当前发行入口）。
- **发行指纹、工具锁与活动事务**：
  - `sourceSha256`：`dad90e314f987f0c432ebf727c62854328c855f89f185262d3862c33de5342c9`（按 `config/managed-files.json` 计算，包内版本字段 `0.2.0`，任意 Windows 机器保持一致）。
  - `bindingId`：`4796bebc2d4252c5fddfdb60bc262d3c20db45004390e4f9667ecc8d26db8b98`（落盘于 `AgyWin\bindings\<bindingId>.json`，18/18 工具全部通过核验、`missingOptional: []`，含显式绑定 `node=D:\node.js\node.exe`）。
  - 当前生产活动事务 ID：`108db07c1a6748c8a77cdaf829054c00`（存于 `AgyWin\binding-transactions\`，升级自 v0.1.1 事务 `18fd76b4d9174f5d9a3f844247ced1e3`；旧版 `control\transactions\` 及 v0.1.1/v0.1.0 发行完整保留，支持原子回滚回旧版 schema 2 结构）。
- **独立离线门禁**：`tests/static.py`、隔离 `ruff`、隔离 `mypy`（**14 个模块**）均 exit `0`。`tests/suite.py` 独立复跑 **218/218** 通过（`544.78 s`，0 fail / 0 error / 0 skip，原 191 项全保留 + 新增 27 项，见[验收记录](benchmarks/reports/acceptance.json)与[矩阵](docs/acceptance.md)）。`benchmarks/stage4_verify.py` **8/8** 通过。静态预算保持规则 159/160、Skill 模板 765/1,200、常驻 239/300、参考 6 份。`d.ps1` 暖样本额外启动耗时中位数 `+17.30 ms`（逐轮配对 `+24.20 ms`），达标 `≤25 ms`。
- **Wave 2A（v0.2.0）交付与真机升级证据**：
  - 核心落地（提交 `3670c3f`）：`config/tool-policy.json` 升为 schema 3 逻辑能力声明（核心 4 项 `python/pwsh/cmd/git`，可选 14 项）；新增 `src/agywin/bindings.py`、`src/agywin/d.ps1`、`management/Discover.ps1` 及 `Plan/Apply -Rebind`；运行期由命名 `EventWaitHandle` 读租约与文件句柄 pin 防 TOCTOU，漂移立报 `TOOL_DRIFT`；`d.ps1` 支持当前 pwsh 直调、AST 还原裸 `--` 与维护态 `TRANSACTION_PENDING` 拦截；已通过真实 Git 中 v0.1.1 管理器双向迁移往返测试。
  - 真机原子升级：`Discover -HostTarget` 自动选中 17/18 工具并将 `D:\node.js\node.exe` 列为 `path_candidate`；`Plan -HostTarget -Tool 'node=D:\node.js\node.exe'`（`planId=86d030a52f1d5676c3e9e74122883bc88e14e0971a18b7850ac50310998405c6`）生成 33 项增量变更（新建 29 个新发行文件 + 绑定快照 + `d.ps1` + 替换 `SKILL.md` 与 `active.json`，规则与 6 份参考零重写）；`Apply` 事务 `108db07c1a6748c8a77cdaf829054c00` 一次成功，不传 `-PythonExe` 的 `Verify` 与完整 `Doctor` 均为 `PASS / ACTIVE`。
  - 跨项目端到端冒烟：在独立外部中文方括号目录实测 `& 'C:\Users\Administrator\AppData\Local\AgyWin\d.ps1' python -c ... -- -Verbose '中文[1]'`（`rc=1`，裸 `--`/`-Verbose`/中文原样透传、合成凭据脱敏、`TS2304` 命中首错）、`& ...\d.ps1 node -e ...`（命中绑定 `node v24.22.3`）、旧哈希入口 `doctor` 与 `show --encoding utf-8 --lines 1:5 --safe` 均通过；冒烟记录经 `RunsPrune` 清理，复验 `Verify` 为 `PASS / ACTIVE` 且不带 `-Tool` 的 `Plan` 返回 `0 changes`。
  - 后续演进：App GUI 多根与热重载仍待使用观察；Wave 2B（多生态结构化诊断、多流编码与稀疏补读索引、`.cmd`/`.ps1` 适配、内联管道、冷启动优化与规则 1-hop 配对消融）及 Wave 3 待按需启动。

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

# 回滚当前活动事务（当前生产事务 108db07c1a6748c8a77cdaf829054c00，回滚将退回 v0.1.1；省略 -TransactionId 则回滚最新一笔）
.\management\Rollback.ps1 -HostTarget -TransactionId 108db07c1a6748c8a77cdaf829054c00
# 中断态（APPLYING/ROLLING_BACK/UNINSTALLING/CLEANUP_PENDING）使用恢复，不手工删标记
.\management\Rollback.ps1 -HostTarget -Recover

# 完整卸载（归档与 AgyWin\runs 保留）
$u = .\management\Plan.ps1 -HostTarget -Uninstall | ConvertFrom-Json
.\management\Uninstall.ps1 -HostTarget -PlanId $u.planId
.\management\Verify.ps1 -HostTarget
```

跨项目调用示例见 [README](README.md)。历史归档见[变更归档](docs/archive/CHANGELOG.md)与[阶段 5 接力归档](docs/archive/relays/20261229-stage5-verify-deploy.md)。接力模板见 [TEMPLATE](docs/relay/TEMPLATE.md)。
