# WSL 边界

NTFS 工程优先 Windows 原生。Linux 专属任务先用 `wsl.exe --list --verbose` 核对授权发行版和状态。启动已停止的发行版有副作用。获准后显式给出发行版、Linux 工作目录和 argv，例如 `wsl.exe -d Debian-13 --cd /home/user/project --exec git status --short`，路径替换为获准目录。批量执行并限制回显，立即保存退出码。

不要把 WSL UNC 路径作为 --workspace。确需跨域时在目标发行版用 wslpath 核实挂载映射，避免推测盘符、拼接 shell 字符串或混淆 Windows 和 Linux 引号。Linux 大量小文件构建优先 Linux 文件系统。同一工作树固定 Git 所属域，核对权限、符号链接和行尾。两端分开虚拟环境、node_modules 与构建产物。停止 Windows 客户端后另核实 Linux 任务状态。
