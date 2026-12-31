# 受管事务与恢复

## 目标与权限

宿主和沙箱共用一套八态事务引擎。命令行只接受目标开关或单个沙箱名，不能传入任意发行、配置或控制目录。宿主使用 Win32 `SHGetKnownFolderPath` 定位当前用户的 LocalAppData 和 Profile，不从项目或环境变量选根。

| 目标 | 发行与运行区 | 集成与控制区 |
|---|---|---|
| `-HostTarget` | `%LOCALAPPDATA%\AgyWin` 下的 `releases\<sha256>`、`bindings\<bindingId>.json`、`d.ps1`、`active.json`、`runs` | `~\.gemini\config` 下的 `rules\agy-windows.md` 和 `skills\agy-windows\**`。控制区在 `AgyWin\control`。 |
| `-Sandbox <name>` | 仓库 `.sandbox\<name>\host` 下的发行、绑定、短入口和指针。安装入口写 `host\runs`，源码 `--area` 写沙箱根的 `runs` | `host\gemini\config` 与 `.sandbox\<name>\control`。测试也支持分离双根。 |

沙箱名仅允许小写字母、数字、短横线和下划线，首位只能是字母或数字，最长 49 位。管理命令从仓库执行。`management/admin.py` 和兼容入口 `management/manage.py` 接受 `Discover|Plan|Apply|RebindPlan|RebindApply|Verify|Doctor|Rollback|Recover|Uninstall`，目标选 `--host` 或 `--area <name>`。`Plan --host-plan` 兼容旧只读预演，`Plan.ps1 -HostPlan` 是 `-HostTarget` 的别名。

引导优先采用可信的 `-PythonExe`。宿主已安装时核对指针、当前归属、绑定快照与 Python 摘要。无有效绑定时只查 PythonCore 3.14 注册项，无法定位或解释器内容漂移时请显式传入可信路径。沙箱默认查 PythonCore 3.14。脚本实测隔离参数，启动管理器的解释器也是初装与重绑的默认 Python。管理命令输出单条 JSON，检查 `$LASTEXITCODE` 后再使用字段。PowerShell 参数绑定错误发生在脚本执行前。

## 发现与重绑定

`Discover` 只读检查显式路径、当前解释器、PythonCore、系统目录、Program Files 和已知 WinGet 位置。输出所有候选、来源、最终路径、文件身份和摘要，另列 `missingCore`、`missingOptional`。PATH 中的 `path_candidate` 仅供审阅。不会运行候选程序。确认可信后，按需用可重复的 `--tool name=绝对路径` 或 `--tools-json 文件` 选择。JSON 是逻辑名到路径的对象，可用 `null` 排除可选项。避免重复声明同一项。PowerShell 对应 `-Tool` 字符串数组、`-ToolsJson`。Plan 与 Apply 必须使用同一组参数。

```powershell
$py = Read-Host '可信 Python 3.14 的绝对路径'
$admin = @('-I','-B','-S','-X','utf8','management/admin.py')
$target = @('--area','demo01')
& $py @admin Discover @target
# 对已安装的沙箱，在升级工具后单独预演
$r = & $py @admin RebindPlan @target | ConvertFrom-Json
if ($LASTEXITCODE -or !$r.planId) { throw 'RebindPlan failed' }
$r | Select-Object sourceSha256,bindingId,tools,changes
# 核对新身份后执行
& $py @admin RebindApply @target --plan-id $r.planId
```

`Plan.ps1 -Rebind` 和 `Apply.ps1 -Rebind` 分别对应这两个命令。普通 Apply 拒绝重绑定计划。重绑定读取已安装发行，重新取证，迁移路径可显式覆盖。原锁与发行保持可用作回滚凭据。若 Python 路径改变，会同步渲染受管 Skill 示例。回滚只恢复旧锁及集成文件，不降级外部软件。旧二进制尚未恢复时 Doctor 和调用仍报告 `TOOL_DRIFT`。Verify 检查受管事务本身。

## 宿主操作 SOP

