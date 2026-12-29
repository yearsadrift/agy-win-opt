# 仅供人类手动启动一个独立窗口。不得在 Agent 进程内改共享控制台。
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$init = @'
if (-not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected) {
    try {
        $utf8 = [Text.UTF8Encoding]::new($false)
        [Console]::InputEncoding = $utf8
        [Console]::OutputEncoding = $utf8
        $global:OutputEncoding = $utf8
    } catch { Write-Warning $_.Exception.Message }
}
'@
$code = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($init))
$programs = if ($env:ProgramW6432) { $env:ProgramW6432 } else { $env:ProgramFiles }
$pwsh = Join-Path $programs 'PowerShell\7\pwsh.exe'
if (-not [IO.File]::Exists($pwsh)) {
    $pwsh = (Get-Command pwsh.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
}
Start-Process -FilePath $pwsh -ArgumentList @('-NoLogo','-NoProfile','-NoExit','-EncodedCommand',$code) -WindowStyle Normal
