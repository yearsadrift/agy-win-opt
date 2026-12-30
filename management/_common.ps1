# Windows PowerShell 5.1 和 pwsh 共用。脚本的执行偏好仅在函数内生效。
function Resolve-AgyPython {
    param([string]$PythonExe)
    $ErrorActionPreference = 'Stop'
    $PSNativeCommandUseErrorActionPreference = $false
    $candidates = if ($PythonExe) {
        if ($PythonExe -notmatch '^[a-zA-Z]:[\\/]') { throw 'PythonExe must be an absolute local path' }
        $PythonExe
    } else {
        foreach ($hive in 'HKCU:', 'HKLM:') {
            $key = "$hive\Software\Python\PythonCore\3.14\InstallPath"
            $exe = Get-ItemPropertyValue -LiteralPath $key -Name ExecutablePath -ErrorAction SilentlyContinue
            if ($exe) { $exe }
        }
        foreach ($dir in ($env:PATH -split ';')) {
            if ($dir -match '^[a-zA-Z]:[\\/]' -and $dir -notmatch '[\\/]WindowsApps[\\/]?$') {
                [IO.Path]::Combine($dir, 'python.exe')
            }
        }
    }
    $check = 'import sys;f=sys.flags;print(int(sys.version_info[:2]==(3,14) and f.isolated and f.dont_write_bytecode and f.no_site and f.utf8_mode))'
    foreach ($file in $candidates) {
        if ($file -notmatch '^[a-zA-Z]:[\\/].+\.exe$' -or -not [IO.File]::Exists($file)) { continue }
        try {
            $answer = & $file -I -B -S -X utf8 -c $check 2>$null
            $code = $LASTEXITCODE
            if ($code -eq 0 -and "$answer" -ceq '1') { return [IO.Path]::GetFullPath($file) }
        } catch {
            if ($PythonExe) { throw }
        }
    }
    throw 'Python 3.14 with -I -B -S -X utf8 required. Specify -PythonExe.'
}

function Invoke-AgyAdmin {
    param([string]$PythonExe, [string[]]$Items)
    $ErrorActionPreference = 'Stop'
    $PSNativeCommandUseErrorActionPreference = $false
    try {
        if (-not $PythonExe -and ($Items -contains '--host' -or $Items[0] -eq 'Doctor')) {
            # Doctor 和宿主模式只从仓库固定策略选择，不查询 PATH 或注册表。
            $policy = Join-Path $PSScriptRoot '../config/tool-policy.json'
            $PythonExe = (Get-Content -LiteralPath $policy -Raw -Encoding UTF8 | ConvertFrom-Json).python
            if (-not $PythonExe) { throw 'Missing pinned Python. Specify -PythonExe.' }
        }
        $exe = Resolve-AgyPython -PythonExe $PythonExe
        & $exe -I -B -S -X utf8 (Join-Path $PSScriptRoot 'admin.py') @Items
        $code = $LASTEXITCODE
    } catch {
        [ordered]@{status='FAIL';message=$_.Exception.Message} | ConvertTo-Json -Compress
        $code = 1
    }
    exit $code
}
