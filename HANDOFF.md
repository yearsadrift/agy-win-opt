# agywin 交接基线

2026-12-30 · `D:\Agent\agy-win-opt` · **v0.1.1（Wave 1 生产安全、事务恢复与证据加固）**已合入 `main` 并完成真机原子升级（宿主 `ACTIVE`，完整保留 v0.1.0 发行供回滚）。仓库地址 `https://github.com/yearsadrift/agy-win-opt`（`main`），无活动接力单。

## 生产状态与发行证据

- **宿主实装态**：`ACTIVE`（`Verify` `PASS / ACTIVE`、`Doctor` `PASS`、`installedSha256 == sourceSha256`）。发行根 `C:\Users\Administrator\AppData\Local\AgyWin`，集成根 `C:\Users\Administrator\.gemini\config`（受管范围仅 `rules\agy-windows.md` 与 `skills\agy-windows\**`，渲染后 `SKILL.md` 为 `2,171 B`，绑定 `E:\c6_python\python.exe` 与当前发行入口）。
- **发行指纹与活动事务**：`sourceSha256` 为 `2b4a607fb264b72687a0063b6f55c8911241ba27e03fa67bf8b2fed7b03a8c51`（按 `config/managed-files.json` 计算，包内版本字段 `0.1.1`）。当前生产活动事务 ID：`18fd76b4d9174f5d9a3f844247ced1e3`（升级自 v0.1.0 事务 `c48cbee59d8643c5a27b95d231d4d090`，旧发行 `041b758f55f57aa4dd78ef86df076edd3d12d18763ef1f1f467e65c1a5a1aadb` 保留在 `releases\` 供原子回滚）。
- **独立离线门禁**：`tests/static.py`、隔离 `ruff`、隔离 `mypy`（13 模块）均 exit `0`。`tests/suite.py` 独立复跑 **191/191** 通过（`347.95 s`，0 fail / 0 error / 0 skip，原 156 项全保留 + 新增 35 项，见[验收记录](benchmarks/reports/acceptance.json)与[矩阵](docs/acceptance.md)）。`benchmarks/stage4_verify.py` **8/8** 通过。历史[阶段 4](docs/stage4-eval.md) 50 次基线（48/50）与[新旧消融归档](docs/archive/ablation-old-vs-new.md)保持未变。静态估算规则 159/160、Skill 模板 765/1,200、常驻 239/300、参考 6 份。
- **Wave 1（v0.1.1）交付与真机升级证据**：
  - 核心加固（提交 `2bc984e`）：修复 `Host.pending_id()` 暂存恢复、`preflight()`/`check_cleanup()` 全前驱链目录校验与孤立归档恢复；解决跨项目过期日志配额饥饿并以 Win32 `FileDispositionInfo` 绑定已验句柄防 TOCTOU 回收，新增 `admin.py RunsPlan/RunsPrune`；统一 `KeyboardInterrupt` 取消收尾（退出码 `130`）与 Job `ActiveProcesses` 交叉核验，区分背压与 `--idle`；修复跨 4096 窗与裸 `\r` 脱敏缺口并新增 `show --safe`；收敛 `-Sandbox`/无目标 `Doctor` 与评测脚本的非受管访问；修补评测判分器漏洞并补充 `diagnostic`/慢路径微基准（同机配对 32 MiB 变化日志耗时降 34%–37%）。
  - 真机原子升级：预检 `Doctor -HostTarget -Quick` 与 `Verify -HostTarget` 均为 `PASS / ACTIVE`；`Plan -HostTarget`（`planId=58a126928f4986d0d97af7e1ce57a0d9ceff2d1ee6c847d8cc2eb8ec76c77abb`）生成 29 项增量变更（创建 27 个新发行文件 + 替换 `SKILL.md` 与 `active.json`，规则与 6 份参考零重写）；`Apply` 事务 `18fd76b4d9174f5d9a3f844247ced1e3` 成功落地，完整 `Doctor` 与 `Verify` 均为 `PASS / ACTIVE`。
  - 跨项目端到端冒烟：在独立外部中文方括号目录调用安装版 `releases\2b4a607f...\agywin.py` 验证 `doctor`、`run --mode diagnostic`（`jobActiveProcesses=0, terminationConfirmed=true`）、`show --lines 1:5 --safe`（合成凭据脱敏为 `[REDACTED]`）、`show --safe --raw` 互斥拒绝（rc `125`）及 `admin.py RunsPlan/RunsPrune` 定向清理冒烟记录；复验 `Verify` 为 `PASS / ACTIVE` 且再次 `Plan` 无变更。
  - 待后续演进观察项：App GUI 多根与热重载仍待日常使用观察；Wave 2（v0.2.0：`d.ps1` 受管短入口、跨机工具锁解耦、多生态结构化诊断与 1-hop 配对消融）与 Wave 3（只读变更验证、Git porcelain `-z`、归档 schema 3 GC）待按需立项启动。

## 架构红线与运行边界

- **零全局污染**：不改系统 ACP=936、全局 PATH/环境变量、PowerShell 7 `$PROFILE`、用户 `.gitconfig` 或注册表；人类交互 UTF-8 仅使用独立 [HumanUtf8.ps1](management/HumanUtf8.ps1)。不立项 Go 编译版（B6）、不启用默认 Hook（B7）、不建常驻服务或新 MCP。
- **双根隔离**：`-HostTarget` 经 Win32 Known Folder 定位 `%LOCALAPPDATA%\AgyWin` 与 `~\.gemini\config`，仅操作受管规则与专属 Skill 子树，不枚举同级配置，不触碰其他插件、Hook 或 MCP。`-Sandbox <name>` 与 `-HostTarget` 互斥。
- **跨项目与日志边界**：源码默认 `.work\runs`，安装版默认 `%LOCALAPPDATA%\AgyWin\runs`。子命令前传 `--workspace` 隔离项目输入与补读归属，同一项目升级后可读旧日志。原始日志可能含明文，敏感任务使用 `--sensitive` 或 `--redact-strict`，文本补读可加 `show --safe`；区域存证治理使用 `admin.py RunsPlan/RunsPrune`；子进程按自身权限运行。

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
# 宿主状态与存证巡检
.\management\Verify.ps1 -HostTarget -PythonExe $py
.\management\Doctor.ps1 -HostTarget -PythonExe $py
& $py -I -B -S -X utf8 management/admin.py RunsPlan --host --expired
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

# 回滚当前活动事务（当前生产事务 18fd76b4d9174f5d9a3f844247ced1e3，回滚将退回 v0.1.0；省略 -TransactionId 则回滚最新一笔）
.\management\Rollback.ps1 -HostTarget -TransactionId 18fd76b4d9174f5d9a3f844247ced1e3 -PythonExe $py
# 中断态（APPLYING/ROLLING_BACK/UNINSTALLING/CLEANUP_PENDING）使用恢复，不手工删标记
.\management\Rollback.ps1 -HostTarget -Recover -PythonExe $py

# 完整卸载（归档与 AgyWin\runs 保留）
$u = .\management\Plan.ps1 -HostTarget -Uninstall -PythonExe $py | ConvertFrom-Json
.\management\Uninstall.ps1 -HostTarget -PlanId $u.planId -PythonExe $py
.\management\Verify.ps1 -HostTarget -PythonExe $py
```

跨项目调用示例见 [README](README.md)。历史归档见[变更归档](docs/archive/CHANGELOG.md)与[阶段 5 接力归档](docs/archive/relays/20261229-stage5-verify-deploy.md)。接力模板见 [TEMPLATE](docs/relay/TEMPLATE.md)。
