# 验收与实验方法

## 离线测试矩阵

[验收记录](../benchmarks/reports/acceptance.json) 保存每个用例名称、失败、跳过和版本摘要。阶段内的辅助程序、规则和配置使用同一版本指纹，文档和基准脚本不参与发行版哈希。

v0.1.1 沿用原 156 项用例名称，新增未编号回归。静态矩阵仍按原 136 个编号核对。新增覆盖控制区正逆向暂存与孤立归档硬退出、历史目录替换、8 项目 512 条满载、流替换与读租约、日志管理计划失效、取消和 Job 进程树、背压、脱敏切点、Doctor 访问哨兵及评测反例。

| 组别 | 覆盖 |
|---|---|
| E01–E17 | BOM 与编码、二进制、换行边界、双流、隔离 Python、无窗口和脱离控制台 |
| P01–P12 | 参数、批处理拒绝、特殊路径、长路径、重解析点、UNC 拒绝、硬链接 |
| X01–X18 | 上下游状态、语义码、双流、进度、超时、进程树、结构化原文、证据补读、磁盘故障注入 |
| D01–D10 | 预演、幂等、升级、中断、漂移、冲突、回滚、卸载、宿主非干扰 |
| D11–D13 | 在发行、集成、活动指针、归属切换和卸载清理后用真实子进程 os._exit 中断，连续中断 Rollback 和 Recover |
| D14–D17 | 同内容异身份文件、目录与标记替换、缺失归属与 stat 失败、归档损坏、环和深度、清理失败重试 |
| D18–D21 | 双根升级可见顺序、同目录暂存、只读与 ADS、硬链接、Junction、共享冲突、Plan 与 Apply 串行、终验失败重试 |
| D22–D25 | PowerShell 原生错误偏好、互斥与非法参数、导入异常、只读目标、5.1 与 7 的交互入口解析、Known Folder、JSON、网络盘、缺失 Path 和探针分级 |
| P13–P20、E18–E26 | 驱动器组件、项目隔离、句柄漂移、BOM 重叠、精确补丁与单次检查 |
| X19–X35、A13–A20 | 创建即入 Job、挂起降级与失败、独立看门、断管、语义码及 PowerShell 桥接 |
| L01–L10、S01–S12 | 首错、控制串、脱敏、清单、读租约、短写、孤儿配额及前缀哈希 |
| 宿主适配器 5 项 | 分离双根全生命周期、已安装入口和真实 Skill 示例、拒绝越界与重解析点、共享目录不枚举、六个脚本的目标参数 |
| 附加 | SHA-256 漂移、配额和过期、真实 os._exit 中断、脚本入口、损坏归档、NTSTATUS、只读与锁定、首因回归、规则预算 |

D10 使用工作区内的模拟配置、注册表和 PATH 哨兵，禁止管理操作调用真实注册表或写环境。沙箱 Doctor 两种模式只检查受管源码与模拟部署，完整模式另核对发行指纹。源码态无目标 Doctor 只读取受管源码和声明工具的静态状态。所有标准库测试通过 `tests/suite.py --report` 执行。验证程序使用项目下独立临时子目录，部署演练只允许模拟目标。X17 以容量裁剪和模拟 ENOSPC 覆盖写失败，不占满真实磁盘。X07 的 100 MiB、1 GiB 负载另由完整微基准验证。

静态检查使用 `tests/static.py`，在内存编译 Python，解析 PowerShell AST 与 JSON，检查 UTF-8 无 BOM、LF、文件末尾、测试编号、规则 frontmatter、参考链接及预算。frontmatter 校验只覆盖项目使用的简单标量语法。估算 Token 为 ceil(ASCII 字符数 / 3 + 1.2 × 非 ASCII 字符数)，包含文件头和换行。常驻估算计入规则、Skill 名称、描述和示例路径，未测量真实模型的模板与缓存。

## Wave 2A · v0.2.0

保留 v0.1.1 的 191 个测试及原编号，新增 27 个离线用例。规则、Skill、常驻估算分别为 159/160、765/1200、239/300。对比时应同时记录 `sourceSha256` 和 `bindingId`。前者只覆盖发行源码，后者随机器和选定文件变化。

