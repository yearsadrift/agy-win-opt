"""兼容直接调用部署与日志管理命令，解析与退出码由 admin.py 统一处理。"""

from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("admin.py")), run_name="__main__")
