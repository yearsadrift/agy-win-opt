[CmdletBinding(DefaultParameterSetName='Sandbox')]
param(
    [Parameter(Mandatory, ParameterSetName='Sandbox')][ValidateNotNullOrEmpty()][string]$Sandbox,
    [Parameter(Mandatory, ParameterSetName='HostTarget')][ValidateScript({ $_.IsPresent })][switch]$HostTarget,
    [string[]]$Tool,
    [string]$ToolsJson,
    [ValidateNotNullOrEmpty()][string]$PythonExe
)
. (Join-Path $PSScriptRoot '_common.ps1')
$items = @('Discover')
if ($HostTarget) { $items += '--host' }
elseif ($Sandbox) { $items += @('--area',$Sandbox) }
foreach ($item in $Tool) { $items += @('--tool',$item) }
if ($ToolsJson) { $items += @('--tools-json',$ToolsJson) }
Invoke-AgyAdmin -PythonExe $PythonExe -Items $items
