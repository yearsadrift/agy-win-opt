# agywin 交接基线

2026-12-31 · `D:\Agent\agy-win-opt` · **v0.3.1 已从 v0.3.0 原子升级并在真机激活。** 本轮归档（`a4dd618`）、修复（`c7fdcc7`）与交接已合入并推送至[远端仓库](https://github.com/yearsadrift/agy-win-opt) `main`。保留 v0.1.0、v0.1.1、v0.2.0、v0.2.1、v0.3.0 五个历史发行。

## 生产状态与发行证据

- 发行根为 `C:\Users\Administrator\AppData\Local\AgyWin`。短入口为根下的 `d.ps1`，完整入口为 `releases\<sourceSha256>\agywin.py`。集成根为 `C:\Users\Administrator\.gemini\config`。渲染后的 `SKILL.md` 为 2,701 B，指向 `E:\c6_python\python.exe` 和当前发行入口。
- `Verify` 和完整 `Doctor` 均为 `PASS / ACTIVE`。`installedSha256 == sourceSha256 == release`，工具校验 18/18，`missingOptional=[]`。

| 项目 | 实测值 |
|---|---|
| `sourceSha256` | `082f670b26a4860e51a92f0b68298f45d586ab8b5734ed2d9bd80d1bc47b669f` |
| 沿用的 `bindingId` | `4796bebc2d4252c5fddfdb60bc262d3c20db45004390e4f9667ecc8d26db8b98` |
| 升级 `planId`（仅供追溯） | `c12378a61badc714484f4b64a197c727a7809da462e0ccd0c067d7e15364e933` |
| 当前活动事务（v0.3.1） | `6eb6ceb1de254a7bac13f742a8b3dce5` |
| 前驱事务（v0.3.0） | `33f4b6d33b084829a53dc4dc2d905080` |

- [W2-C / W2-H 在线消融](docs/archive/ablation-w2c-w2h.md)基于 v0.2.1。R0 得分 12/12，保留常驻规则和发现元数据。敏感任务先选 `--mode diagnostic --sensitive` 或 `--redact-strict`。普通任务先看首次 JSON，信息不足且有存证时再补读。
- v0.3.1 修复环境变量凭据漏遮、HEAD 错写大小写跳过基线、首次分行契约及本项目 GC 清单异常漏报。双根事务与 schema 3 存证格式不变，兼读 schema 2。
- 5 项[离线门禁](docs/acceptance.md)退出码均为 0。静态矩阵 191 项，Ruff 和 mypy（27 个源码文件）通过。全量 [318/318](benchmarks/reports/acceptance.json) 通过，保留 312 项、新增 6 项，0 失败、0 错误、0 跳过，含发现 689.821 s。阶段 4 离线回放 8/8。规则 410 B、159/160 tok，常驻 239/300 tok，Skill 模板 2,577 B、961/1200 tok，参考 6 份。
- 升级沿用绑定，未传 `-PythonExe` 或 `-Tool`。共 49 项变更，新增 42 个发行文件，替换集成 Skill、5 份参考和 `active.json`。逐项比对内容、文件身份和修改时间，五个历史发行、绑定、短入口、集成规则及 `wsl.md` 未重写。
- 外部中文方括号临时项目中，安装版 `--sensitive` 遮盖 `DB_PASSWORD` 和 `API_TOKEN`，`capture=disabled`，未写运行记录。独立仓库显式指定 `Config/Exit-Codes.json` 命中 `config/exit-codes.json`，干净时摘要一致，改动后识别 BOM、换行风格与末尾换行漂移。
- `d.ps1` 单次执行返回预设退出码 1，schema 3 完整捕获。`show --diagnostics` 与 `--around-error 1 --context 6 --safe` 定位到脚本第 3 行。`RunsPlan` / `RunsPrune` 按项目和 ID 清除 1 条冒烟记录，释放 211 B，原有 1 条记录保留。临时目录已删除。清理后 `Verify` 为 `PASS / ACTIVE`，`Plan` 为 `0 changes`。

## 架构红线与运行边界

- 保持 ACP=936、全局 PATH、环境变量、PowerShell 7 `$PROFILE`、用户 `.gitconfig` 和注册表不变。交互 UTF-8 使用独立 [HumanUtf8.ps1](management/HumanUtf8.ps1)。不立项 Go 编译版（B6），不启用默认 Hook（B7），不建常驻服务、Junction `current` 或新 MCP。
- `-HostTarget` 经 Win32 Known Folder 定位双根，集成范围限于 `rules\agy-windows.md` 与 `skills\agy-windows\**`，不枚举同级配置。`-Sandbox <name>` 与 `-HostTarget` 互斥。
- 源码存证默认写入 `.work\runs`，安装版写入 `%LOCALAPPDATA%\AgyWin\runs`。短入口仅用于普通诊断。敏感任务经完整入口使用 `--sensitive` 或 `--redact-strict`，文本补读可加 `show --safe`。项目 GC 仅回收本项目过期记录，跨项目治理使用 `management/admin.py RunsPlan` 和 `RunsPrune`。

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

升级、重绑定、回滚、恢复与卸载遵循[事务 SOP](docs/transactions.md)。操作前停止相关任务，按需现场生成计划，核对目标和变更后再执行。以下操作独立，按需选用。

```powershell
# 源码改动后升级（沿用已有绑定，无改动则 Apply 返回 NoChange）
$p = .\management\Plan.ps1 -HostTarget | ConvertFrom-Json
if ($LASTEXITCODE -or !$p.planId) { throw 'Plan failed' }
$p | Select-Object state,roots,release,bindingId,launcher,planId
$p.changes
$tx = .\management\Apply.ps1 -HostTarget -PlanId $p.planId | ConvertFrom-Json
if ($LASTEXITCODE) { throw 'Apply failed' }
.\management\Verify.ps1 -HostTarget
if ($LASTEXITCODE) { throw 'Verify failed' }
.\management\Doctor.ps1 -HostTarget
```

```powershell
# 本机工具升级导致 TOOL_DRIFT 时重绑定（不改变 sourceSha256）
$rp = .\management\Plan.ps1 -HostTarget -Rebind | ConvertFrom-Json
.\management\Apply.ps1 -HostTarget -Rebind -PlanId $rp.planId
```

```powershell
# 撤销本次 v0.3.1 升级，恢复 v0.3.0 事务 33f4b6d33b084829a53dc4dc2d905080
.\management\Rollback.ps1 -HostTarget -TransactionId 6eb6ceb1de254a7bac13f742a8b3dce5
if ($LASTEXITCODE) { throw 'Rollback failed' }
.\management\Verify.ps1 -HostTarget
```

```powershell
# 中断态（APPLYING/ROLLING_BACK/UNINSTALLING/CLEANUP_PENDING）使用恢复，不手工删标记
.\management\Rollback.ps1 -HostTarget -Recover
```

```powershell
# 完整卸载（归档与 AgyWin\runs 保留）
$u = .\management\Plan.ps1 -HostTarget -Uninstall | ConvertFrom-Json
.\management\Uninstall.ps1 -HostTarget -PlanId $u.planId
.\management\Verify.ps1 -HostTarget
```

跨项目示例见 [README](README.md)，版本记录见[变更归档](docs/archive/CHANGELOG.md)。
