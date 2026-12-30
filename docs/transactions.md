# 受管事务与恢复

## 目标与权限

宿主和沙箱共用一套八态事务引擎。命令行只接受目标开关或单个沙箱名，不能传入任意发行、配置或控制目录。宿主使用 Win32 `SHGetKnownFolderPath` 定位当前用户的 LocalAppData 和 Profile，不从项目或环境变量选根。

| 目标 | 发行与运行区 | 集成与控制区 |
|---|---|---|
| `-HostTarget` | `%LOCALAPPDATA%\AgyWin` 下的 `releases\<sha256>`、`active.json`、`runs` | `~\.gemini\config` 下的 `rules\agy-windows.md` 和 `skills\agy-windows\**`。控制区在 `AgyWin\control`。 |
| `-Sandbox <name>` | 仓库 `.sandbox\<name>\host` 下的发行和指针，运行记录在同级 `runs` | `host\gemini\config` 与 `.sandbox\<name>\control`。测试也支持分离双根。 |

沙箱名仅允许小写字母、数字、短横线和下划线，首位只能是字母或数字，最长 49 位。管理命令从仓库执行。`management/admin.py` 和兼容入口 `management/manage.py` 接受 `Plan|Apply|Verify|Doctor|Rollback|Recover|Uninstall`，目标选 `--host` 或 `--area <name>`。`Plan --host-plan` 兼容旧只读预演，`Plan.ps1 -HostPlan` 是 `-HostTarget` 的别名。

宿主模式及所有 Doctor 默认从仓库 `config/tool-policy.json` 读取固定 Python，其余沙箱命令保留 PythonCore 3.14 注册项与 PATH 发现。可用 `-PythonExe` 指定受信任的本地解释器绝对路径，脚本检查 3.14 和 `-I -B -S -X utf8` 实际标志。管理命令输出单条 JSON，检查 `$LASTEXITCODE` 后再使用字段。PowerShell 参数绑定错误发生在脚本执行前。

## 宿主操作 SOP

以下写命令供独立验收后的宿主侧使用。安装前先结束使用本工具的任务，核对当前账户、计划根、变更列表和发行指纹。升级同样从新源码重新 Plan。若 Verify 显示未完成事务，先按下文处理。

```powershell
Set-Location -LiteralPath 'D:\Agent\agy-win-opt'
$py = 'E:\c6_python\python.exe'
.\management\Doctor.ps1 -HostTarget -Quick -PythonExe $py
if ($LASTEXITCODE) { throw 'Doctor failed' }
.\management\Verify.ps1 -HostTarget -PythonExe $py
if ($LASTEXITCODE) { throw 'Verify failed' }
$p = .\management\Plan.ps1 -HostTarget -PythonExe $py | ConvertFrom-Json
if ($LASTEXITCODE -or !$p.planId) { throw 'Plan failed' }
$p | Select-Object state,roots,release,planId
$p.changes
```

确认上述计划后，在同一窗口执行。`NoChange` 表示没有创建新事务。`Applied` 时保存本次 `transaction`。Verify 应为 `PASS/ACTIVE`，完整 Doctor 的 `installedSha256` 应与计划发行一致。

```powershell
$tx = .\management\Apply.ps1 -HostTarget -PythonExe $py -PlanId $p.planId | ConvertFrom-Json
if ($LASTEXITCODE) { throw 'Apply failed' }
$tx
.\management\Verify.ps1 -HostTarget -PythonExe $py
if ($LASTEXITCODE) { throw 'Verify failed' }
.\management\Doctor.ps1 -HostTarget -PythonExe $py
```

在外部项目按 [README](../README.md) 验证安装入口和日志位置。再回仓库 Verify。新会话加载、App 重载和撤销后可见性需宿主侧补验。`Doctor -HostTarget` 只查受管目标和源码预算。沙箱模式只核验模拟目标与受管源码，Quick 省略活动发行的独立指纹重算。无目标的源码态 Doctor 静态检查预算、清单和已声明程序的可用性。三种模式均不枚举共享父目录、读取其他插件或 MCP 配置、执行工具探针。

