[CmdletBinding()]
param(
    [ValidateSet('Auto','NSIS','Inno')][string]$Compiler = 'NSIS',
    [switch]$Resume,
    [string]$WorkRoot = (Join-Path $env:LOCALAPPDATA 'PVBuild')
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion.Major -ge 7) { $PSNativeCommandUseErrorActionPreference = $false }
if ($env:OS -ne 'Windows_NT' -or ![Environment]::Is64BitProcess) { throw 'Use 64-bit Windows PowerShell on x64 Windows.' }
Write-Host "[1/5] Checking Windows x64, PowerShell $($PSVersionTable.PSVersion), install family and build paths"
if ($PSVersionTable.PSVersion -lt [version]'5.1') { throw 'Use Windows PowerShell 5.1 or later.' }
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$env:POWERSHELL_TELEMETRY_OPTOUT = '1'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$env:PIP_CONFIG_FILE = 'NUL'
$env:PYTHONDONTWRITEBYTECODE = '1'
foreach ($key in @('QT_PLUGIN_PATH','QT_QPA_PLATFORM','QT_QPA_PLATFORM_PLUGIN_PATH','PYTHONHOME','PYTHONPATH','VIRTUAL_ENV','CONDA_PREFIX','IMAGEIO_FFMPEG_EXE')) {
    [Environment]::SetEnvironmentVariable($key,$null,'Process')
}
$WorkRoot = [IO.Path]::GetFullPath($WorkRoot)
$job = Join-Path $WorkRoot ([guid]::NewGuid().ToString('N').Substring(0,8))
$cache = Join-Path $WorkRoot 'cache'
$src = Join-Path $job 's'
$out = Join-Path $job 'out'
if (Test-Path -LiteralPath $job) { throw 'Build identifier already exists. Retry.' }
[void][IO.Directory]::CreateDirectory($cache)
[void][IO.Directory]::CreateDirectory($src)
Write-Host "Build directory: $job"
function Find-Compiler([string]$Name,[string[]]$Locations) {
    $cmd = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    foreach ($base in @($env:ProgramFiles, [Environment]::GetFolderPath('ProgramFilesX86'), "$env:LOCALAPPDATA\Programs", $env:LOCALAPPDATA)) {
        if (!$base) { continue }
        foreach ($item in $Locations) {
            $candidate = Join-Path $base $item
            if (Test-Path -LiteralPath $candidate) { return $candidate }
        }
    }
}
function Assert-Digest([string]$File, [string]$Expected) {
    if ((Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -ne $Expected) {
        throw "SHA-256 mismatch. Replace the damaged file: $File"
    }
}
# Both recipes retain one per-user registration. The marker determines which
# uninstaller owns that installation, including after the visible name changed.
function Get-InstalledFamily {
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PiriViewCommunity_is1'
    $registered = Test-Path -LiteralPath $key
    $folder = Join-Path $env:LOCALAPPDATA 'Programs\PiriView Community'
    if ($registered) {
        $folder = [string](Get-ItemPropertyValue -LiteralPath $key -Name InstallLocation)
        if ([string]::IsNullOrWhiteSpace($folder) -or ![IO.Path]::IsPathRooted($folder)) {
            throw 'Cannot identify the registered PiriView folder. Preserve the existing installation and check InstallLocation.'
        }
    }
    $hasNSIS = Test-Path -LiteralPath (Join-Path $folder 'community-nsis.id') -PathType Leaf
    $hasInno = Test-Path -LiteralPath (Join-Path $folder 'community-inno.id') -PathType Leaf
    if ($hasNSIS -and $hasInno) { throw "Conflicting installer markers in $folder. Preserve the installation and check its origin." }
    if ($hasNSIS) { return 'NSIS' }
    if ($hasInno) { return 'Inno' }
    if ($registered -or (Test-Path -LiteralPath (Join-Path $folder 'PiriView.exe'))) {
        throw "Cannot identify the previous installer in $folder. Check the original installation before upgrading. Do not remove your profile."
    }
}
$family = Get-InstalledFamily
if ($family) {
    Write-Host "Detected the installed PiriView family: $family"
    if ($Compiler -ne 'Auto' -and $Compiler -ne $family) {
        throw "The selected compiler conflicts with this installation. Use $family for the upgrade."
    }
    $Compiler = $family
}
$destination = Join-Path $PSScriptRoot 'Output'
if (Test-Path -LiteralPath $destination) {
    throw "Keep the previous output by renaming $destination before running another build."
}
if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'PrivateEvidence\PiriView_Build_Evidence.zip')) {
    throw 'Preserve the previous PrivateEvidence folder outside the kit before retrying.'
}
$nsis = Find-Compiler 'makensis.exe' @('NSIS\makensis.exe','NSIS\Bin\makensis.exe')
$iscc = Find-Compiler 'ISCC.exe' @('Inno Setup 7\ISCC.exe','Inno Setup 7 (x64)\ISCC.exe','Inno Setup 6\ISCC.exe')
$nsisAdvice = 'Local NSIS version not usable. Checking other available compilers.'
$innoAdvice = 'Install Inno Setup 7 with the ISCC command-line compiler from https://jrsoftware.org/isdl.php and reopen PowerShell.'
if ($nsis -and $Compiler -ne 'Inno') {
    try {
        $version = (& $nsis /VERSION | Out-String).Trim()
        $parsed = [regex]::Match($version, '\d+\.\d+')
        if ($LASTEXITCODE -ne 0 -or !$parsed.Success -or ([version]$parsed.Value) -lt [version]'3.11') {
            throw 'Unsupported local NSIS version.'
        }
        Write-Host "Local NSIS $version found. A native x64 probe is required."
    } catch {
        Write-Warning $nsisAdvice
        $nsis = $null
    }
}
if ($nsis -and $Compiler -ne 'Inno') {
    $kind = 'nsis'
    $tool = $nsis
} elseif ($iscc -and $Compiler -ne 'NSIS') {
    $kind = 'inno'
    $tool = $iscc
} elseif ($Compiler -eq 'Inno') {
    throw $innoAdvice
} else {
    $kind = 'nsis'
    $tool = $null
}
$compilerArgs = @()
if ($tool) {
    $compilerArgs = @('--compiler', $tool)
    Write-Host "Checking $kind compiler: $tool"
} else {
    Write-Host 'Using the pinned portable NSIS x64 build tools.'
}
Write-Host '[2/5] Verifying source, manual and tutorial hashes'
$ref = Join-Path $PSScriptRoot 'revision.json'
$archive = Join-Path $PSScriptRoot 'source.zip'
$release = Get-Content -Raw -Encoding UTF8 -LiteralPath $ref | ConvertFrom-Json
Assert-Digest $archive $release.sha256
$manual = Join-Path $PSScriptRoot 'PiriView_User_Manual.pdf'
$tutorials = Join-Path $PSScriptRoot 'PiriView_Tutorial_Dataset.zip'
Assert-Digest $manual $release.documents.'PiriView_User_Manual.pdf'
Assert-Digest $tutorials $release.documents.'PiriView_Tutorial_Dataset.zip'
Write-Host "Building PiriView $($release.version) from $($release.revision)"
$jobRecord = Join-Path $PSScriptRoot '.PiriView-job'
if ($Resume) {
    if ($kind -ne 'nsis' -or !(Test-Path -LiteralPath $jobRecord -PathType Leaf)) {
        throw 'No NSIS build recorded in this kit. Start without -Resume.'
    }
    $previous = Get-Content -LiteralPath $jobRecord -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($previous.id -notmatch '^[0-9a-f]{8}$' -or $previous.source -ne $release.sha256 -or
        $previous.revision -ne $release.revision -or $previous.tree -ne $release.tree) {
        throw 'Recovery record does not match these inputs. Use a fresh build.'
    }
    $stagedJob = Join-Path $WorkRoot $previous.id
    if (!(Test-Path -LiteralPath (Join-Path $stagedJob 'out\stage-checks\evidence\summary.json'))) {
        throw 'No completed staging check. Retry without -Resume to reuse the verified download cache.'
    }
}
$tar = Join-Path $env:SystemRoot 'System32\tar.exe'
if (!(Test-Path -LiteralPath $tar)) { throw 'Windows tar.exe is required. Use a current Windows 10 or 11 installation.' }
& $tar -xf $archive -C $src
if ($LASTEXITCODE -ne 0) { throw 'Source extraction failed. Try a short writable WorkRoot.' }
$recipe = Join-Path $src 'packaging\windows'
$lock = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $recipe 'windows.lock.json') | ConvertFrom-Json
$python = $lock[0]
if ($python.name -ne 'CPython' -or $python.sha256 -ne '7e10570ab4d0c7b21560f86ddf8b2214f4192a9ec4428c57b8250adab68755cd') {
    throw 'Incorrect bootstrap lock.'
}
Write-Host '[3/5] Preparing the isolated Python host and compiler check'
$runtime = Join-Path $cache $python.filename
if (!(Test-Path -LiteralPath $runtime)) {
    Write-Host "Downloading full CPython $($python.version) x64, $($python.bytes) bytes"
    $part = Join-Path $job 'python.part'
    $mirror = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261211/' + [Uri]::EscapeDataString($python.filename)
    $ProgressPreference = 'SilentlyContinue'
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $python.url -OutFile $part -TimeoutSec 300
    } catch {
        Write-Warning 'Runtime download failed. Retrying the identical pin from the official GitHub release.'
        Invoke-WebRequest -UseBasicParsing -Uri $mirror -OutFile $part -TimeoutSec 300
    }
    Assert-Digest $part $python.sha256
    Move-Item -LiteralPath $part -Destination $runtime
}
Assert-Digest $runtime $python.sha256
& $tar -xf $runtime -C $job
if ($LASTEXITCODE -ne 0) { throw 'Cannot prepare local CPython.' }
$hostPython = Join-Path $job 'python\python.exe'
& $hostPython -I -B -c "import sys,venv,ensurepip;print(sys.version);sys.exit(0 if sys.version_info[:3]==(3,12,16) and sys.maxsize>2**32 else 1)"
if ($LASTEXITCODE -ne 0) { throw 'Cannot run the verified CPython 3.12.16 x64 build host.' }
$env:ZIG_GLOBAL_CACHE_DIR = Join-Path $job 'zig'
$env:ZIG_LOCAL_CACHE_DIR = Join-Path $job 'local'
$script = Join-Path $recipe 'build.py'
$log = Join-Path $job 'build.log'
if ($Resume) {
    Write-Host "[4/5] Checking the staged payload from $stagedJob before retrying compilation"
    $retry = Join-Path $recipe 'PiriViewResume.py'
    & $hostPython -I -B -u -X utf8 $retry --job $stagedJob --kit $PSScriptRoot | Tee-Object -FilePath $log
    if ($LASTEXITCODE -ne 0) { throw "Recovery failed. See $log. Keep the staged files and logs." }
    Write-Host "[5/5] Recovered setup and checksums in $destination"
    return
}
@{ id = [IO.Path]::GetFileName($job); source = $release.sha256; revision = $release.revision; tree = $release.tree } |
    ConvertTo-Json | Set-Content -LiteralPath $jobRecord -Encoding UTF8
