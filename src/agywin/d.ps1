# PowerShell 7.4+。保持普通脚本的 $args，所有参数作为独立字符串交给原生进程。
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$PSNativeCommandArgumentPassing = 'Standard'
$lease = $null
$writer = $null
$pythonFile = $null
$entryFile = $null
$code = 125
try {
    $location = Get-Location
    if ($location.Provider.Name -ne 'FileSystem') { throw 'FILESYSTEM_REQUIRED' }
    if (!$args.Count -or !$args[0]) { throw 'MISSING_COMMAND' }

    $lease = [Threading.EventWaitHandle]::new($false, 'ManualReset', '@LEASE@-read')
    if ([Threading.EventWaitHandle]::TryOpenExisting('@LEASE@-write', [ref]$writer) -or
        (Test-Path -LiteralPath '@CONTROL@\pending.json')) { throw 'TRANSACTION_PENDING' }

    function Assert-LocalFilePath([string]$Path) {
        if ($Path -notmatch '\A[a-z]:\\[^:]+\z' -or [IO.Path]::GetFullPath($Path) -cne $Path) {
            throw 'INVALID_PATH'
        }
        while ($Path) {
            if ([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint) {
                throw 'REPARSE_POINT'
            }
            $Path = [IO.Path]::GetDirectoryName($Path)
        }
    }

    $pointer = [IO.Path]::Combine($PSScriptRoot, 'active.json')
    Assert-LocalFilePath $pointer
    $active = [IO.File]::ReadAllText($pointer) | ConvertFrom-Json -AsHashtable
    if ($active.Count -ne 2 -or $active.release -isnot [string] -or $active.binding -isnot [string] -or
        $active.release -cnotmatch '\A[0-9a-f]{64}\z' -or $active.binding -cnotmatch '\A[0-9a-f]{64}\z') {
        throw 'INVALID_POINTER'
    }
    $receipt = '@CONTROL@\ownership.json'
    Assert-LocalFilePath $receipt
    $owner = [IO.File]::ReadAllText($receipt) | ConvertFrom-Json -AsHashtable
    if ($owner.release -cne $active.release -or $owner.binding -cne $active.binding) {
        throw 'TOOL_DRIFT'
    }
    $lock = [IO.Path]::Combine($PSScriptRoot, 'bindings', $active.binding + '.json')
    Assert-LocalFilePath $lock
    $raw = [IO.File]::ReadAllBytes($lock)
    if ([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($raw)) -ne $active.binding) {
        throw 'TOOL_DRIFT'
    }
    $snapshot = [Text.Encoding]::UTF8.GetString($raw) | ConvertFrom-Json -AsHashtable
    $python = $snapshot.tools.python.resolvedPath
    if ($python -isnot [string] -or $python -notmatch '\.exe\z' -or ![IO.File]::Exists($python)) {
        throw 'TOOL_DRIFT'
    }
    Assert-LocalFilePath $python
    $pythonFile = [IO.File]::OpenRead($python)
    if ([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($pythonFile)) -ne $snapshot.tools.python.sha256) {
        throw 'TOOL_DRIFT'
    }
    $entry = [IO.Path]::Combine($PSScriptRoot, 'releases', $active.release, 'agywin.py')
    Assert-LocalFilePath $entry
    $entryFile = [IO.File]::OpenRead($entry)
    $expected = $owner.files['releases/' + $active.release + '/agywin.py']
    if ([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($entryFile)) -ne $expected) {
        throw 'ENTRY_DRIFT'
    }
    $prefix = @('-I','-B','-S','-X','utf8',$entry,'--workspace',$location.ProviderPath,'run','--mode','diagnostic','--')
    # 调用运算符会在脚本收到 $args 前消费第一个裸 --。仅定位该语法标记，
    # 不解释任何参数文本。-File、引号和数组展开原本就保留字面值。
    $forward = [Collections.Generic.List[string]]::new()
    $forward.AddRange([string[]]$args)
    if ($MyInvocation.Statement -match '(?:^|\s)--(?:\s|$)') {
        $ast = [Management.Automation.Language.Parser]::ParseInput($MyInvocation.Statement, [ref]$null, [ref]$null)
        $parts = $ast.EndBlock.Statements[0].PipelineElements[0].CommandElements
        if ($parts.Count -eq $args.Count + 2) {
            for ($i = 1; $i -lt $parts.Count; $i++) {
                if ($parts[$i] -is [Management.Automation.Language.CommandParameterAst] -and
                    $parts[$i].Extent.Text -ceq '--') {
                    $forward.Insert($i-1, '--')
                    break
                }
            }
        }
    }
    & $python @prefix @forward
    $code = $LASTEXITCODE
} catch {
    $message = $_.Exception.Message
    $status = if ($message -eq 'TRANSACTION_PENDING') { 'maintenance' } else { 'error' }
    [ordered]@{status=$status; error=$message; exitCode=125} | ConvertTo-Json -Compress
} finally {
    if ($entryFile) { $entryFile.Dispose() }
    if ($pythonFile) { $pythonFile.Dispose() }
    if ($writer) { $writer.Dispose() }
    if ($lease) { $lease.Dispose() }
}
exit $code
