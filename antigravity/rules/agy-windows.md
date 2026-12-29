---
trigger: always_on
description: Windows 命令与编码
---
优先原生工具。路径用 `-LiteralPath`，参数分传，保留原编码与换行。已知文件直接读，`rg` 搜内容时显式给文件或 `.`（管道输入除外）。预期构建或测试日志很长且只能跑一次，执行前查 `agy-windows` 诊断示例。核对退出码，输出不全先补读，勿重跑副作用命令。