| 测试文件 | 用例 | 检验内容 |
|---|---:|---|
| `test_bindings.py` | 12 | 18 项策略、六种布局、WinGet 解析目标切换、PATH 诱饵、缺失项、解释器覆盖和过期计划。原地改写、同字节换 FileId、旧指针重放、重绑定与回滚。 |
| `test_launcher.py` | 9 | 实际 pwsh 执行，验证 argv、分隔符、0/1/124/125/93、项目根、哈希入口补读、文件凭据、维护态、Provider 和并发租约。 |
| `test_wave2_recovery.py` | 6 | 模拟 Host 双根，验证正逆顺序、归档隔离、共享目录和环境哨兵。真实进程在绑定、短入口、指针、归属和清理阶段调用 `os._exit`，重新实例化后 Recover。 |

跨版本用例从本地 Git 历史中的 `2bc984e` 提取 v0.1.1，在独立临时双根上用旧管理器安装、新管理器升级并回滚，再用旧管理器 Verify。复跑完整套件需要本地保有该提交。WinGet 更新用路径解析夹具模拟，未改动实际链接。测试未写入真实部署目录、用户配置或注册表，未调用在线模型。

### 启动对比

`& $py -I -B -S -X utf8 benchmarks/launcher.py` 在临时沙箱发布当前发行，在同一 pwsh 中交替调用哈希入口与 d.ps1。两组均执行默认落盘的 diagnostic，目标为 `python -I -B -S -X utf8 -c pass`。各记录一次首次调用，随后取 10 轮暖样本。时间包含执行、捕获和输出，排除启动外层 pwsh、部署及解析结果。结束后复核归属并清理沙箱。

本次发行 `dad90e314f987f0c432ebf727c62854328c855f89f185262d3862c33de5342c9` 通过 218/218 项，失败、错误、跳过均为 0。报告耗时 643.899 秒。对比两个历史提交的验收清单，156 个原始名称和 Wave 1 的 191 个名称均保留。静态检查、Ruff、mypy、阶段 4 离线回放和 1 / 32 MiB 无写入报告基准均通过。基准共 12 组，32 MiB 密集错误负载识别 131,072 个匹配行、4 个唯一命中。

| 同一 pwsh，单位 ms | Python 哈希入口 | d.ps1 | 两列差值 |
|---|---:|---:|---:|
| 首次调用（短入口先执行） | 280.39 | 435.12 | +154.73 |
| 10 轮暖样本中位数 | 337.95 | 355.25 | +17.30 |

逐轮配对差值的中位数为 +24.20 ms。暖样本两种口径均在 25 ms 设计目标内。首次调用包含 PowerShell 首次加载开销，单组首样本超出该目标。这是本机一次观测，未测试重启机器或清空系统文件缓存后的性能。

## 两轮加固后的历史基线

原 136 个测试和新增 15 个测试一起运行。静态编号共 136 个，另有 15 个未编号回归。静态扫描跳过工作区运行目录和 Ruff、mypy 工具缓存，继续检查全部受检源码、配置、脚本、报告与文档。测试期间固定发行源码，避免旧计划因版本变动失效。

事务状态和中断处置见[受管事务](transactions.md)。子进程测试在文件已发布而完成位尚未落盘时退出，恢复通过重新构造的管理对象读取磁盘证据。跨根仅在工作区模拟。HumanUtf8 测试拦截 Start-Process，核对可执行文件和解码后的初始化脚本，不打开交互窗口。

当时的宿主快检使用 `Doctor.ps1 -Quick`。mode 为 static 时不运行工具探针。完整模式额外标注 activeProbes，版本和编码探针分别报告退出、超时和错误，单项超时 12 秒。默认将 Python、pwsh、cmd、Git、Node、rg 及 Antigravity App 和 agy CLI 视为核心能力。核心缺失、核心版本检查失败或安装完整性失败为 FAIL；权限或探测错误导致无法判断为 UNKNOWN；可选工具缺失、编码实验异常或环境差异为 WARN；无异常为 PASS。FAIL 与 UNKNOWN 返回非零码。静态可用性不等同于实际 App 启动或 CLI 会话验证。

当时只读宿主预演使用 `Plan.ps1 -HostPlan`。验收前后核对配置树相对位置、文件身份、属性、大小、修改时间和普通文件内容摘要，以及 AgyWin 是否存在。验收不执行真实宿主变更操作。

2026-12-29 两次完整回归均为 151/151，错误、失败和跳过均为 0。最终报告耗时 164.966 秒，发行摘要与只读预演一致。静态矩阵、隔离 Ruff、核心包 mypy 通过。宿主快检退出码 0，状态 WARN，唯一告警为继承环境和持久化设置的差异，未发现缺失工具。宿主只读 Plan 返回 EMPTY。