### 回滚最新活动事务

只撤销最新活动事务。可省略 `-TransactionId` 回滚当前最新一笔。首次安装回滚后为 EMPTY，升级回滚后应为前一版本的 ACTIVE。

```powershell
if (!$tx.transaction -or $tx.status -ne 'Applied') { throw 'No new transaction' }
.\management\Rollback.ps1 -HostTarget -TransactionId $tx.transaction
if ($LASTEXITCODE) { throw 'Rollback failed' }
.\management\Verify.ps1 -HostTarget
```

### 中断后恢复

先 Verify 判态。`-Recover` 与 `-TransactionId` 互斥。冲突或归档损坏时保留现场，按状态表处理。

```powershell
.\management\Verify.ps1 -HostTarget
.\management\Rollback.ps1 -HostTarget -Recover
if ($LASTEXITCODE) { throw 'Recover failed' }
.\management\Verify.ps1 -HostTarget
```

### 卸载

从 ACTIVE 单独生成卸载计划。检查受管删除范围后使用对应 ID。卸载后应为 `Empty/EMPTY`。已关闭的控制归档和运行日志保留在 AgyWin 下，卸载不会清空用户目录。

```powershell
$u = .\management\Plan.ps1 -HostTarget -Uninstall | ConvertFrom-Json
if ($LASTEXITCODE -or !$u.planId) { throw 'Uninstall plan failed' }
$u.changes
.\management\Uninstall.ps1 -HostTarget -PlanId $u.planId
if ($LASTEXITCODE) { throw 'Uninstall failed' }
.\management\Verify.ps1 -HostTarget
```

## 沙箱演练

```powershell
$s = 'review01'
$p = .\management\Plan.ps1 -Sandbox $s | ConvertFrom-Json
$tx = .\management\Apply.ps1 -Sandbox $s -PlanId $p.planId | ConvertFrom-Json
.\management\Verify.ps1 -Sandbox $s
.\management\Doctor.ps1 -Sandbox $s -Quick
.\management\Rollback.ps1 -Sandbox $s -TransactionId $tx.transaction
```

## 状态与处置

机器字段 state 表示安装或事务状态。status 保留原有成功值，例如 Verify 的 PASS 和 Empty、Recover 的 Recovered 和 NoChange。非正常状态或操作失败返回非零码。

| state | 判据与下一步 |
|---|---|
| EMPTY | 无归属、活动指针、pending 或受管文件，全部留存归档校验通过且已关闭。允许首次 Plan。 |
| ACTIVE | 归属、当前事务和前驱链一致，文件内容、身份和目录凭据匹配。允许升级、回滚或卸载。 |
| APPLYING | 创建或升级未提交。Recover 撤销已发布步骤。 |
| UNINSTALLING | 删除尚未提交到清理阶段。Recover 恢复卸载前的文件。 |
| ROLLING_BACK | 逆向操作进行中。再次 Recover 会识别已经恢复的文件。 |
| CLEANUP_PENDING | 已确定最终文件集。Recover 继续目录清理、关闭归档和终验，卸载在此阶段不会重新安装。 |
| CONFLICT | 遇到漂移或无法证明来源的文件、暂存文件、目录或标记。保留现场，先核对外部变更。 |
| CORRUPT | 缺失归属、校验失败、链路损坏、检查受阻或状态有歧义。保留现场，禁止按空安装覆盖。 |

无 pending 的 Recover 仍做完整校验。只有经验证的 EMPTY 或 ACTIVE 可返回 NoChange。缺失检查只接受 FileNotFoundError。孤立的未关闭归档会阻止新部署。仅当唯一孤立归档校验完整、前态与磁盘一致、没有创建目录或开始任何正逆向步骤且无目标暂存时，Recover 才能关闭它。发布标记前留下的 pending 暂存还须有该事务记录的真实身份。其他情况保留现场。

## 写入和恢复顺序

