# 仅在独立子进程初始化。用调用状态区分脚本 exit 与历史原生命令退出码。
$AgyWinScriptFile = $args[0]
$args = @($args | Select-Object -Skip 1)
$utf8 = [Text.UTF8Encoding]::new($false)
$OutputEncoding = $utf8
try { [Console]::InputEncoding = $utf8 } catch { }
try {
    [Console]::OutputEncoding = $utf8
} catch {
    $writer = [IO.StreamWriter]::new([Console]::OpenStandardOutput(), $utf8)
    $writer.AutoFlush = $true
    [Console]::SetOut($writer)
    $errWriter = [IO.StreamWriter]::new([Console]::OpenStandardError(), $utf8)
    $errWriter.AutoFlush = $true
    [Console]::SetError($errWriter)
}
$global:LASTEXITCODE = 0
$reported = $false
try {
    & $AgyWinScriptFile @args 2>&1 | ForEach-Object {
        if ($_ -is [Management.Automation.ErrorRecord]) {
            if ($_.FullyQualifiedErrorId -notin 'NativeCommandError', 'NativeCommandErrorMessage') {
                $reported = $true
            }
            [Console]::Error.WriteLine($_.ToString())
        } else {
            Write-Output -NoEnumerate -InputObject $_
        }
    }
    $ok = $?
    if (-not $ok -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($reported -or -not $ok) { exit 1 }
} catch {
    [Console]::Error.WriteLine($_.ToString())
    exit 1
}
exit 0