整个开发时段的首尾配置树摘要有差异。首次全量回归开始前，`remote_plugin_sync_state.json` 和父目录的修改时间为当地 04:18:05，现有日志无法确认写入进程。随后另取逐项快照并重跑全部门禁，复验前后 356 个条目的文件身份、属性、大小、修改时间及普通文件内容摘要均一致。受管规则、技能和 AgyWin 目录均未出现。零差异结论仅覆盖该复验窗口。

## 基准

批次 1 使用相同的 32 MiB log 和 varied，前后各一轮，保留 6 条已知根因。见[加固前](../benchmarks/reports/runtime-before.json)及[加固后](../benchmarks/reports/runtime-after.json)。加固前仅在内存将 varied 的固定大小改成与 log 相同。复测加 `--no-write` 保留历史报告。

v0.1.1 短基准使用下方最终验收命令，发行指纹为 `2b4a607fb264b72687a0063b6f55c8911241ba27e03fa67bf8b2fed7b03a8c51`。以下数值按禁存证、默认存证排列。三次暖启动中位数为 raw 235.303 / 305.006 ms、diagnostic 222.482 / 314.774 ms。

| 32 MiB 负载 | 吞吐 MiB/s | 核验 |
|---|---:|---|
| log | 101.91 / 60.74 | 6/6 根因 |
| varied | 88.04 / 60.35 | 6/6 根因 |
| long_line | 42.32 / 31.73 | 行末根因命中 |
| many_errors | 12.72 / 11.85 | 131,072 行命中，4 个不同错误 |

另以 v0.1.0 和 v0.1.1 的同层临时副本、相同夹具交替测量 6 轮，每轮使用独立运行区。32 MiB log 端到端耗时中位数从 381.51 / 574.39 ms 降至 329.50 / 520.47 ms，varied 从 630.58 / 832.12 ms 降至 395.48 / 543.64 ms。历史报告与本轮的目录深度、运行区已有记录数和系统负载可能不同。

[初版微基准](../benchmarks/reports/micro.json) 与 [配额优化前记录](../benchmarks/reports/before-quota.json) 可直接对照。固定种子为 20261229。每个启动入口交错采样，首次单独记录，暖样本使用中位数和最近秩 P95。首次执行不代表操作系统清空磁盘缓存后的冷启动。

- Python 为无操作解释器。agywin_help 为命令解析路径。raw_no_store、raw_default、diagnostic_no_store、diagnostic_default 都启动无操作 Python 子进程。default 计入默认存证成本。报告保留 run_no_store 和 run_default 作为两个 raw 指标的别名。
- log 负载含重复的中文编译进度，varied 负载逐行更换任务标识。各插入六个已知 root 标识，分别覆盖 Python、Rust、TypeScript、Go、.NET 和 Java。刻意退出 1，用来验证失败透传。
- long_line 在单个超长行末尾插入根因。many_errors 以 256 字节一行循环输出四种错误，核对 matchedLines 与 uniqueMatches。两项均取指定最大规模且上限 32 MiB。--no-write 输出当前 sourceSha256 和测量值，不写报告。
- 吞吐按原始 MiB 除以端到端秒数，含生成器和进程启动。每个大小与存储组合运行一次。峰值来自 GetProcessMemoryInfo 的 PeakWorkingSetSize，只统计 agywin 进程。压缩率为 1 减去完整预览 JSON 字节与输入字节之比。输入为合成夹具，结果不代表真实项目或模型计费。
- 运行历史清理在启动时复核。旧版在每个 MiB 写入前扫描所有记录，当前版通过锁内计数和临界容量复核减少目录访问。新版本还增加了流哈希，跨版本对比包含这些差异。

## 阶段 4 与文案收敛

v0.1.1 的离线校验要求完整配对顺序，GbkPipe 两端各执行一次，集成文件按试验前摘要复核。入口的发现、命令尝试和完成执行分开统计，控制题误读 Skill 或误调用辅助程序均计入误触发，每题最多记一次。`agy_eval.py check` 和 `report` 从保存的报告核查或生成标准输出，不创建沙箱、不采集宿主快照。需要额外配置的在线探针只接受显式隔离夹具。

[50 次真实调用与 A01–A12](stage4-eval.md)及[原始证据](../benchmarks/reports/stage4-eval.json)保留原文案和版本分段。B0/B1/B2/B3/B5 合计 48/50，专项 40/40。普通检索 8/10，两个超时都省略了 `rg` 的搜索路径。管道保持打开时加 `.` 可消除该等待。B2/B3/B5 专项自然读取 0/24，控制误触发 0/6。显式 A04 成功。阶段 4.5 将显式路径与单次长日志执行前查诊断写入规则和 Skill，保留 `/agy-windows` 入口。本轮仅离线回放，未测量新文案的采用率或成功率。

