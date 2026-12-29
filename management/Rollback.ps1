[CmdletBinding(DefaultParameterSetName='Sandbox')]
param(
    [Parameter(Mandatory, ParameterSetName='Sandbox')][ValidateNotNullOrEmpty()][string]$Sandbox,
    [Parameter(Mandatory, ParameterSetName='HostTarget')][ValidateScript({ $_.IsPresent })][switch]$HostTarget,
    [ValidateNotNullOrEmpty()][string]$TransactionId,
    [ValidateScript({ $_.IsPresent })][switch]$Recover,
    [ValidateNotNullOrEmpty()][string]$PythonExe
)
if ($Recover -and $TransactionId) { throw 'Recover and TransactionId are mutually exclusive.' }
. (Join-Path $PSScriptRoot '_common.ps1')
$items = @('Rollback')
if ($HostTarget) { $items += '--host' }
elseif ($Sandbox) { $items += @('--area',$Sandbox) }
if ($Recover) { $items[0] = 'Recover' }
if ($TransactionId) { $items += @('--transaction',$TransactionId) }
Invoke-AgyAdmin -PythonExe $PythonExe -Items $items
