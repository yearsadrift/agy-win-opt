[CmdletBinding(DefaultParameterSetName='Sandbox')]
param(
    [Parameter(ParameterSetName='Sandbox')][ValidateNotNullOrEmpty()][string]$Sandbox,
    [Parameter(Mandatory, ParameterSetName='HostTarget')][ValidateScript({ $_.IsPresent })][switch]$HostTarget,
    [switch]$Quick,
    [ValidateNotNullOrEmpty()][string]$PythonExe
)
. (Join-Path $PSScriptRoot '_common.ps1')
$items = @('Doctor')
if ($HostTarget) { $items += '--host' }
elseif ($PSBoundParameters.ContainsKey('Sandbox')) { $items += @('--area',$Sandbox) }
if ($Quick) { $items += '--quick' }
Invoke-AgyAdmin -PythonExe $PythonExe -Items $items
