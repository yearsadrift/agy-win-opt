"""部署与 RunsPlan/RunsPrune 的统一入口，导入和解析错误均输出一条 JSON。"""

import json
from pathlib import Path
import sys


def dispatch(argv):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from agywin.manage import main

    return main(argv)


if __name__ == "__main__":
    try:
        result = dispatch(sys.argv[1:])
        code = int(
            result.get("status", "PASS")
            not in {
                "PASS",
                "WARN",
                "Empty",
                "Applied",
                "Uninstalled",
                "RolledBack",
                "Recovered",
                "NoChange",
            }
        )
        line = json.dumps(result, allow_nan=False)
    except Exception as exc:
        line = json.dumps(
            dict(
                status=getattr(exc, "state", "FAIL"),
                error=type(exc).__name__,
                message=str(exc),
            )
        )
        code = 1
    print(line)
    sys.exit(code)