Write-Host '[4/5] Checking compiler, staging packages, verifying files and compiling Setup'
& $hostPython -I -B -u -X utf8 $script --source $src --reference $ref --root $out --cache $cache --kind $kind @compilerArgs | Tee-Object -FilePath $log
if ($LASTEXITCODE -ne 0) {
    throw "Build failed. Inspect $log and $out\compiler.log if present. For NSIS compilation failure after successful staging, rerun with -Resume. Otherwise retry without -Resume."
}
Write-Host '[5/5] Verifying product version and output checksums'
$setup = Get-Item -LiteralPath (Join-Path $out "PiriView-Setup.exe")
if ($setup.VersionInfo.ProductVersion -ne $release.version) { throw 'Installer product version mismatch.' }
$sum = (Get-Content -LiteralPath (Join-Path $out 'SHA256SUMS.txt') -TotalCount 1).Split(' ')[0]
Assert-Digest $setup.FullName $sum
# Place only the owner deliverables in Output. The dataset remains outside Setup.
$pending = Join-Path $PSScriptRoot ('Output-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($pending)
$lines = @()
foreach ($item in @($setup.FullName, $manual, $tutorials)) {
    $name = [IO.Path]::GetFileName($item)
    $copy = Join-Path $pending $name
    [IO.File]::Copy($item, $copy, $false)
    $hash = (Get-FileHash -LiteralPath $copy -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($item -eq $setup.FullName) { $expected = $sum } else { $expected = $release.documents.$name }
    if ($hash -ne $expected) { throw "Output checksum mismatch for $name" }
    $lines += "$hash  $name"
}
[IO.File]::WriteAllLines((Join-Path $pending 'SHA256SUMS.txt'), [string[]]$lines, [Text.Encoding]::ASCII)
[IO.Directory]::Move($pending, $destination)
Write-Host "Standalone setup: $destination\PiriView-Setup.exe"
Write-Host "Size: $($setup.Length) bytes"
Write-Host "SHA-256: $sum"
Write-Host 'Build complete. Installation has not been started.'
