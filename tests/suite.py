"""标准库验收入口，所有测试均使用工作区内唯一临时目录。"""

import datetime
import json
import sys
import time
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests"), str(ROOT / "benchmarks")]
def test_ids(group):
    if isinstance(group, unittest.TestSuite):
        for inner in group:
            yield from test_ids(inner)
    else:
        yield group.id()


if __name__ == "__main__":
    from agywin.common import atomic, checked, digest
    from agywin.manage import fingerprint, inventory

    started = time.monotonic()
    program = unittest.defaultTestLoader.discover(str(ROOT / "tests"), "test_*.py")
    cases = sorted(test_ids(program))
    result = unittest.TextTestRunner(verbosity=2).run(program)
    if "--report" in sys.argv:
        dest = checked(ROOT / "benchmarks/reports/acceptance.json")
        report = dict(
            utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            durationSec=round(time.monotonic() - started, 3),
            sourceSha256=fingerprint(inventory()),
            tests=result.testsRun,
            errors=[case.id() for case, _ in result.errors],
            failures=[case.id() for case, _ in result.failures],
            skipped=[case.id() for case, _ in result.skipped],
            cases=cases,
        )
        atomic(
            dest,
            (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode(),
            digest(dest) if dest.exists() else None,
        )
    sys.exit(not result.wasSuccessful())
