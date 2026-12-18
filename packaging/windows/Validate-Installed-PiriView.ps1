[CmdletBinding()]
param([string]$InstallDir, [string]$Installer, [switch]$ShowResults)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion.Major -ge 7) { $PSNativeCommandUseErrorActionPreference = $false }
$reg = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PiriViewCommunity_is1'
if (!$InstallDir) {
    $InstallDir = (Get-ItemProperty -LiteralPath $reg -ErrorAction Stop).InstallLocation
}
$InstallDir = [IO.Path]::GetFullPath($InstallDir).TrimEnd('\')
$stamp = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$dir = Join-Path $env:LOCALAPPDATA "PiriView Community\Diagnostics\$stamp"
$evidence = Join-Path $dir 'evidence'
[void][IO.Directory]::CreateDirectory($evidence)
$exe = Join-Path $InstallDir 'runtime\python.exe'
$tool = Join-Path $InstallDir 'validate_installed.py'
foreach ($key in @('QT_PLUGIN_PATH','QT_QPA_PLATFORM','QT_OPENGL','QT_QPA_PLATFORM_PLUGIN_PATH','QT_SCALE_FACTOR','QT_SCREEN_SCALE_FACTORS','PYTHONHOME','PYTHONPATH','CONDA_PREFIX','VIRTUAL_ENV','IMAGEIO_FFMPEG_EXE')) {
    [Environment]::SetEnvironmentVariable($key,$null,'Process')
}
$env:PIP_CONFIG_FILE = 'NUL'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$PSHOME"
$info = @{windows=[Environment]::OSVersion.VersionString; graphics='Unavailable'; installedApps='Missing'; launcher='Missing'}
try {
    $info.graphics = @(Get-CimInstance Win32_VideoController | Select-Object -Property @('Name','DriverVersion'))
    $info.windows = Get-CimInstance Win32_OperatingSystem | Select-Object -Property @('Caption','Version','BuildNumber')
} catch { Write-Warning 'Record any missing adapter details in Device Manager.' }
try { $info.installedApps = (Get-ItemProperty -LiteralPath $reg).DisplayVersion } catch {}
try { $info.launcher = (Get-Item -LiteralPath (Join-Path $InstallDir 'PiriView.exe')).VersionInfo.ProductVersion } catch {}
if ($Installer) {
    $info.installer = (Get-Item -LiteralPath $Installer).VersionInfo.ProductVersion
    $info.setupSHA256 = (Get-FileHash -LiteralPath $Installer -Algorithm SHA256).Hash
}
$info | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 -LiteralPath (Join-Path $evidence 'system.json')
$result = 1
try {
    if (!(Test-Path -LiteralPath $exe) -or !(Test-Path -LiteralPath $tool)) {
        throw 'Missing local runtime or validation script.'
    }
    & $exe -I -B -X utf8 $tool $dir
    $result = $LASTEXITCODE
} catch { Write-Warning 'Could not run the installed application diagnostics.' }
if (!(Test-Path -LiteralPath "$dir.zip")) {
    $result = 1
    'Runtime missing, damaged or interrupted. Repair PiriView.' | Set-Content -LiteralPath (Join-Path $evidence 'failure.log')
    Compress-Archive -LiteralPath $evidence -DestinationPath "$dir.zip"
}
Write-Host "Private evidence: $dir.zip"
Write-Host "Synthetic images: $dir\Synthetic"
if ($ShowResults) { Start-Process explorer.exe -ArgumentList "/select,`"$dir.zip`"" }
exit $result
