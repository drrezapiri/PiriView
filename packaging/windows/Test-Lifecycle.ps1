[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Installer,
    [Parameter(Mandatory=$true)][string]$ExpectedSHA256,
    [Parameter(Mandatory=$true)][switch]$DisposableTest
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (!$DisposableTest -or ![Environment]::Is64BitProcess) { throw 'Use an isolated Windows x64 test account.' }
$setup = (Get-Item -LiteralPath $Installer).FullName
if ((Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash -ne $ExpectedSHA256) { throw 'Wrong installer digest.' }
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PiriViewCommunity_is1'
if (Test-Path -LiteralPath $key) { throw 'PiriView already installed. Use a fresh disposable Windows user.' }
$name = 'PV Test ' + [char]0x00F8 + '-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$target = Join-Path $env:LOCALAPPDATA $name
if ((Test-Path -LiteralPath $target) -or $target.Length -gt 80) { throw 'Use a fresh account with a shorter local path.' }
$marker = Join-Path $target 'keep-user-file.txt'
$profile = Join-Path $env:LOCALAPPDATA ('PV-test-data-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($profile)
$sample = Join-Path $profile 'synthetic.txt'
Set-Content -LiteralPath $sample -Value 'preserve'
function Install-TestCopy {
    $p = Start-Process -FilePath $setup -ArgumentList "/S /D=$target" -PassThru -Wait
    if ($p.ExitCode -ne 0) { throw "Setup exit $($p.ExitCode)" }
    $installed = Get-ItemProperty -LiteralPath $key
    if ($installed.DisplayName -ne 'PiriView' -or $installed.InstallLocation -ne $target -or $installed.DisplayVersion -ne (Get-Item -LiteralPath $setup).VersionInfo.ProductVersion) { throw 'Installation registration mismatch.' }
    $shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'PiriView\PiriView.lnk'
    if (!(Test-Path -LiteralPath $shortcut)) { throw 'Start Menu shortcut missing.' }
    if (!(Test-Path -LiteralPath (Join-Path $target 'community-nsis.id'))) { throw 'Expected an NSIS build.' }
}
Install-TestCopy
Set-Content -LiteralPath $marker -Value 'preserve'
Install-TestCopy
if ((Get-Content -LiteralPath $marker) -ne 'preserve') { throw 'Repair changed unknown files.' }
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $target 'Validate-Installed-PiriView.ps1') -Installer $setup
$result = $LASTEXITCODE
$uninstaller = Join-Path $target 'Uninstall.exe'
$process = Start-Process -FilePath $uninstaller -ArgumentList '/S' -Wait -PassThru
if ($process.ExitCode -ne 0) { throw 'Uninstall failed.' }
for ($i=0; $i -lt 60 -and (Test-Path -LiteralPath $key); $i++) { Start-Sleep -Seconds 1 }
if ((Test-Path -LiteralPath $key) -or (Test-Path -LiteralPath (Join-Path $target 'PiriView.exe'))) { throw 'Uninstall incomplete.' }
if ((Get-Content -LiteralPath $marker) -ne 'preserve' -or (Get-Content -LiteralPath $sample) -ne 'preserve') { throw 'User files changed.' }
Write-Host "Clean install, same-build repair and uninstall finished. Diagnostic exit $result."
Write-Host "Retained sentinel files: $marker and $sample"
exit $result
