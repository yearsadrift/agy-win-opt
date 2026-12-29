# 本机基线

采样日期为 2026-12-29。前次交互控制台、注册表与首次启动对照保留在本页。工作区复核结果见 [baseline.json](../benchmarks/reports/baseline.json)。报告中的时间为 UTC。

## 宿主

| 项 | 观测 |
|---|---|
| Windows | 11 专业版 26H2，10.0.26300.9818，x64 |
| 硬件 | i5-11400H，12 逻辑处理器，约 15.74 GiB 可见内存 |
| 文件系统 | D 盘 NTFS，LongPathsEnabled=1 |
| 语言 | 用户 en-US，UI zh-CN，系统语言 0804 |
| NLS | HKLM ACP 和 OEMCP 均为 936，Win32 ACP=936 |
| PowerShell | 7.6.11，参数模式 Windows，四个常规 Profile 在前次勘察均不存在 |
| Python | E:\c6_python\python.exe 3.14.7，另有 Anaconda 与 WindowsApps |
| 其他 | Node 24.22.3，Git 2.55.0.windows.5，uv 0.12.23，.NET 8/10 Runtime |
| WSL2 | 前次 Debian-13 与 Cua 专用发行版均为 Stopped。本轮未启动发行版 |

## 注册表、进程与实际子进程

系统和用户 PATH 分别为 15 和 32 项。继承环境有 51 项，去除调用链注入后的基础 PATH 有 47 项。仅检查白名单变量。当前进程继承 LANG、LC_ALL、LC_CTYPE、TERM、NO_COLOR、PAGER、GIT_PAGER，持久层及清洁探针均无这些设置。干净子进程参数由核心 Windows 变量与持久值构造，不模拟一次完整桌面登录。

当前父链先解析私有 rg，干净环境先解析 WinGet Links。命令解析表按 PATH 位置报告候选文件。Alias、函数和脚本作用域仍需在实际 Shell 判断。原生执行器对裸命令使用固定映射。Git 内建 pager 查询在继承环境返回 cat，前次干净 PTY 返回 delta。用户 Git 的 autocrlf=input、longpaths=true、symlinks=true 保持不动。

## 编码证据

| 通道 | PowerShell 输入、输出、$OutputEncoding | Python 默认 | 备注 |
|---|---|---|---|
| 交互 PTY，前次实测 | 936、65001、65001 | 控制台 UTF-8 | emoji 可显示 |
| 有控制台的标准管道 | 936、65001、65001 | gbk | Python 输出 emoji 失败 |
| CREATE_NO_WINDOW | 936、936、65001 | gbk | PowerShell 默认输出把 emoji 写为问号 |
| DETACHED_PROCESS | 此宿主探针无输出，要求 17 实际为 0 | gbk | Doctor 报 WARN |

Node、Git 的受测输出为 UTF-8，Python 加 -I -X utf8 后三个管道模式均成功。此结果只适用于受测程序和参数。Doctor 报告里的非 ASCII 转义按原始字节呈现。外部执行器使用挂起创建的无窗口子进程和独立管道。

## Antigravity

- App 文件版本 2.43.1。CLI 通过真实 --version 核实 1.6.4，语言服务器日志同为 1.6.4。
- 真实 --help 返回 0。帮助文本由 stderr 提供，stdout 为 0 字节。参数列表见 isolatedHelp。使用工作区临时用户目录和仅该子进程可见的环境块，未调用模型。探测前后共享 config、hooks、MCP 和 CLI settings 四份文件的 SHA-256 与修改时间一致。
- 共享目录有 8 个 Skill、0 条模块规则、2 个插件目录和 2 个 MCP 条目。共享 hooks 文件为空，既有 CLI 日志仍有从两个文件加载两个命名 Hook 的证据。
- 本地二进制字符串仅作为静态线索。前次配置调查和本次帮助探针都不能证明真实任务中的自动触发、执行开销或 Token 消耗。本轮未打开 App 会话、写入共享目录或启动 headless 任务。

## 复核路径

`management/Doctor.ps1` 和 `agywin.py doctor` 调用相同实现。--quick 或 -Quick 跳过扩展探针。完整 Doctor 使用固定版本参数与内存测试查询，不启动 agy。额外的版本和帮助核查由 benchmarks/baseline.py --probe-help 显式触发。基础值可能随父进程变化，固定版本或映射失效时先查看报告。
