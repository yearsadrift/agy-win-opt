---
name: agy-windows
description: 在 Windows 排查乱码、原生传参、长日志和大数据任务，或处理 Git 与 WSL 边界。普通查找和小改动直接使用原生工具。
---

# Windows 专项操作

先确认工作根、授权范围与目标工具。已知文件直接读。`rg` 搜内容时显式给文件或 `.`（管道输入除外）。只读当前问题对应的一份参考。

预期构建或测试日志很长且只能执行一次时，执行前先看下方诊断示例。可手动输入 `/agy-windows`。

| 现象 | 操作 |
|---|---|
| 解码错误、中文损坏、换行变化 | [编码](references/encoding.md) |
| 参数、退出码、挂起 | [原生执行](references/native-execution.md) |
| 构建失败或输出被截断 | [诊断](references/diagnostics.md) |
| JSON、CSV、二进制或大表 | [数据](references/structured-data.md) |
| Git 路径、慢扫描 | [Git](references/git-ntfs.md) |
| Linux 专属任务 | [WSL](references/wsl.md) |

## 跨项目调用

用安装入口的绝对路径，`--workspace` 放在子命令前。先选一种模式，勿在 argv 中传秘密。

- 普通日志用 `run --mode diagnostic -- 程序 参数`，原文落盘，可补读。
- 敏感日志需定位首错时用 `run --mode diagnostic --sensitive -- 程序 参数`，禁存盘，保留启发式脱敏预览、首错和诊断，可能漏遮，不可补读。
- 正文不可展示时用 `run --redact-strict -- 程序 参数`，禁存盘且隐藏正文，不可补读。

下例在已获授权的当前项目中执行一次普通构建，按任务替换 `python build.py`。

```powershell
$py = '@PYTHON_EXE@'
$aw = @('-I','-B','-S','-X','utf8','@AGYWIN_ENTRY@',
        '--workspace',(Get-Location).ProviderPath)
# 单独检查文件时用 & $py @aw inspect -- '.\输入[1].txt'
$json = & $py @aw run --mode diagnostic -- python build.py
$rc = $LASTEXITCODE
$r = $json | ConvertFrom-Json
$json
```

工作根约束项目文件、管道清单、cwd 和 stdin。裸工具、桥接与配置来自安装目录。补读沿用同一项目和区域。子进程仍按自身权限访问文件，只执行获准命令，默认 stdin 为 EOF。

先核对 `$rc` 和首次 JSON 的 `stages`、`terminationConfirmed`、`delivery`、`capture`，再读 `views` 各流的 `rootCause`、`firstDiagnostic`、`firstError`。信息不足且有存证时才用 `& $py @aw show $r.id --diagnostics`，按流和诊断序号取上下文，如 `& $py @aw show $r.id --stderr --around-error 1 --context 6 --safe`。不要为补日志重跑有副作用的操作。
