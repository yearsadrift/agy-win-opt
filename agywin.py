"""从受管源码启动，支持 Python -I -B -S -X utf8。"""

import sys
import os

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "src"))
from agywin.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