以下写命令供独立验收后的宿主侧使用。安装前先结束使用本工具的任务，核对当前账户、计划根、变更列表和发行指纹。升级同样从新源码重新 Plan。若 Verify 显示未完成事务，先按下文处理。

```powershell
# 从仓库根执行
$py = Read-Host '可信 Python 3.14 的绝对路径'
.\management\Discover.ps1 -HostTarget -PythonExe $py
.\management\Doctor.ps1 -HostTarget -Quick -PythonExe $py
if ($LASTEXITCODE) { throw 'Doctor failed' }
.\management\Verify.ps1 -HostTarget -PythonExe $py
if ($LASTEXITCODE) { throw 'Verify failed' }
$p = .\management\Plan.ps1 -HostTarget -PythonExe $py | ConvertFrom-Json
if ($LASTEXITCODE -or !$p.planId) { throw 'Plan failed' }
$p | Select-Object state,roots,sourceSha256,bindingId,launcher,tools,planId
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

1. Plan、Verify 和所有写操作按目标根共用 Windows 命名互斥量。Plan 不建目录。Apply 在锁内按目标根、操作、原归属摘要、版本和变更重算计划。`sourceSha256` 仅由发行清单的文件名及字节决定，`bindingId` 为规范化工具快照 JSON 的 SHA-256。计划覆盖二者。在锁内重算并比对 planId 后持有已复核的程序读句柄，工具被替换时拒绝使用原计划。
2. 完整验证历史链，检测重复事务，最多 128 层。核对操作集、旧清单、原文件身份和 Base64 备份摘要。写入带 SHA-256 的事务归档，再独占发布 pending.json。控制区保留已关闭的审计记录。
3. 按 create、replace、delete 记录原值、预期摘要、开始、发布凭据和完成状态。文件在目标同目录独占暂存、flush、fsync、校验，发布前持久化真实卷序列号、128 位 FileId、摘要和安全描述符摘要。新文件使用 Windows 拒绝覆盖的 rename，替换前复核旧凭据后使用 replace。删除同样复核旧凭据。目录逐级独占创建，只有 mkdir 成功并记录实际身份才有清理权。
4. 按 `releases/<sourceSha256>/**`、`bindings/<bindingId>.json`、`gemini/config/**`、`d.ps1`、`active.json`、`control/ownership.json` 发布。集成 Skill 模板的 `@PYTHON_EXE@`、`@AGYWIN_ENTRY@` 分别渲染为锁定的解释器与发行入口。短入口模板只绑定控制目录与租约名，每次从活动指针读取发行和锁。旧发行、旧绑定保留在清单中。卸载和撤下新建目标按逆序进行，恢复前驱时最后写入更新了实际文件身份的归属。
5. 恢复先全量比对受影响和未变更的目标、当前事务及完整前驱链的目录与暂存凭据，通过后才开始逆向写入。控制区只接受当前事务按方向推导且具有已记录身份的暂存。恢复字节经重新发布会获得新身份，保留原步骤证据并更新前驱的有效归属凭据。若在创建暂存文件或目录后、记录身份前中断，不能从相同内容或路径推定来源，按冲突处理。
6. 卸载和回滚进入 CLEANUP_PENDING 后只移除身份匹配的空目录。已清理的目录可跳过，外部预建目录和非空目录保留。终验允许当前 pending 存在，复查实际目标、归属与完整历史，最后核对标记身份并删除 pending。终验失败仍可 Recover。

## 运行租约与 v0.1.1 迁移

短入口和安装版执行器通过按受管根命名的 Windows 事件共享读租约。写操作在管理互斥量内声明写入并检查读者，读者先声明再检查写者。运行中写操作返回 `ACTIVE_LEASE`，不发布 pending。维护中启动返回 `TRANSACTION_PENDING`。进程退出自动释放内核句柄，控制目录无租约文件。高频路径只核对当前状态，不遍历历史。

v0.1.1 的 schema 2 单字段指针和 `control/transactions` 归档可直接验证。用新版 Plan / Apply 升级，原发行和前驱链保留。新版同样使用 schema 2，含绑定的事务另存于控制目录同级的 `binding-transactions`，避免旧管理器按旧格式解析已关闭的新事务。新版在两个目录核对整条链并拒绝重复 ID。回滚到旧版时撤下新入口和绑定，清理本次创建的空目录，恢复旧指针和 Skill 字节。重新发布会生成新 FileId，归属及前驱 live 凭据随之更新。此时可用 v0.1.1 Verify 验证。新旧归档均留存供审计。

## 运行存证管理

v0.3.0 的 schema 3 仅用于 `runs` 下的**运行存证**。双根部署、八态事务、受管清单、工具绑定和事务归档格式沿用原契约。新运行记录为 schema 3，读取、`runs list`、自动淘汰与管理计划可混用 schema 2 和 3，不自动重写旧记录。回滚后的旧执行器可能跳过 schema 3，回滚前可用新版入口补读。压缩格式与三组字节计量见[执行契约](execution.md)。

每流可选 `<stream>.idx`，和 `.bin` 一起列入 `managedFiles`，`streams.<流名>.index` 保存长度、SHA-256、卷和 FileId。捕获时约每 MiB 在完整字符边界记录一个 16 字节小端锚点，依次为字节位置、已结束的物理行数、含裸 CR 的记录数，避开 CRLF 中间。索引占原流至多 0.5%，同计区域容量和回收字节。短流、非法编码、配额不足或旧存证可无索引，按顺序读取。索引仅用于减少第二遍文本定位工作。回收仍先核对租约、精确清单、ADS、身份和完整摘要，再用 FileDispositionInfo 删除。区域锁账本无法单独证明文件未漂移，非空区域仍清点目录和实际用量。

### 当前项目 GC

在同一个工作根和存储区执行以下两步。`$aw` 是[执行契约](execution.md)中的完整入口参数。`runs gc` 默认只读，无运行区时也不建目录。它只选择本项目已过区域留存期的记录，已通过元数据校验且属于本项目的记录如有文件清单异常，`skipped` 返回 ID 和 `manifest_mismatch`，不回收该记录。其他项目及归属未知项不进入项目报告。`usedBytes`、`records` 为本项目计量，`releaseBytes` 包含实际落盘流与索引。

```powershell
$plan = & $py @aw runs gc | ConvertFrom-Json
if ($LASTEXITCODE -or !$plan.planId) { throw 'GC 计划失败' }
$plan | Select-Object matches,skipped,releaseBytes
# 核对回收清单并取得明确授权后才执行
& $py @aw runs gc --plan-id $plan.planId
```

执行时持区域锁重算计划，按记录复核目录、元数据、租约、流及索引的身份和摘要。仅在计划、证据匹配且租约空闲时删除。目录与文件均通过已打开的 Win32 句柄设置 `FileDispositionInfo`，不按路径重新打开删除。之后重算区域用量。过期计划或核验失败返回 125。回收按条进行，中途出错时已经删除的条目不能恢复，应重新预演。

自动淘汰的四级顺序为本项目过期、其他项目过期、本项目未过期、其他项目未过期。第一级按请求留存期回收。第二、三级仅在数量或容量不足时按开始时间从早到晚回收，第二级采用区域留存期。第四级受保护，容量不足时拒绝新增或标记部分捕获。`runs gc` 不提供改变项目、缩短留存或强制跳过核验的参数。

### 区域管理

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

支持本机普通文件。拒绝重解析点、硬链接、附加数据流、只读、隐藏、系统、压缩、稀疏、加密等非允许属性。所有者、主组或 DACL 漂移会阻止覆盖。受管规则文件、专属 Skill 子树、releases 和 bindings 子树、d.ps1 与活动指针为保留范围，发现无归属文件时保留现场。

每个文件独立原子发布，跨文件一致性由事务恢复提供。测试使用双根模拟和进程硬退出，未模拟物理断电、真实跨卷部署或恶意进程实时交换路径。归档摘要用于检测损坏，不能抵御能同步重写归档与目标的攻击者。宿主侧仍需实机验证卷能力、特殊权限、安全审计信息和应用配置重载。