1. Plan、Verify 和所有写操作按目标根共用 Windows 命名互斥量。Plan 不建目录。Apply 在锁内按目标根、操作、原归属摘要、版本和变更重算计划。源码或目标变化时需重新预演。
2. 完整验证历史链，检测重复事务，最多 128 层。核对操作集、旧清单、原文件身份和 Base64 备份摘要。写入带 SHA-256 的事务归档，再独占发布 pending.json。控制区保留已关闭的审计记录。
3. 按 create、replace、delete 记录原值、预期摘要、开始、发布凭据和完成状态。文件在目标同目录独占暂存、flush、fsync、校验，发布前持久化真实卷序列号、128 位 FileId、摘要和安全描述符摘要。新文件使用 Windows 拒绝覆盖的 rename，替换前复核旧凭据后使用 replace。删除同样复核旧凭据。目录逐级独占创建，只有 mkdir 成功并记录实际身份才有清理权。
4. 先完成并复核 releases/<SHA256> 的文件，再发布 gemini/config 下的规则和 Skill。集成 SKILL.md 中的 `@PYTHON_EXE@` 和 `@AGYWIN_ENTRY@` 分别替换为已验证的解释器和发行入口绝对路径，PowerShell 单引号按字面量转义，入口固定指向该发行的 agywin.py。最后逐文件原子切换 active.json 和 control/ownership.json。旧版本保留以便回滚。卸载按相反顺序撤下受管目标。
5. 恢复先全量比对受影响和未变更的目标、当前事务及完整前驱链的目录与暂存凭据，通过后才开始逆向写入。控制区只接受当前事务按方向推导且具有已记录身份的暂存。恢复字节经重新发布会获得新身份，保留原步骤证据并更新前驱的有效归属凭据。若在创建暂存文件或目录后、记录身份前中断，不能从相同内容或路径推定来源，按冲突处理。
6. 卸载和回滚进入 CLEANUP_PENDING 后只移除身份匹配的空目录。已清理的目录可跳过，外部预建目录和非空目录保留。终验允许当前 pending 存在，复查实际目标、归属与完整历史，最后核对标记身份并删除 pending。终验失败仍可 Recover。

## 运行存证管理

`management/admin.py` 与兼容入口 `management/manage.py` 支持 `RunsPlan` 和 `RunsPrune`。必须指定 `--area <name>` 或 `--host`。以下示例仅针对沙箱。

```powershell
$admin = @('-I','-B','-S','-X','utf8','management/admin.py')
$filter = @('--area','review01','--expired')
$plan = & $py @admin RunsPlan @filter | ConvertFrom-Json
if ($LASTEXITCODE -or !$plan.planId) { throw 'RunsPlan failed' }
$plan | Select-Object projects,matches,skipped,releaseBytes
# 核对清单后，使用相同目标与筛选参数执行
& $py @admin RunsPrune @filter --plan-id $plan.planId
```

无筛选时只选过期记录。可用 `--project <64 位项目 ID>` 或 `--run-id <32 位运行 ID>` 定向选择，项目目录已删除也可使用。**定向选择要保留未过期记录时，必须同时传 `--expired`。** 预演不写盘，跳过原因包括 active_lease、evidence_drift、not_expired。执行时在区域锁内重算计划，对每项再取得租约，核对清单、字节、前缀摘要和身份。计划变更需重新预演。删除无法通过部署回滚撤销。

## 边界

支持本机普通文件。拒绝重解析点、硬链接、附加数据流、只读、隐藏、系统、压缩、稀疏、加密等非允许属性。所有者、主组或 DACL 漂移会阻止覆盖。受管规则文件、专属 Skill 子树及 releases 子树为保留范围，发现无归属文件时保留现场。

每个文件独立原子发布，跨文件一致性由事务恢复提供。测试使用双根模拟和进程硬退出，未模拟物理断电、真实跨卷部署或恶意进程实时交换路径。归档摘要用于检测损坏，不能抵御能同步重写归档与目标的攻击者。宿主侧仍需实机验证卷能力、特殊权限、安全审计信息和应用配置重载。
