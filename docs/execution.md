# 执行契约

## 四根与项目身份

安装根 INSTALL_ROOT 固定源码、能力声明与脚本桥接。本机工具锁由 STATE_ROOT 下的活动指针选择。源码的 WORK_ROOT 默认为安装根，已安装发行版默认为调用者当前目录。推荐使用入口绝对路径并在子命令前传 `--workspace <目录>`。项目根约束 inspect、read、管道清单、相对项目脚本、cwd 和 stdin。子进程自行解释其余参数，按自身权限运行。

源码的 STATE_ROOT 为仓库 `.work`。入口位于 `AgyWin/releases/<64 位小写十六进制摘要>` 时，STATE_ROOT 固定为该 AgyWin 目录，运行数据、控制文件均在发行目录之外。宿主集成根由 Profile Known Folder 下的 `.gemini/config` 定位，沙箱另有模拟映射。切换项目不会重定位状态或配置。安装版 doctor 核对发行指纹、预算与状态路径。宿主管理状态另用仓库的 Verify 和 Doctor -HostTarget。

项目身份绑定规范路径、卷和目录文件 ID。show 和 latest 只查同一项目与同一区域。旧记录缺少新 schema 或项目身份时，自动查询与回收均跳过。核验路径组件、大小写敏感目录、卷类型、链接和打开后的最终路径与文件身份。系统及 Git 固定工具可能是多硬链接文件，此例外仅限策略绑定的路径。文件检查无法锁定未来启动时子进程按名字重新打开的所有目标。

## 五个边界

1. Win32 Unicode 字符串传递路径。入口与项目文件用已知根校验，拒绝驱动器相对路径、ADS、保留名、硬链接和重解析点。绝对本地 exe 由调用方明确指定。WinGet 的已知链接解析为真实 exe。
2. 新建源码、文档、JSON 使用无 BOM UTF-8 与 LF。stdout 的 JSON 包装使用 UTF-8。
3. 既有文件先 inspect。BOM 优先最长匹配。FF FE 00 00 标记 bomAmbiguous，显式 UTF-16LE 可保留首字符 NUL。无 BOM 严格校验 UTF-8、GBK、GB18030，存在多个结果时要求调用方指定。无 BOM 且含 NUL 时只给 UTF-16/32 提示。混合编码无法通过一次全局猜测可靠恢复。
4. 文件读取和进程捕获先保留字节。stdin 默认 NUL/EOF，可从 --stdin 指定的工作区文件读取。下游 exe 之间通过原生管道直连。每段 stderr 单独读取。
5. 模型面向 JSON 预览。诊断输出按流独立增量解码，默认 BOM 或严格 UTF-8。可重复指定 `--stream-encoding stderr1=gb18030 --stream-encoding stdout=utf-8`。优先级依次为指定流、所有 stderr 的 `--stderr-encoding`、全局 `--encoding`。重复指定同一流或流名越界会拒绝启动。有坏字节时标明 issue，绝不通过替换字符掩盖。

## 文件

inspect 返回原始长度、SHA-256、编码候选、BOM 和换行统计。read --raw 不进行任何转码。read 的文本输出去除已识别 BOM 后编码为 UTF-8，保留原行分隔符。--lines M:N 使用从 1 开始、两端包含的行号。若 PowerShell 消费者将字节转成字符串，外层仍可能损失数据。

`encoding.splice` 是仅限工作区沙箱的内部接口。它用旧哈希和半开字节区间进行替换，检查字符边界、CRLF、BOM、编码往返和未修改字节。它将原文件装入内存，适合小型精确补丁。未提供对真实项目的通用写入入口。大文件按需分块读取。

## 本机工具锁与短入口

`config/tool-policy.json` 的 schema 3 声明 18 项能力。核心工具为 Python 3.14、pwsh、cmd、Git。node、rg 等缺失时仍可安装，调用缺失项返回 `MISSING_OPTIONAL` 和 125。源码态优先使用当前解释器和系统已知目录。项目内同名文件和 PATH 候选不能覆盖裸命令。显式指定路径前由调用者确认来源。

