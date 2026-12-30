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
    }
    $check = 'import sys;f=sys.flags;print(int(sys.version_info[:2]==(3,14) and f.isolated and f.dont_write_bytecode and f.no_site and f.utf8_mode))'
    foreach ($file in $candidates) {
        if ($file -notmatch '\A[a-zA-Z]:[\\/][^:]+\.exe\z' -or
            $file -match '[\\/]WindowsApps[\\/]' -or -not [IO.File]::Exists($file)) { continue }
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

function Get-AgyBoundPython {
    param([string]$Root, [string]$Control = [IO.Path]::Combine($Root,'control'))
    try {
        $pointer = [IO.Path]::Combine($Root, 'active.json')
        if (![IO.File]::Exists($pointer)) { return }
        $active = [IO.File]::ReadAllText($pointer) | ConvertFrom-Json
        if ($active.binding -isnot [string] -or $active.release -isnot [string] -or
            $active.binding -cnotmatch '\A[a-f0-9]{64}\z' -or
            $active.release -cnotmatch '\A[a-f0-9]{64}\z') { return }
        $receipt = [IO.Path]::Combine($Control, 'ownership.json')
        $file = [IO.Path]::Combine($Root, 'bindings', $active.binding + '.json')
        foreach ($path in $Root, $pointer, $Control, $receipt, [IO.Path]::GetDirectoryName($file), $file) {
            if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) { return }
        }
        $owner = [IO.File]::ReadAllText($receipt) | ConvertFrom-Json
        if ($owner.release -cne $active.release -or $owner.binding -cne $active.binding) { return }
        $bytes = [IO.File]::ReadAllBytes($file)
        $hash = [Security.Cryptography.SHA256]::Create()
        try {
            if ([BitConverter]::ToString($hash.ComputeHash($bytes)).Replace('-','') -ne $active.binding) { return }
            $row = ([Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json).tools.python
            $exe = $row.resolvedPath
            if ($exe -isnot [string] -or $exe -notmatch '\A[a-z]:\\[^:]+\.exe\z' -or
                [IO.Path]::GetFullPath($exe) -cne $exe -or
                [IO.File]::GetAttributes($exe) -band [IO.FileAttributes]::ReparsePoint) { return }
            $stream = [IO.File]::OpenRead($exe)
            try {
                if ([BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-','') -eq $row.sha256) {
                    return $exe
                }
                throw 'TOOL_DRIFT: python. Specify -PythonExe.'
            } finally { $stream.Dispose() }
        } finally { $hash.Dispose() }
    } catch {
        if ($_.Exception.Message -like 'TOOL_DRIFT*') { throw }
        return
    }
}

function Invoke-AgyAdmin {
    param([string]$PythonExe, [string[]]$Items)
    $ErrorActionPreference = 'Stop'
    $PSNativeCommandUseErrorActionPreference = $false
    try {
        if (!$PythonExe -and $Items.Count -ge 2 -and $Items[1] -ceq '--host') {
            $local = [Environment]::GetFolderPath('LocalApplicationData','DoNotVerify')
            if (!$local) { throw 'Unable to locate LocalAppData. Specify -PythonExe.' }
            $PythonExe = Get-AgyBoundPython ([IO.Path]::Combine($local,'AgyWin'))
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
