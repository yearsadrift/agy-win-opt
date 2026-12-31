# 编码与字节边界

在同一 `--workspace` 下先 `inspect -- 文件`，查看 sha256、bom、bomAmbiguous、detection、candidates 和 newlines。FF FE 00 00 也可能是 UTF-16LE 后跟 NUL，按源协议指定 `read --encoding utf-16-le -- 文件`。无 BOM 的 unicodeHints 仅供排查。GBK 和 GB18030 都合法时根据来源选定，例如 `read --encoding gb18030 --lines 10:30 -- 文件`。二进制用 `read --raw` 接到字节消费者。

`inspect --path-info -- 路径` 检查路径安全性、UTF-16 长度、通配符、重解析点和文件身份，省略路径默认检查项目根。内容编码、BOM 和换行另用 `inspect -- 文件`。

文本读取输出 UTF-8 并去除识别出的 BOM。修改前核对原始哈希，保留未改字节、原编码、BOM、CRLF、裸 CR 和末尾换行状态。勿切开多字节字符或有意外标记漂移的文件头。混合编码按段核实，不用替换字符掩盖错误。

Python 文本子进程显式加 `-X utf8`。`-I` 忽略环境变量，项目环境仍按项目约定。PowerShell 的 $OutputEncoding 只影响部分发送路径。不要修改系统代码页。
