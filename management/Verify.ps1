[CmdletBinding(DefaultParameterSetName='Sandbox')]
param(
    [Parameter(Mandatory, ParameterSetName='Sandbox')][ValidateNotNullOrEmpty()][string]$Sandbox,
    [Parameter(Mandatory, ParameterSetName='HostTarget')][ValidateScript({ $_.IsPresent })][switch]$HostTarget,
    [ValidateNotNullOrEmpty()][string]$PythonExe
)
. (Join-Path $PSScriptRoot '_common.ps1')
$items = @('Verify')
if ($HostTarget) { $items += '--host' }
elseif ($Sandbox) { $items += @('--area',$Sandbox) }
Invoke-AgyAdmin -PythonExe $PythonExe -Items $items
