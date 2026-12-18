# Run only from Setup against a marked installation. Never enumerate user storage.
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$InstallRoot)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (![IO.Path]::IsPathRooted($InstallRoot)) { throw 'Expected an absolute install directory.' }
$InstallRoot = [IO.Path]::GetFullPath($InstallRoot)
function Assert-PlainPath([string]$Path) {
    if (([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw 'Unexpected link in the installation path.'
    }
}
Assert-PlainPath $InstallRoot
$marker = Join-Path $InstallRoot 'community-nsis.id'
Assert-PlainPath $marker
if ([IO.File]::ReadAllText($marker).Trim() -notmatch '^[0-9a-f]{40}$') {
    throw 'Unrecognized installation marker.'
}

# Only exact, previously shipped files. Never trust paths from an installed manifest.
$retired = @{
    'help_data/docs/GSI.md' = 'eabca8204d0307d38a1056a596bf08ec902ca7139853a55fbe62dd17d021a92c'
    'help_data/docs/assets/manual/spectral.png' = '1465b22831d8919034e20d03bd7bca9796520ae9cf598b330bdf0cb3c93b0c99'
    'help_data/docs/manual/lunggsi.md' = '00640271c8b11c65f9aad0b9123781d435bfe43d1bca05bf1b6a63a22108e26c'
    'help_data/docs/manual/spectral.md' = '687e0dbd5afaf266b9b598c2200cf2b822ac8a022bf0bbb6e251a8972ab84682'
    'imaging/gsi.py' = 'ad2673e480b75b37fa3e110ca8096ca1bb38a6e0405a5359311cd81a5fabb431'
    'imaging/gsi_inspection.py' = '33a669851843ec13a8b0559679524d052ae8cf1b4925cc64fc5097a241a04eea'
    'imaging/gsi_material.py' = '329bdab199c7bc7307490f1bf8e205971b92fdadd072a85c4957e0a12220fce2'
    'imaging/gsi_private.py' = 'eb31016980bd2710d03c2ab90438029297fc13728f2ab2c25aea7cc066f21b2e'
    'imaging/gsi_validation.py' = 'e2c1529ae3511dcf51eb4a823bcb7de25f29d4527e6203566d341b08b9ddb46a'
}
$remove = @()
foreach ($item in $retired.GetEnumerator()) {
    $path = $InstallRoot
    foreach ($part in ('runtime/Lib/site-packages/piriview/' + $item.Key).Split('/')) {
        $path = Join-Path $path $part
        if (!(Test-Path -LiteralPath $path)) { break }
        Assert-PlainPath $path
    }
    if ($path.EndsWith('.py') -and (Test-Path -LiteralPath ($path + 'c'))) {
        throw 'Unexpected standalone bytecode. Inspect this installation before upgrading.'
    }
    if (!(Test-Path -LiteralPath $path)) { continue }
    if (!(Test-Path -LiteralPath $path -PathType Leaf) -or
        (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $item.Value) {
        throw "Changed application file. Preserve and inspect it before upgrading: $path"
    }
    $remove += $path
}
# Finish every comparison before removing any file. Locked files stop the upgrade.
foreach ($path in $remove) { [IO.File]::Delete($path) }