安装态从 `active.json` 读取 `release` 和 `binding`，核对当前归属凭据与 `bindings/<bindingId>.json` 摘要。每个进程首次解析已绑定程序时校验最终路径、卷、128 位 FileId 和 SHA-256，保留文件读句柄至调用结束。程序漂移返回 `TOOL_DRIFT`，不会自动改用另一个程序。管理版和已安装版 Doctor 都核验当前绑定及短入口。升级工具后按[重绑定流程](transactions.md#发现与重绑定)审阅新快照。

在 PowerShell 7.4+ 的 FileSystem 项目中，非敏感构建可用受管短入口。无需注册别名或改 PATH。

```powershell
$d = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'AgyWin\d.ps1'
& $d python build.py
$rc = $LASTEXITCODE
```

脚本在当前 pwsh 中直接调用绑定的 Python，使用 `-I -B -S -X utf8 <活动发行>\agywin.py --workspace <ProviderPath> run --mode diagnostic --`。余下参数逐项传给目标，不执行表达式。字面分隔符建议写成 `'--'` 或用字符串数组展开，避免 PowerShell 在调用脚本前消费语法标记。正常调用只输出一条诊断 JSON，保留原退出码，不二次执行或自动补读。无目标、非文件系统位置或维护中返回 125。与哈希入口共享运行租约和原始双流存证。默认原始日志可能含敏感信息。需要禁存、严格脱敏、超时参数、原始数据或补读时，使用下方完整入口。

### 执行契约与退出码

各阶段用 `contract` 区分 native、node_cli、powershell 和 batch。原生 exe 接收 CRT 风格参数，原始管道传递字节。PowerShell 脚本使用独立 pwsh 及对象管道，diagnostic 模式将 ErrorRecord 的类别、ID 和脚本栈写到 stderr。批处理仍拒绝百分号、感叹号、双引号、`& | ^ < >` 和 U+0000–001F。显式传入的 conda.exe 仅作用于子进程，本程序不加载激活脚本，也不修改父进程环境。

安装或重绑定时，若绑定 node 同级 `node_modules/<包>/package.json` 的 `name` 和 `bin` 匹配，快照可收录 npm、npx、pnpm、yarn、eslint 的 JS 入口。npx 属于 npm 包。仅接受包内普通 .js、.cjs、.mjs 文件，绑定清单和脚本的 FileId、卷号及 SHA-256。裸命令由绑定 node 直接运行，允许空格、引号和 &。未锁定入口时报 MISSING_OPTIONAL，显式 .cmd 始终执行批处理检查。漂移报 TOOL_DRIFT。入口校验不覆盖脚本动态加载的所有传递依赖。

每段保留原始 exitCode 和兼容的 semantic，新增 semanticClass、isFailure。整体失败由退出语义或执行器故障决定，输出出现 error 不会把退出 0 改成失败。未知非零码的 semantic 为 error，semanticClass 为 unknown。识别 Python 的 -m 模块及 Git、Ruff 子命令时跳过带值选项，`--` 后的值不作开关。

| 退出条件 | 分类 | isFailure |
|---|---|---|
| rg 或 git grep 返回 1 | no_match | false |
| git diff 带 --quiet、--exit-code 或 --no-index 返回 1 | different | false |
| git merge-base --is-ancestor 返回 1 | not_ancestor | false |
| robocopy 返回 0–7 | success 或复制、额外项及不匹配位组合 | false |
| pytest 返回 5 | no_tests | true |
| Ruff check、ESLint 返回 1 | lint_violations | true |
| mypy 返回 1 | type_errors | true |

## 命令

```powershell
$root = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'AgyWin'
$active = Get-Content -LiteralPath "$root\active.json" -Raw | ConvertFrom-Json
$lock = Get-Content -LiteralPath "$root\bindings\$($active.binding).json" -Raw | ConvertFrom-Json
$py = $lock.tools.python.resolvedPath
$aw = @('-I','-B','-S','-X','utf8',"$root\releases\$($active.release)\agywin.py",'--workspace',(Get-Location).ProviderPath)
$run = & $py @aw run --mode diagnostic --timeout 60 -- git --no-pager --version
$rc = $LASTEXITCODE
$r = $run | ConvertFrom-Json
& $py @aw show $r.id --meta
& $py @aw show $r.id --encoding utf-8 --tail 20
& $py @aw show $r.id --safe --encoding utf-8 --lines 20:40
& $py @aw show $r.id --stderr --errors
```

- 允许直接调用获准的本地 exe。参数按 Windows 常见 CRT 规则序列化。自定义命令行解析器仍需按工具验证。
- 工作区 ps1 通过 pwsh -NoProfile -NonInteractive -File 在独立子进程内初始化 UTF-8 并转发参数。脚本显式写原生字节时仍按自己的契约。cmd 和 bat 使用 cmd /d /v:off /s /c，拒绝可能二次解释的动态字符或过长参数。含此类内容走普通 exe 或输入文件。
- `--pipeline` 读取工作区内至多 256 KiB 的 JSON 文件，`--pipeline-json` 接受至多 16 KiB 的内联 UTF-8 JSON。两者与 `-- argv` 三选一。内容为 1–16 个非空字符串 argv 数组，拒绝 NUL。运行前校验全部阶段。最终 stdout 及各段 stderr 分开，前段使用 stderr1、stderr2，末段名为 stderr。中间 stdout 直连且不另外复制。
- Windows 使用 CPython 3.14 自带 _winapi、ctypes 和 msvcrt。使用 STARTUPINFOEX 的 JOB_LIST 和 HANDLE_LIST，复制三条流的句柄并在创建挂起进程时加入 Job。属性不支持时降级为挂起后分配。全部阶段创建成功后下游先恢复。查看 created、resumed、exited、failedStage（从零起）和 sideEffectsUncertain。无法加入作业时终止本次挂起进程。只用于一次性命令，最后关闭 Job，包含持有管道的孙进程。外部传输消费者仍须持续读取 raw 输出。
- 总超时从执行器开始准备时计时，包含捕获初始化、运行区锁等待和创建管道。--timeout 默认 600 秒。--idle 仅按执行器可见的 stdout/stderr 活动计算，默认 0 关闭。两个值均可用 0 禁用。读取或交付队列阻塞时标记 backpressure，暂停静默判定，仍执行总超时。磁盘或外部接收端阻塞时无法提供硬实时截止。
- Ctrl+C 请求取消，显式停止 Job、限时确认进程树退出、排空管道并提交存证。整体返回 130，status 为 cancelled，cancelled 为 true，cancelReason 为 KeyboardInterrupt。stages 保留各阶段的 jobAssignment 和观察到的原始退出码。terminationScope 为 job 或 none。Job 终止确认要求直接阶段已退出、unconfirmedPids 为空且 jobActiveProcesses 为 0。查询失败时活动数为 null，terminationConfirmed 为 false。delivery 和 drainReason 分别给出交付结果和排空原因。副作用不确定时检查 sideEffectsUncertain。
- 正常保留原码。上游实际错误优先于末段成功。所有阶段的原码、语义和整体状态分别返回。工具语义表见 config/exit-codes.json。超时 124，执行器异常 125。目标程序也可能返回同码，需要看状态。NTSTATUS 的元数据按无符号 32 位记录，PowerShell 可按有符号数显示。
- 运行前选择 --mode raw、text 或 diagnostic。raw 默认原样透传两条标准流，避免合并 stderr、对象管道和终端显示污染。结构数据可显式加 --data json、ndjson、csv、xml、binary，使模式误选直接报错。text 返回有界可读预览。diagnostic 额外保留首错、近期错误、栈和首尾片段。预览会对空行、进度和控制序列做展示处理。每流上限 8192 字符，超长行分窗扫描并在命中附近截取，firstError 另存首个命中片段，issueOffset 为零基字节偏移。
- 该程序无法撤销外部副作用，也不会自行重跑。退出 0 不代表任意工具的业务结果正确。调用方应另行核对业务产物或协议终止事件。

## 诊断与定位

diagnostic 按工具和内容选择 Python/pytest/mypy/Ruff、JS/TS、Rust/Go/C++、.NET、JVM 或通用解析器。通用解析器还处理 PowerShell、Git 和 Docker。Traceback 标题可成为 firstError，真正的异常和最后的用户帧见 firstDiagnostic。rootCause 按置信度、包装层和异常链选取，可能随 Rust span、模板实例化或 Java 内层异常更新。这些推断仅供排查。

每流保存 8 条上下文，diagnostics 最多 16 项。全任务限 256 个事件去重键、4096 个旧式命中摘要和 64 个常规事件，限额外为尚未命中的流保留首诊断。JSON 展示预算单段 8 KiB、多段 16 KiB，超额依次精简明细和片段，标记 displayTruncated 或 diagnosticsTruncated。完整存证元数据可通过 --meta 查看。根因和事件内容均取自脱敏展示窗。terminalSequenceIncomplete 表示流尾控制串未闭合。

stage 从 0 开始，physicalLine 和 frame 从 1 开始。LF 或 CRLF 结束物理行，裸 CR 产生新帧，连续进度仅留有界样本。byteStart/byteEnd 与 charStart/charEnd 是命中片段的零基半开区间，前者计入 BOM，后者以去掉 BOM 后的 Unicode 码点计。无法可靠对齐时返回 null。observed 只表达执行器识别事件的顺序，补读旧记录或 raw 时反映重新解析顺序，不能推断多个进程间的严格时序。

## 捕获与补读

默认写入 STATE_ROOT/runs/<id>。使用 --area name 时切换为 .sandbox/name/runs/<id>，源码下的命名沙箱在仓库内，安装后的命名沙箱在 AgyWin 下。id 为 32 位小写十六进制。raw 的两条流中都不插入 id。并发时在调用前生成唯一 --run-id，随后按 id 查询。`runs list --limit 10` 按开始时间倒序列出同一项目和区域的 id、status、exitCode、started、bytes、capture。`latest` 遇到重叠运行、相同开始时间或未结束的竞争记录时返回 125 并列出候选 ID。已有目录阻止重复使用同一标识符，过期后不能依赖它防重。

每区默认最多 512 条、原始流与稀疏索引合计 1 GiB、留存 24 小时。孤儿也占配额，正常元数据不计入流容量。--max-bytes 必须为正且不能超过区域上限，--hours 可设为 0 至区域留存上限，只能缩短本项目的留存。按需回收在区域锁内进行。容量紧张时，可按时间回收其他项目已超过区域留存期的记录。保留其他项目未过期记录、租约占用项、归属不明或内容漂移项。见[回收预演](transactions.md#运行存证管理)。

捕获无法初始化时不启动命令，capture 为 init_failed，容量不足返回 125，准备超时返回 124。命令启动后的存储异常与业务退出码分开报告。quota 表示容量用尽，short_write 表示短写，incomplete 表示交付或终止未确认等情况。查看 storageWarnings 中的 evidence_drift 等警告。每流分别保存 receivedBytes、storedBytes、receivedSha256、storedSha256 和 captureStatus。新建流还保存 volumeSerial 和 fileId。补读和回收均核对已存前缀长度、摘要及可用身份，兼容没有身份字段的旧记录。

`meta.json` 记录每流请求与实际编码、BOM/歧义、issue、issueOffset。诊断模式另存 parserVersion 和有界事件。raw 在运行时不提取诊断。已提交流及可选索引在补读前均核对完整 SHA-256、长度和文件身份，旧记录可无索引。已记录的编码优先用于补读，显式指定其他编码会放弃原索引。

```powershell
$pipe = '[["python","-I","-B","-S","-X","utf8","build.py"],["rg","warning","-"]]'
$r = & $py @aw run --mode diagnostic --pipeline-json $pipe --stream-encoding stderr1=gb18030 | ConvertFrom-Json
& $py @aw runs list --limit 5
& $py @aw show $r.id --diagnostics
& $py @aw show $r.id --stream stderr1 --diagnostics
& $py @aw show $r.id --stream stderr1 --around-error 1 --context 6 --safe
& $py @aw show $r.id --bytes 0:128 --raw
```

--diagnostics 默认汇总所有流，可用 --stream 或 --stderr 缩小范围。--around-error 选择当前流保留列表中的第 N 项，从 1 开始，默认前后各 6 个物理行，可设 --context 0。--bytes 以原始字节指定零基半开区间，--raw 允许任意边界，--safe 要求有效文本边界并先脱敏，无法对齐的部分窗口保守隐藏。未指定流时读取 stdout。安全补读仍从流首推进过滤状态。单条物理行可能很长，按字节限定可控制补读量。

show 持有读租约。--tail 在同一只读句柄上合并哈希与检查，再读取指定行。--safe 可与 --lines 或 --tail 组合，从流首推进控制串与 PEM 状态，仅输出选中行的脱敏文本。--safe 与 --raw 互斥。--raw 仍输出已存原始字节。补读不完整存证的已存前缀后返回 125，可用 --meta 查询取消和捕获状态。

--no-store 不生成运行目录，--sensitive 限制在预览模式且禁落盘。--redact-strict 禁存盘并隐藏输出正文。预览对常见 token、密码和认证头做启发式脱敏。默认原始日志不脱敏。敏感任务不要在 argv 中传递秘密，且避免把原文送入模型。子进程自己的文件与网络行为不受此选项控制。
