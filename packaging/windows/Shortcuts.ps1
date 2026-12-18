# Both installer families use the same per-user shortcut ownership rules.
[CmdletBinding()]
param([ValidateSet('Install','Desktop','Remove')][string]$Action)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$programs = [Environment]::GetFolderPath('Programs')
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$launcher = Join-Path $PSScriptRoot 'PiriView.exe'
$diagnostic = Join-Path $PSScriptRoot 'Validate-Installed-PiriView.ps1'
$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$arguments = '-NoProfile -ExecutionPolicy Bypass -File "' + $diagnostic + '" -ShowResults'
$manual = Join-Path $PSScriptRoot 'Documentation\PiriView_User_Manual.pdf'
$licenses = Join-Path $PSScriptRoot 'Licenses'

function Set-OwnedShortcut([string]$Path, [string]$Target, [string]$Parameters, [bool]$Remove) {
    $existing = Test-Path -LiteralPath $Path
    if (!$existing -and $Remove) { return }
    $link = $shell.CreateShortcut($Path)
    if ($existing -and ($link.TargetPath -ne $Target -or $link.Arguments -ne $Parameters)) {
        if (!$Remove) { throw 'Another installation already owns this shortcut.' }
        return
    }
    if ($Remove) {
        Remove-Item -LiteralPath $Path
        return
    }
    $link.TargetPath = $Target
    $link.Arguments = $Parameters
    $link.WorkingDirectory = $PSScriptRoot
    if ($Target -ne $licenses -and $Target -ne $manual) { $link.IconLocation = "$launcher,0" }
    $link.Save()
}

function Set-MenuLinks([string]$Title, [bool]$Remove) {
    $folder = Join-Path $programs $Title
    if (!$Remove) { [void][IO.Directory]::CreateDirectory($folder) }
    Set-OwnedShortcut (Join-Path $folder "$Title.lnk") $launcher '' $Remove
    Set-OwnedShortcut (Join-Path $folder 'PiriView Diagnostics.lnk') $ps $arguments $Remove
    if ($Title -eq 'PiriView') {
        Set-OwnedShortcut (Join-Path $folder 'PiriView User Manual.lnk') $manual '' $Remove
    }
    Set-OwnedShortcut (Join-Path $folder 'Licenses.lnk') $licenses '' $Remove
    if ($Remove -and [IO.Directory]::Exists($folder) -and ![IO.Directory]::GetFileSystemEntries($folder).Length) {
        [IO.Directory]::Delete($folder, $false)
    }
}

# An earlier build used a different caption. Never replace a private build's links.
$oldName = 'PiriView Community'
$oldDesktop = Join-Path $desktop "$oldName.lnk"
$newDesktop = Join-Path $desktop 'PiriView.lnk'
if ($Action -eq 'Remove') {
    foreach ($caption in @('PiriView', $oldName)) { Set-MenuLinks $caption $true }
    foreach ($path in @($newDesktop, $oldDesktop)) { Set-OwnedShortcut $path $launcher '' $true }
} elseif ($Action -eq 'Desktop') {
    Set-OwnedShortcut $newDesktop $launcher '' $false
} elseif ($Action -eq 'Install') {
    Set-MenuLinks 'PiriView' $false
    Set-MenuLinks $oldName $true
    if (Test-Path -LiteralPath $oldDesktop) {
        $old = $shell.CreateShortcut($oldDesktop)
        if ($old.TargetPath -eq $launcher -and !$old.Arguments) {
            Set-OwnedShortcut $newDesktop $launcher '' $false
            Set-OwnedShortcut $oldDesktop $launcher '' $true
        }
    }
} else { throw 'Missing shortcut action.' }
