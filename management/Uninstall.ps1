[CmdletBinding(DefaultParameterSetName='Sandbox')]
param(
    [Parameter(Mandatory, ParameterSetName='Sandbox')][ValidateNotNullOrEmpty()][string]$Sandbox,
    [Parameter(Mandatory, ParameterSetName='HostTarget')][ValidateScript({ $_.IsPresent })][switch]$HostTarget,
    [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$PlanId,
    [ValidateNotNullOrEmpty()][string]$PythonExe
)
. (Join-Path $PSScriptRoot '_common.ps1')
$items = @('Uninstall')
if ($HostTarget) { $items += '--host' }
elseif ($Sandbox) { $items += @('--area',$Sandbox) }
$items += @('--plan-id',$PlanId)
Invoke-AgyAdmin -PythonExe $PythonExe -Items $items
