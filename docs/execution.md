# 执行契约

## 四根与项目身份

安装根 INSTALL_ROOT 固定源码、策略、工具与脚本桥接。源码的 WORK_ROOT 默认为安装根，已安装发行版默认为调用者当前目录。推荐使用入口绝对路径并在子命令前传 `--workspace <目录>`。项目根约束 inspect、read、管道清单、相对项目脚本、cwd 和 stdin。子进程自行解释其余参数，按自身权限运行。

源码的 STATE_ROOT 为仓库 `.work`。入口位于 `AgyWin/releases/<64 位小写十六进制摘要>` 时，STATE_ROOT 固定为该 AgyWin 目录，运行数据、控制文件均在发行目录之外。宿主集成根由 Profile Known Folder 下的 `.gemini/config` 定位，沙箱另有模拟映射。切换项目不会重定位状态或配置。安装版 doctor 核对发行指纹、预算与状态路径。宿主管理状态另用仓库的 Verify 和 Doctor -HostTarget。

项目身份绑定规范路径、卷和目录文件 ID。show 和 latest 只查同一项目与同一区域。旧记录缺少新 schema 或项目身份时，自动查询与回收均跳过。核验路径组件、大小写敏感目录、卷类型、链接和打开后的最终路径与文件身份。系统及 Git 固定工具可能是多硬链接文件，此例外仅限策略绑定的路径。文件检查无法锁定未来启动时子进程按名字重新打开的所有目标。

## 五个边界

1. Win32 Unicode 字符串传递路径。入口与项目文件用已知根校验，拒绝驱动器相对路径、ADS、保留名、硬链接和重解析点。绝对本地 exe 由调用方明确指定。WinGet 的已知链接解析为真实 exe。
2. 新建源码、文档、JSON 使用无 BOM UTF-8 与 LF。stdout 的 JSON 包装使用 UTF-8。
3. 既有文件先 inspect。BOM 优先最长匹配。FF FE 00 00 标记 bomAmbiguous，显式 UTF-16LE 可保留首字符 NUL。无 BOM 严格校验 UTF-8、GBK、GB18030，存在多个结果时要求调用方指定。无 BOM 且含 NUL 时只给 UTF-16/32 提示。混合编码无法通过一次全局猜测可靠恢复。
4. 文件读取和进程捕获先保留字节。stdin 默认 NUL/EOF，可从 --stdin 指定的工作区文件读取。下游 exe 之间通过原生管道直连。每段 stderr 单独读取。
5. 模型面向 JSON 预览。诊断输出按流独立增量解码，默认 BOM 或严格 UTF-8。已知 GBK 由 --encoding gbk 或 --stderr-encoding gbk 指定。有坏字节时标明 issue，绝不通过替换字符掩盖。

## 文件

inspect 返回原始长度、SHA-256、编码候选、BOM 和换行统计。read --raw 不进行任何转码。read 的文本输出去除已识别 BOM 后编码为 UTF-8，保留原行分隔符。--lines M:N 使用从 1 开始、两端包含的行号。若 PowerShell 消费者将字节转成字符串，外层仍可能损失数据。

`encoding.splice` 是仅限工作区沙箱的内部接口。它用旧哈希和半开字节区间进行替换，检查字符边界、CRLF、BOM、编码往返和未修改字节。它将原文件装入内存，适合小型精确补丁。未提供对真实项目的通用写入入口。大文件按需分块读取。

## 命令

```powershell
$py = 'E:\c6_python\python.exe'
$aw = @('-I','-B','-S','-X','utf8','.\agywin.py')
$run = & $py @aw run --mode diagnostic --timeout 60 -- git --no-pager --version
$rc = $LASTEXITCODE
$r = $run | ConvertFrom-Json
& $py @aw show $r.id --meta
& $py @aw show $r.id --encoding utf-8 --tail 20
& $py @aw show $r.id --safe --encoding utf-8 --lines 20:40
& $py @aw show $r.id --stderr --errors
```

