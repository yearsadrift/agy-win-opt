# 原生执行与退出码

沿用安装入口和项目根，使用 `run --cwd 子目录 --stdin 数据文件 -- 程序 参数`。参数数组逐项传递，原生命令自行解析选项。PowerShell 路径用 -LiteralPath。区分 npm.ps1 与 npm.cmd。批处理经 cmd 二次解析，% ! & 等动态内容用 stdin 或直接 exe。桥接脚本保留显式非零 exit，终止错误及未处理的错误流返回 1，已处理的原生命令旧码不决定脚本结果。脚本若要求传递原生命令失败，须及时检查并显式 exit。

`run --mode diagnostic --pipeline 文件` 接收 1–16 段 argv 数组。文件上限 256 KiB，也可用 `--pipeline-json` 传内联 UTF-8 JSON（最多 16 KiB），两者与 `-- 程序 参数` 三选一。中间 stdout 直连，末段为 `stdout`、`stderr`，前段错误流依次为 `stderr1`、`stderr2` 等。可重复指定 `--stream-encoding stderr1=gb18030 --stream-encoding stdout=utf-8`，流级设置优先于 `--stderr-encoding` 和 `--encoding`。

全部挂起创建后从下游恢复，逐段查看 created、resumed、exited。failedStage 从零计数。疑似下游提前断管仍需核实上游错误。超时 124，执行器故障 125，同时看状态与 sideEffectsUncertain。

rg 1 表示无匹配，git diff --exit-code 或 --no-index 的 1 表示差异。pytest 5 无测试，6 超过警告上限。Robocopy 查看 bitmask，0–7 可有复制、额外文件或不匹配，8 及以上失败。立即保存 $LASTEXITCODE，不用 $? 推断整条管道。
