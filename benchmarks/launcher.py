"""同一 pwsh 会话交替调用安装版短入口与等价诊断命令。仅写临时沙箱。"""

import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from agywin.common import TOOLS, checked  # noqa: E402
from agywin.manage import Sandbox  # noqa: E402


SCRIPT = """
$ErrorActionPreference = 'Stop'
$direct = @('-I','-B','-S','-X','utf8',$entry,'--workspace',(Get-Location).ProviderPath,
            'run','--mode','diagnostic','--')
$target = @('python','-I','-B','-S','-X','utf8','-c','pass')
foreach ($i in 0..10) {
    $row = @{}
    $cases = if ($i % 2) { 'direct','short' } else { 'short','direct' }
    foreach ($case in $cases) {
        $timer = [Diagnostics.Stopwatch]::StartNew()
        $output = if ($case -eq 'short') { & $launcher @target } else { & $python @direct @target }
        $timer.Stop()
        if ($LASTEXITCODE -or ($output | ConvertFrom-Json).capture -ne 'complete') {
            throw "diagnostic failed $output"
        }
        $row[$case] = $timer.Elapsed.TotalMilliseconds
    }
    $row | ConvertTo-Json -Compress
}
"""


def main():
    parent = checked(".sandbox")
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="launcher-", dir=parent) as temp:
        work = Path(temp)
        box = Sandbox(work.name)
        plan = box.prepare()[0]
        box.commit(plan["planId"])
        params = dict(python=sys.executable, launcher=plan["launcher"],
                      entry=box.host / "releases" / plan["release"] / "agywin.py")
        setup = "".join("$" + k + "='" + str(v).replace("'", "''") + "'\n" for k, v in params.items())
        rows = subprocess.check_output(
            [TOOLS["pwsh"], "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", setup + SCRIPT],
            cwd=work, stdin=subprocess.DEVNULL, timeout=120,
        )
        cold, *warm = [json.loads(row) for row in rows.splitlines()]
        if len(warm) != 10 or not box.verify():
            raise ValueError("样本或受管状态无效")
        medians = {k: statistics.median(r[k] for r in warm) for k in ("direct", "short")}
        print(json.dumps(dict(
            sourceSha256=plan["release"], firstMs=cold, warmMs=warm, medianMs=medians,
            deltaMs=medians["short"] - medians["direct"],
            pairedMedianMs=statistics.median(r["short"] - r["direct"] for r in warm),
        )))


if __name__ == "__main__":
    main()