- 裸命令只解析 config/tool-policy.json 中的映射。缺失时报告错误，避免切换到其他程序。允许直接调用获准的本地 exe。参数按 Windows 常见 CRT 规则序列化。自定义命令行解析器仍需按工具验证。
- 工作区 ps1 通过 pwsh -NoProfile -NonInteractive -File 在独立子进程内初始化 UTF-8 并转发参数。脚本显式写原生字节时仍按自己的契约。cmd 和 bat 使用 cmd /d /v:off /s /c，拒绝可能二次解释的动态字符或过长参数。含此类内容走普通 exe 或输入文件。
- --pipeline 接收工作区内 JSON 文件，内容为 1–16 个字符串 argv 数组。运行前校验全部阶段。最终 stdout 及各段 stderr 分开，前段使用 stderr1、stderr2，末段名为 stderr。中间 stdout 直连且不另外复制。
- Windows 使用 CPython 3.14 自带 _winapi、ctypes 和 msvcrt。使用 STARTUPINFOEX 的 JOB_LIST 和 HANDLE_LIST，复制三条流的句柄并在创建挂起进程时加入 Job。属性不支持时降级为挂起后分配。全部阶段创建成功后下游先恢复。查看 created、resumed、exited、failedStage（从零起）和 sideEffectsUncertain。无法加入作业时终止本次挂起进程。只用于一次性命令，最后关闭 Job，包含持有管道的孙进程。外部传输消费者仍须持续读取 raw 输出。
- 总超时从执行器开始准备时计时，包含捕获初始化、运行区锁等待和创建管道。--timeout 默认 600 秒。--idle 仅按执行器可见的 stdout/stderr 活动计算，默认 0 关闭。两个值均可用 0 禁用。读取或交付队列阻塞时标记 backpressure，暂停静默判定，仍执行总超时。磁盘或外部接收端阻塞时无法提供硬实时截止。
- Ctrl+C 请求取消，显式停止 Job、限时确认进程树退出、排空管道并提交存证。整体返回 130，status 为 cancelled，cancelled 为 true，cancelReason 为 KeyboardInterrupt。stages 保留各阶段的 jobAssignment 和观察到的原始退出码。terminationScope 为 job 或 none。Job 终止确认要求直接阶段已退出、unconfirmedPids 为空且 jobActiveProcesses 为 0。查询失败时活动数为 null，terminationConfirmed 为 false。delivery 和 drainReason 分别给出交付结果和排空原因。副作用不确定时检查 sideEffectsUncertain。
- 正常保留原码。上游实际错误优先于末段成功。所有阶段的原码、语义和整体状态分别返回。工具语义表见 config/exit-codes.json。超时 124，执行器异常 125。目标程序也可能返回同码，需要看状态。NTSTATUS 的元数据按无符号 32 位记录，PowerShell 可按有符号数显示。
- 运行前选择 --mode raw、text 或 diagnostic。raw 默认原样透传两条标准流，避免合并 stderr、对象管道和终端显示污染。结构数据可显式加 --data json、ndjson、csv、xml、binary，使模式误选直接报错。text 返回有界可读预览。diagnostic 额外保留首错、近期错误、栈和首尾片段。预览会对空行、进度和控制序列做展示处理。每流上限 8192 字符，超长行分窗扫描并在命中附近截取，firstError 另存首个命中片段，issueOffset 为零基字节偏移。
- 该程序无法撤销外部副作用，也不会自行重跑。退出 0 不代表任意工具的业务结果正确。调用方应另行核对业务产物或协议终止事件。

## 捕获与补读

默认写入 STATE_ROOT/runs/<id>。使用 --area name 时切换为 .sandbox/name/runs/<id>，源码下的命名沙箱在仓库内，安装后的命名沙箱在 AgyWin 下。id 为 32 位小写十六进制。raw 的两条流中都不插入 id。并发时在调用前生成唯一 --run-id，随后按 id 查询。latest 仅适用于无并发的情况。已有目录阻止重复使用同一标识符，过期后不能依赖它防重。

每区默认最多 512 条、原始流合计 1 GiB、留存 24 小时。孤儿也占配额，正常元数据不计入流容量。--max-bytes 必须为正且不能超过区域上限，--hours 可设为 0 至区域留存上限，只能缩短本项目的留存。按需回收在区域锁内进行。容量紧张时，可按时间回收其他项目已超过区域留存期的记录。保留其他项目未过期记录、租约占用项、归属不明或内容漂移项。见[回收预演](transactions.md#运行存证管理)。

捕获无法初始化时不启动命令，capture 为 init_failed，容量不足返回 125，准备超时返回 124。命令启动后的存储异常与业务退出码分开报告。quota 表示容量用尽，short_write 表示短写，incomplete 表示交付或终止未确认等情况。查看 storageWarnings 中的 evidence_drift 等警告。每流分别保存 receivedBytes、storedBytes、receivedSha256、storedSha256 和 captureStatus。新建流还保存 volumeSerial 和 fileId。补读和回收均核对已存前缀长度、摘要及可用身份，兼容没有身份字段的旧记录。

show 持有读租约。--tail 在同一只读句柄上合并哈希与检查，再读取指定行。--safe 可与 --lines 或 --tail 组合，从流首推进控制串与 PEM 状态，仅输出选中行的脱敏文本。--safe 与 --raw 互斥。--raw 仍输出已存原始字节。补读不完整存证的已存前缀后返回 125，可用 --meta 查询取消和捕获状态。

--no-store 不生成运行目录，--sensitive 限制在预览模式且禁落盘。--redact-strict 禁存盘并隐藏输出正文。预览对常见 token、密码和认证头做启发式脱敏。默认原始日志不脱敏。敏感任务不要在 argv 中传递秘密，且避免把原文送入模型。子进程自己的文件与网络行为不受此选项控制。