| 按 audit.py 估算 | 字节 | Token | 预算 |
|---|---:|---:|---:|
| 常驻规则 | 410 | 159 | 160 |
| Skill 模板 | 2,047 | 765 | 1,200 |
| 当前宿主路径渲染的 Skill | 2,171 | 806 | 1,200 |
| 常驻发现 | — | 239 | 300 |

## 阶段 5 实测边界

- `tests/test_host.py` 只在测试进程中替换物理根，命令行没有测试路径开关。运行真实 Host 引擎，在临时 LocalAppData 和 Profile 之间走完 Plan、Apply、Upgrade、Rollback、Recover、Uninstall。升级归属切换后、卸载 Skill 删除后分别调用 `os._exit(78)`，重新实例化后恢复到原发行，再次恢复为 NoChange。
- 临时发行入口在两个中文带空格目录执行 inspect、read、run、show、doctor。另在示例项目实际执行渲染后的 Skill 代码块，构建仅执行一次。核对 ID、原始输出、项目间拒读、跨版本补读、状态区位置、日志 Junction 拒绝、发行文件摘要与身份及 Verify。六份非受管哨兵核对字节、身份、安全描述符和修改时间。共享父目录禁止枚举，清理仅尝试删除本次创建且身份匹配的空目录。
- `-HostTarget` 只读门禁限定为目标根、共享父目录的元数据和受管位置，未枚举共享配置树。命令行脚本写参数用只回显 argv 的隔离副本测试，真实事务写操作全部在临时目录中完成。未对真实宿主安装、回滚或卸载。跨卷、断电、实际 App 热加载以及在线 MCP 仍需单独验证。
- [宿主只读快照](../benchmarks/reports/stage5-readonly.json)记录了 2026-12-29 14:14:26–14:14:28 UTC 的独立复验。Plan 为 EMPTY，Doctor 为 PASS，Verify 为 Empty。配置根、rules 和 skills 的卷、身份、属性、大小和修改时间均一致，受管规则、专属 Skill 和 AgyWin 目录均不存在。开发期首次观察到的 config 父目录修改时间为 13:59:34 UTC，复验时为 14:10:44 UTC。无法识别写入者，不将复验结果扩大到整个开发窗口或其他文件。
- v0.1.0 阶段 5 记录为 156/156 通过，耗时 248.89 秒，失败、错误和跳过均为 0。原有 151 个用例名称逐一保留，另增宿主适配器 5 项。Ruff 通过，mypy 核对 13 个模块，阶段 4 离线回放 8/8。发行指纹 `041b758f55f57aa4dd78ef86df076edd3d12d18763ef1f1f467e65c1a5a1aadb`。交接文件由静态检查限制为 12,000 字节和 180 行，沿用 UTF-8 无 BOM、LF、末尾换行。

## 最终验收命令

在项目根执行。Ruff、mypy 为本机已有的可选开发工具。mypy 只检查核心包，在隔离参数下显式加载已有工具路径，不写类型缓存。管理脚本的 Plan、Apply、Verify、Doctor、Rollback、Recover、Uninstall 实调由套件在沙箱内完成。

```powershell
& 'E:\c6_python\python.exe' -I -B -S -X utf8 tests/static.py
& 'E:\ANACONDA\Scripts\ruff.exe' check --isolated --no-cache --no-respect-gitignore --target-version py314 --output-format concise agywin.py src management benchmarks tests
& 'E:\ANACONDA\python.exe' -B -I -S -X utf8 -c "import sys,runpy;sys.path.append(r'E:\ANACONDA\Lib\site-packages');runpy.run_module('mypy',run_name='__main__')" --no-incremental --cache-dir=nul --config-file= --python-version 3.14 --no-site-packages --check-untyped-defs --show-error-codes src/agywin
& 'E:\c6_python\python.exe' -I -B -S -X utf8 tests/suite.py --report
& 'E:\c6_python\python.exe' -I -B -S -X utf8 benchmarks/stage4_verify.py
& 'E:\c6_python\python.exe' -I -B -S -X utf8 benchmarks/bench.py --samples 3 --mib 1 32 --no-write
```

以下为按需运行的基准命令，未计入本轮门禁。

```powershell
& 'E:\c6_python\python.exe' -I -B -S -X utf8 benchmarks/baseline.py --probe-help
& 'E:\c6_python\python.exe' -I -B -S -X utf8 benchmarks/bench.py --samples 30 --mib 1 100 1024 --no-write
```
