[CmdletBinding(DefaultParameterSetName='Sandbox')]
param(
    [Parameter(Mandatory, ParameterSetName='Sandbox')][ValidateNotNullOrEmpty()][string]$Sandbox,
    [Parameter(Mandatory, ParameterSetName='HostTarget')][Alias('HostPlan')][ValidateScript({ $_.IsPresent })][switch]$HostTarget,
    [switch]$Uninstall,
    [ValidateNotNullOrEmpty()][string]$PythonExe
)
. (Join-Path $PSScriptRoot '_common.ps1')
$items = @('Plan')
if ($HostTarget) { $items += '--host' }
elseif ($Sandbox) { $items += @('--area',$Sandbox) }
if ($Uninstall) { $items += '--uninstall' }
Invoke-AgyAdmin -PythonExe $PythonExe -Items $items
