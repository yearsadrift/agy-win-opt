# 结构化数据和字节管道

用 `run --mode raw --data ndjson --stdin 输入文件 -- 程序 参数`，输入相对工作根。--data 只约束模式，内容校验仍由消费者负责。stdout、stderr 分开，避免 2>&1、PowerShell 对象格式化和文本重编码。raw 不插入 ID，需要追溯时预先传 `--run-id` 加 32 位小写十六进制值，沿用同一项目补读。`raw --no-store` 仍透传原文，须限制流向，敏感预览用 `--mode diagnostic --sensitive`，仅保留启发式脱敏展示。

小 JSON 用 jq，大 CSV、NDJSON 或 Parquet 用 DuckDB 先看 schema、行数、空值和限量样本。标识符按字符串读，长整数避免浮点中转。CSV 的引号字段可跨行，按记录取样。NDJSON 逐行检查解析失败，保留出错行号。XML 关闭外部实体与网络解析。保格式修改限定原始字节区间，检查重复键、注释、精度、引用和换行。
