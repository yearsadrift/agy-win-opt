[CmdletBinding(DefaultParameterSetName='Sandbox')]
param(
    [Parameter(Mandatory, ParameterSetName='Sandbox')][ValidateNotNullOrEmpty()][string]$Sandbox,
    [Parameter(Mandatory, ParameterSetName='HostTarget')][ValidateScript({ $_.IsPresent })][switch]$HostTarget,
    [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$PlanId,
    [switch]$Rebind,
    [string[]]$Tool,
    [string]$ToolsJson,
    [ValidateNotNullOrEmpty()][string]$PythonExe
)
. (Join-Path $PSScriptRoot '_common.ps1')
$items = @('Apply')
if ($Rebind) { $items[0] = 'RebindApply' }
if ($HostTarget) { $items += '--host' }
elseif ($Sandbox) { $items += @('--area',$Sandbox) }
$items += @('--plan-id',$PlanId)
foreach ($item in $Tool) { $items += @('--tool',$item) }
if ($ToolsJson) { $items += @('--tools-json',$ToolsJson) }
Invoke-AgyAdmin -PythonExe $PythonExe -Items $items
