# agywin 交接基线

2026-12-30 · `D:\Agent\agy-win-opt` · **v0.3.0（Wave 3）** 已合入本地 `main`（`1853685`），真机从 v0.2.1 原子升级完成。宿主为 `ACTIVE`，保留 v0.1.0、v0.1.1、v0.2.0 和 v0.2.1 四个历史发行供回滚。本次变更未推送至[远端仓库](https://github.com/yearsadrift/agy-win-opt)。

## 生产状态与发行证据

- **发行根**为 `C:\Users\Administrator\AppData\Local\AgyWin`。短入口为根下的 `d.ps1`，完整入口为 `releases\<sourceSha256>\agywin.py`。集成根为 `C:\Users\Administrator\.gemini\config`。渲染后的 `SKILL.md` 为 2,171 B，指向 `E:\c6_python\python.exe` 和当前发行入口。
- **宿主校验**中，`Verify` 和完整 `Doctor` 均为 `PASS / ACTIVE`，`installedSha256 == sourceSha256 == release`，工具校验 18/18，`missingOptional=[]`。

| 项目 | 实测值 |
|---|---|
| `sourceSha256` | `668a345fc59dac1e9cef6517d963720b5e111b62e8143582d4e66bf17a5dfbc3` |
| 沿用的 `bindingId` | `4796bebc2d4252c5fddfdb60bc262d3c20db45004390e4f9667ecc8d26db8b98` |
| 升级 `planId`（仅供追溯） | `b8ededef6255462c13c00bd9cf9461f135b07352e39dec2ccb03f9256fc2269c` |
| 当前活动事务（v0.3.0） | `33f4b6d33b084829a53dc4dc2d905080` |
| 前驱事务（v0.2.1） | `6c9ad4dd0ecb482abb545cb6caf4c75a` |

- **交付内容**包括 `inspect --path-info`、`git-status`、`patch --check`、`verify-change --head` 和 schema 3 压缩存证、补读及项目级 `runs gc`。兼读 schema 2，部署事务格式不变。
- **离线验收**共 5 项，退出码均为 0。静态矩阵 187 项，隔离 Ruff 和 mypy（27 个源码文件）通过。全量 [312/312](benchmarks/reports/acceptance.json) 通过，保留 261 项、新增 51 项，0 失败、0 错误、0 跳过，含发现耗时 618.930 s。5 处真实 `mklink /J` 沙箱回归通过。阶段 4 回放 8/8。规则 159/160、Skill 模板 765/1200、常驻 239/300、参考 6 份，详见[验收矩阵](docs/acceptance.md)。
- **升级范围**经 `Plan -HostTarget` 核对，未传 `-PythonExe` 或 `-Tool`，沿用原锁。共 44 项变更，新增 42 个发行文件，替换集成 `SKILL.md` 的入口路径及 `active.json`。四个旧发行、工具锁、短入口、集成规则和 6 份参考的内容及文件身份均未改变。`Discover` 单独运行时提示未自动选中可选 Node，原锁显式绑定的 `D:\node.js\node.exe` 已由 `Doctor` 核验。
- **外部中文方括号项目**通过 `d.ps1 python -X utf8` 捕获预设异常，定位到脚本第 3 行。stdout 原文 1,200,023 B，gzip 12,280 B，索引 16 B。哈希入口前置 `--workspace` 验证 `show --meta`、`--diagnostics`、`--around-error`、`--raw` 和 `runs list`，原文逐字节一致。子进程按 ACP 936 输出中文回溯时，用 `show <id> --stderr --diagnostics --encoding gbk` 补读。
- **变更检查与清理**覆盖普通文件、保留名、越界和 259/260/261 个 UTF-16 代码单元的路径。独立 Git 仓库的状态、补丁只读预检和 HEAD 前后摘要均符合预期。`runs gc` 计划和执行仅回收 1 条模拟过期记录，`RunsPlan` / `RunsPrune` 按项目清除另 2 条。原有宿主记录保留，临时目录已删除。清理后 `Verify` 为 `PASS / ACTIVE`，`Plan` 返回 `0 changes`。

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
# 撤销本次 v0.3.0 升级，恢复 v0.2.1 事务 6c9ad4dd0ecb482abb545cb6caf4c75a
.\management\Rollback.ps1 -HostTarget -TransactionId 33f4b6d33b084829a53dc4dc2d905080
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
