[CmdletBinding(DefaultParameterSetName='Sandbox')]
param(
    [Parameter(Mandatory, ParameterSetName='Sandbox')][ValidateNotNullOrEmpty()][string]$Sandbox,
    [Parameter(Mandatory, ParameterSetName='HostTarget')][Alias('HostPlan')][ValidateScript({ $_.IsPresent })][switch]$HostTarget,
    [switch]$Uninstall,
    [switch]$Rebind,
    [string[]]$Tool,
    [string]$ToolsJson,
    [ValidateNotNullOrEmpty()][string]$PythonExe
)
. (Join-Path $PSScriptRoot '_common.ps1')
$items = @('Plan')
if ($Rebind) { $items[0] = 'RebindPlan' }
if ($HostTarget) { $items += '--host' }
elseif ($Sandbox) { $items += @('--area',$Sandbox) }
if ($Uninstall) { $items += '--uninstall' }
foreach ($item in $Tool) { $items += @('--tool',$item) }
if ($ToolsJson) { $items += @('--tools-json',$ToolsJson) }
Invoke-AgyAdmin -PythonExe $PythonExe -Items $items
