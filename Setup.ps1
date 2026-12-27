# Windows source install. Keep the extracted directory in place.
[CmdletBinding()]
param([switch]$Standalone, [switch]$Worker, [switch]$Desktop, [string]$Python, [switch]$CheckOnly,
      [ValidateSet('auto','hermes','dsh','local')][string]$Endpoint)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = $PSScriptRoot
function Find-HarnessInterpreter {
    param([string]$Executable, [string[]]$Selector = @())
    # Windows PowerShell 5.1 can treat redirected native stderr as a terminating error.
    # Only this probe may fail. Registration and installation still stop on any error.
    $ErrorActionPreference = 'Continue'
    $probe = 'import json,sys;sys.exit(1) if sys.version_info[:2] not in ((3,11),(3,12)) else print(json.dumps(sys.executable))'
    try {
        $raw = & $Executable @Selector -I -B -c $probe 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $raw) { return }
        $resolved = ConvertFrom-Json -InputObject $raw -ErrorAction Stop
        if ($resolved -is [string] -and (Test-Path -LiteralPath $resolved -PathType Leaf)) { return $resolved }
    } catch { return }
}

if ($Python) {
    $Python = Find-HarnessInterpreter -Executable $Python
    if (-not $Python) { throw 'The specified -Python must be a working Python 3.11 or 3.12 executable.' }
} else {
    $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($launcher) {
        foreach ($version in @('-3.12', '-3.11')) {
            $Python = Find-HarnessInterpreter -Executable $launcher.Source -Selector $version
            if ($Python) { break }
        }
    }
    if (-not $Python) {
        $candidates = @(Get-Command python.exe -CommandType Application -All -ErrorAction SilentlyContinue |
            Where-Object { $_.Source -notmatch '\\WindowsApps\\' } | Select-Object -ExpandProperty Source)
        foreach ($name in @('Python312', 'Python311')) {
            $candidates += "$env:LOCALAPPDATA\Programs\Python\$name\python.exe"
            $candidates += "$env:ProgramFiles\$name\python.exe"
            $candidates += "$env:SystemDrive\$name\python.exe"
        }
        foreach ($candidate in ($candidates | Select-Object -Unique)) {
            if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) { continue }
            $Python = Find-HarnessInterpreter -Executable $candidate
            if ($Python) { break }
        }
    }
}
if (-not $Python) { throw 'Python 3.11/3.12 required. Set -Python to the full path of python.exe.' }
$install = Join-Path $root 'tools/install.py'
$requirements = Join-Path $root 'desktop/requirements.txt'
if ($Desktop -and -not (Test-Path -LiteralPath $requirements)) {
    throw 'Extract the matching desktop zip next to the core package first.'
}
if ($CheckOnly) { Write-Output 'Setup prerequisites ready'; return }
$options = @()
if ($Endpoint) { $options += @('--endpoint', $Endpoint.ToLowerInvariant()) }
if ($Standalone) { $options += '--standalone' }
if ($Desktop -or $Worker) {
    if (-not $Desktop) { $requirements = Join-Path $root 'workbench/requirements.txt' }
    $venv = Join-Path $root '.venv'
    & $Python -I -B -m venv $venv
    if ($LASTEXITCODE) { throw 'Cannot create a local environment.' }
    $Python = Join-Path $venv 'Scripts/python.exe'
    & $Python -I -B -m pip install --disable-pip-version-check '--only-binary=:all:' -r $requirements
    if ($LASTEXITCODE) { throw 'Dependency install failed before registration.' }
    if ($Desktop) { $options += '--desktop' }
}
& $Python -I -B -X utf8 $install @options
if ($LASTEXITCODE) { throw 'Registration failed. Review the message above.' }
