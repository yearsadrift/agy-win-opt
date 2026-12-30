# 仅在独立子进程初始化。用调用状态区分脚本 exit 与历史原生命令退出码。
$AgyWinDiagnostic = $args[0] -eq 'diagnostic'
$AgyWinScriptFile = $args[1]
$args = @($args | Select-Object -Skip 2)
function Write-AgyWinRecord($record) {
    if (-not $AgyWinDiagnostic -or $record.FullyQualifiedErrorId -in 'NativeCommandError', 'NativeCommandErrorMessage') {
        [Console]::Error.WriteLine($record.ToString())
        return
    }
    [Console]::Error.WriteLine("ErrorRecord: $record")
    [Console]::Error.WriteLine("CategoryInfo: $($record.CategoryInfo.Category)")
    [Console]::Error.WriteLine("FullyQualifiedErrorId: $($record.FullyQualifiedErrorId)")
    if ($record.ScriptStackTrace) {
        [Console]::Error.WriteLine($record.ScriptStackTrace)
    }
}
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
            Write-AgyWinRecord $_
        } else {
            Write-Output -NoEnumerate -InputObject $_
        }
    }
    $ok = $?
    if (-not $ok -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($reported -or -not $ok) { exit 1 }
} catch {
    Write-AgyWinRecord $_
    exit 1
}
exit 0
