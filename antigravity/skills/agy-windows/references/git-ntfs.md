# Git 与 NTFS

普通状态查询可在目标工作根直接使用原生  `git --no-pager --no-optional-locks status --porcelain=v2 -z`，用 raw 和字节消费者按 NUL 解析。重命名或复制有第二个路径字段，不能按空格或换行切分。差异用 `git --no-pager --literal-pathspecs diff --no-color --no-ext-diff --no-textconv -- 路径`。检查 `git ls-files --eol -- 路径` 和 `git check-attr -a -- 路径`，保留未提交内容、delta、autocrlf 和全局配置。

需要结构化状态时用 `git-status`，查看 staged、unstaged、untracked、conflicted。它和 `verify-change --head` 需独立 Git 工作根，`guard_tree` 先遍历工作树及 Git 元数据，遇重解析点即拒绝。普通文件快照和补丁预检按目标路径核验。

`patch --check changes.diff` 只在内存模拟统一差异，核对上下文、编码、BOM 与换行。`verify-change --head 文件` 按固定 HEAD 的普通文件比对摘要与契约，大小写须唯一，范围外改动也会报告。无 Git 时先将 `verify-change 文件` 的成功 JSON 保存到项目内，再用 `verify-change --baseline before.json 文件` 核对。

先限定目录和文件类型，再调整忽略规则。留意大小写冲突、保留名、尾点空格、ADS、长路径及工具各自限制。项目入口拒绝 UNC、映射网络卷、逐目录大小写敏感、重解析点和硬链接。不要通过别名或自动跟随链接扩大授权范围。
