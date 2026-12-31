# 长日志和存证

沿用 Skill 的 `& $py @aw` 和同一项目。副作用命令只执行一次，立即保存 `$LASTEXITCODE` 和首次 JSON。静默构建保持 `--idle 0`，中段直连 stdout 不参与静默计时。

- 普通日志用 `run --mode diagnostic --timeout 600 -- 程序 参数`。默认存原文，敏感任务勿用短入口。
- 需要脱敏首错时用 `run --mode diagnostic --sensitive -- 程序 参数`。预览与结构化诊断启发式脱敏，可能漏遮。正文不可展示时用 `run --redact-strict -- 程序 参数`。两者均禁存盘，`capture=disabled`，不可补读。不要在 argv 传秘密。

先看 `stages`、`timeout`、`terminationConfirmed`、`delivery`、`capture`，再看 `views` 各流。`rootCause` 是推断根因，`firstDiagnostic` 是首条结构化事件，`firstError` 是首个命中片段，可能只是回溯标题。`issueOffset` 为零基字节偏移。`physicalLines` 按 LF 及末尾残行计，`frames` 还拆裸 CR。

信息不足且有存证才补读，固定 ID，避免并发时误读。

1. `show ID --diagnostics` 查各流保留的事件列表。已知编码可用 `show ID --stderr --diagnostics --encoding gbk`。
2. `show ID --stderr --around-error 1 --context 6 --safe` 取该流第 1 条诊断前后各 6 个物理行。按实际流调整，默认 stdout。需要时沿用同一编码。
3. 超长行用 `show ID --bytes 0:128 --safe` 限定原始字节半开区间，注意多字节边界。`--safe` 从流首推进脱敏状态，`--raw` 输出原文，二者互斥。

核验存证用 `show ID --meta`。schema 3 每流完整捕获时核对 `receivedBytes == originalBytes`、`receivedSha256 == originalSha256`。`storedBytes`、`storedSha256` 对应落盘物理字节，gzip 下差异正常。部分捕获只能核验已存原始前缀，补读返回 125。漂移时停止使用，`interrupted` 且 `uncommitted` 表示缺少已提交证据。

`runs gc` 默认只预演本项目过期回收。核对 `matches`、`skipped` 和 `releaseBytes`，明确获准后才执行 `runs gc --plan-id 计划ID`。计划失效须重新预演。
