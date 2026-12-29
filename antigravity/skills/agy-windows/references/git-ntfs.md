# Git 与 NTFS

在目标工作根单次使用 `git --no-pager --no-optional-locks status --porcelain=v2 -z`，用 raw 和字节消费者按 NUL 解析。重命名或复制有第二个路径字段，不能按空格或换行切分。差异用 `git --no-pager --literal-pathspecs diff --no-color --no-ext-diff --no-textconv -- 路径`。检查 `git ls-files --eol -- 路径` 和 `git check-attr -a -- 路径`，保留未提交内容、delta、autocrlf 和全局配置。

先限定目录和文件类型，再调整忽略规则。留意大小写冲突、保留名、尾点空格、ADS、长路径及工具各自限制。项目入口拒绝 UNC、映射网络卷、逐目录大小写敏感、重解析点和硬链接。不要通过别名或自动跟随链接扩大授权范围。
