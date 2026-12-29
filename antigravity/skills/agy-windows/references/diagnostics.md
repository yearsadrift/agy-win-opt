# 长日志和存证

沿用 Skill 中的 `$aw`。构建使用 `run --mode diagnostic --timeout 600 -- 程序 参数`。静默编译保持 `--idle 0`，中段直连 stdout 不参与静默计时。已知双流编码可分别指定 `--encoding gbk --stderr-encoding utf-8`。

先 `show ID --meta`，再 `show ID --stderr --errors`、`show ID --stream stderr1 --tail 20` 或 `show ID --encoding utf-8 --lines 20:60`。并发时保留明确 ID。首错见各流 firstError，issueOffset 从零起按原始字节计。physicalLines 按 LF 和末尾残行计，frames 还拆裸 CR。matchedLines 按命中的物理行计，uniqueMatches 按展示片段去重，上限 4096。

结合 stages、timeout、terminationConfirmed、delivery 和 capture 判读。对比 streams 中 received 与 stored 的字节数和 SHA-256。部分捕获只核验已存前缀，补读返回 125。发现漂移停止使用。interrupted 且 uncommitted 表示缺少已提交证据。原始文件默认明文，普通脱敏可能遗漏。--sensitive 禁存盘，--redact-strict 同时隐藏正文。
