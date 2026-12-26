# Windows source install. Keep the extracted directory in place.
[CmdletBinding()]
param([switch]$Desktop, [string]$Python, [switch]$CheckOnly,
      [ValidateSet('auto','hermes','dsh','local')][string]$Endpoint)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = $PSScriptRoot
if (-not $Python) {
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        foreach ($version in @('-3.12', '-3.11')) {
            $candidate = & $launcher.Source $version -I -B -c "import sys;print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $candidate) { $Python = $candidate; break }
        }
    }
}
if (-not $Python) {
    $exe = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($exe -and $exe.Source -notmatch 'WindowsApps') { $Python = $exe.Source }
}
if (-not $Python) { throw 'Python 3.11/3.12 required. Set -Python to the full path of python.exe.' }
& $Python -I -B -c "import sys; assert (3,11) <= sys.version_info[:2] <= (3,12)"
if ($LASTEXITCODE) { throw 'Please use Python 3.11 or 3.12.' }
$install = Join-Path $root 'tools/install.py'
$requirements = Join-Path $root 'desktop/requirements.txt'
if ($Desktop -and -not (Test-Path -LiteralPath $requirements)) {
    throw 'Extract the matching desktop zip next to the core package first.'
}
if ($CheckOnly) { Write-Output 'Setup prerequisites ready'; return }
$options = @()
if ($Endpoint) { $options += @('--endpoint', $Endpoint.ToLowerInvariant()) }
if ($Desktop) {
    $venv = Join-Path $root '.venv'
    & $Python -I -B -m venv $venv
    if ($LASTEXITCODE) { throw 'Cannot create a desktop environment.' }
    $Python = Join-Path $venv 'Scripts/python.exe'
    & $Python -I -B -m pip install --disable-pip-version-check '--only-binary=:all:' -r $requirements
    if ($LASTEXITCODE) { throw 'Desktop install failed before registration.' }
    $options += '--desktop'
}
& $Python -I -B -X utf8 $install @options
if ($LASTEXITCODE) { throw 'Registration failed. Review the message above.' }
