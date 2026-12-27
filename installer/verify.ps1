# Run in a throwaway pwsh process. No system Python or client credentials are used.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Installer,[switch]$Hosted,[switch]$Native,[string]$PreviousInstaller)
$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath $Installer).Path
$env:HC_TEST_PREVIOUS = $null
if ($PreviousInstaller) {
    if ($Hosted) { throw 'Upgrade fixture is for isolated installs only' }
    $old = (Resolve-Path -LiteralPath $PreviousInstaller).Path
}
$check = (Resolve-Path -LiteralPath "$PSScriptRoot/../tools/windows_smoke.py").Path
$root = Join-Path ([IO.Path]::GetTempPath()) ('hc clean ' + [guid]::NewGuid().ToString('N').Substring(0,8))
if ($Hosted -and ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted')) {
    throw 'Real shortcuts only on a disposable hosted runner.'
}
[void][IO.Directory]::CreateDirectory($root)
$env:USERPROFILE = Join-Path $root 'user'
$env:HOME = $env:USERPROFILE
$env:LOCALAPPDATA = Join-Path $env:USERPROFILE 'AppData\Local'
$env:APPDATA = Join-Path $env:USERPROFILE 'AppData\Roaming'
$env:CODEX_HOME = Join-Path $env:USERPROFILE '.codex'
$env:HERMES_HOME = Join-Path $env:LOCALAPPDATA 'hermes'
$env:DSH_HOME = Join-Path $env:USERPROFILE '.dsh'
$env:HC_HOME = Join-Path $env:LOCALAPPDATA 'HarnessConnector'
$env:PYTHONHOME = $null
$env:PYTHONPATH = $null
$env:PATH = "$env:SystemRoot\System32"
$env:QT_QPA_PLATFORM = if ($Native) { 'windows' } else { 'offscreen' }
$env:QT_QPA_FONTDIR = "$env:SystemRoot\Fonts"
foreach ($name in 'python.exe','pythonw.exe','py.exe','pip.exe') {
    if (Get-Command $name -ErrorAction SilentlyContinue) { throw 'Unexpected interpreter on PATH' }
}
$app = Join-Path $root ('App ' + [char]0x6d4b + [char]0x8bd5)
$options = @('/SP-', '/VERYSILENT', '/NORESTART', '/SUPPRESSMSGBOXES')
$install = $options + @('/DIR="' + $app + '"')
if (!$Hosted) { $install += '/ISOLATED=1' }
function Invoke-HarnessSetup([string]$File,[string[]]$Options) {
    $run = Start-Process -FilePath $File -ArgumentList $Options -WorkingDirectory $root -WindowStyle Hidden -Wait -PassThru
    if ($run.ExitCode -ne 0) { throw "Installer failed ($($run.ExitCode))" }
}
$profiles = [ordered]@{
    "$env:CODEX_HOME\config.toml" = "# original`r`n[mcp_servers.example]`r`ncommand='keep'`r`n"
    "$env:HERMES_HOME\config.yaml" = "mcp_servers:`n  example: {command: keep}`nmodel: demo`n"
    "$env:DSH_HOME\profiles\desktop\cordis.patch.yml" = "- insert: [{id: other}]`n"
    "$env:DSH_HOME\profiles\acp\cordis.patch.yml" = '[]'
}
$python = "$app\python\python.exe"
if ($Hosted) {
    Invoke-HarnessSetup $exe $install
    foreach ($file in $profiles.Keys) {
        if (Test-Path -LiteralPath $file) { throw 'Absent client configured' }
    }
    if (!(Test-Path -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\HarnessConnector.Windows_is1')) {
        throw 'Uninstall registration missing'
    }
    $menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Harness Connector'
    $icon = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'Harness Connector.lnk'
    if (!(Test-Path -LiteralPath $icon) -or @(Get-ChildItem -LiteralPath $menu -Filter '*.lnk').Count -ne 2) {
        throw 'Desktop or Start menu shortcuts missing'
    }
    Write-Output 'Empty Windows profile, shortcuts and uninstall registration passed without external Python on PATH'
}
foreach ($file in $profiles.Keys) {
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $file))
    [IO.File]::WriteAllText($file,$profiles[$file])
}
if ($PreviousInstaller) {
    Invoke-HarnessSetup $old $install
    $baseline = @($profiles.Keys | ForEach-Object { (Get-FileHash -LiteralPath $_).Hash })
    & $python -I -B -X utf8 "$app\examples\peer_demo.py"
    if ($LASTEXITCODE) { throw 'Previous version fixture failed' }
    $env:HC_TEST_PREVIOUS = if ($old -match '-0\.[56]\.') { 'legacy' } else { 'current' }
}
Invoke-HarnessSetup $exe $install
$first = @($profiles.Keys | ForEach-Object { (Get-FileHash -LiteralPath $_).Hash })
Invoke-HarnessSetup $exe $install
if ($PreviousInstaller -and (Compare-Object $baseline $first)) { throw 'Upgrade changed a profile' }
$second = @($profiles.Keys | ForEach-Object { (Get-FileHash -LiteralPath $_).Hash })
if (Compare-Object $first $second) { throw 'Reinstallation changed the profiles' }
Write-Output 'Offline installation and idempotent reinstall passed'
& $python -I -B -X utf8 $check
if ($LASTEXITCODE) { throw 'Installed payload checks failed' }
Invoke-HarnessSetup "$app\unins000.exe" $options
foreach ($file in $profiles.Keys) {
    if ([IO.File]::ReadAllText($file) -cne $profiles[$file]) { throw 'Profile restoration failed' }
}
if ((Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath "$env:HC_HOME\workbench\center.sqlite3")) {
    throw 'Incorrect uninstall scope'
}
if ($Hosted -and (Test-Path -LiteralPath $icon)) { throw 'Desktop shortcut remained after uninstall' }
Write-Output 'Uninstall restored original profiles, preserved task database and removed the runtime'
if (!$Hosted) { Write-Output "Fixture: $root" }
