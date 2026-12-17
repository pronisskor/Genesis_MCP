param([string]$Destination = (Join-Path $PSScriptRoot 'Genesis_newPY'))
$ErrorActionPreference = 'Stop'
$metadata = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'INSTALLATION.json') -Raw | ConvertFrom-Json
if (Test-Path -LiteralPath $Destination) { throw 'Choose a new destination folder.' }
$parts = @($metadata.parts)
foreach ($part in $parts) {
    $file = Join-Path $PSScriptRoot $part.name
    if ((Get-Item -LiteralPath $file).Length -ne $part.size -or
        (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() -ne $part.sha256) { throw "Invalid download: $($part.name)" }
}
$archive = Join-Path $PSScriptRoot $metadata.portable.name
$temporary = $false
$bootstrap = Join-Path $env:TEMP ('GenesisNewPY-' + [guid]::NewGuid().ToString('N'))
try {
    if ($parts.Count -gt 1) {
        $archive = Join-Path $PSScriptRoot ([guid]::NewGuid().ToString() + '.zip')
        $temporary = $true
        $output = [IO.File]::Open($archive, [IO.FileMode]::CreateNew)
        try {
            foreach ($part in $parts) {
                $inputFile = [IO.File]::OpenRead((Join-Path $PSScriptRoot $part.name))
                try { $inputFile.CopyTo($output) } finally { $inputFile.Dispose() }
            }
        } finally { $output.Dispose() }
    }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $metadata.portable.sha256) { throw 'Installation archive hash mismatch.' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    # PowerShell 5.1 cannot extract the SDK's long paths. Bootstrap the same bundled
    # Python into a short temporary folder, then use its long-path-capable file APIs.
    [IO.Directory]::CreateDirectory($bootstrap) | Out-Null
    $zip = [IO.Compression.ZipFile]::OpenRead($archive)
    try {
        foreach ($name in @('python.exe','python313.dll','python313.zip','python313._pth',
                            'vcruntime140.dll','vcruntime140_1.dll','_bz2.pyd','_lzma.pyd')) {
            $entry = $zip.GetEntry('app/resources/runtime/' + $name)
            if ($null -eq $entry) { throw "Missing bootstrap file: $name" }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $bootstrap $name))
        }
    } finally { $zip.Dispose() }
    $extractCode = @'
import os,sys,zipfile,shutil
from pathlib import Path,PurePosixPath
destination=Path(sys.argv[2]).absolute()
assert not destination.exists(), 'Destination must be new'
base=str(destination)
slash=chr(92)
if base.startswith(slash*2):
    base=slash*2+'?'+slash+'UNC'+slash+base[2:]
else:
    base=slash*2+'?'+slash+base
destination=Path(base)
destination.mkdir(parents=True,exist_ok=False)
with zipfile.ZipFile(sys.argv[1]) as archive:
    for row in archive.infolist():
        relative=PurePosixPath(row.filename)
        assert not relative.is_absolute() and '..' not in relative.parts and slash not in row.filename and ':' not in row.filename
        assert not row.is_dir() and (row.external_attr>>16)&0o170000 in (0,0o100000)
        target=destination.joinpath(*relative.parts)
        target.parent.mkdir(parents=True,exist_ok=True)
        with archive.open(row) as source,target.open('xb') as output:
            shutil.copyfileobj(source,output,1024*1024)
print('NEWPY_INSTALLATION_EXTRACTED')
'@
    & (Join-Path $bootstrap 'python.exe') -I -B -X utf8 -c $extractCode $archive ([IO.Path]::GetFullPath($Destination))
    if ($LASTEXITCODE -ne 0) { throw 'Installation extraction failed. Keep the downloads and choose a new destination.' }
    Write-Host "Installed: $Destination. Run Setup.cmd, then Genesis_newPY.cmd."
} finally {
    if ($temporary -and (Test-Path -LiteralPath $archive)) { Remove-Item -LiteralPath $archive }
    if ([IO.Directory]::Exists($bootstrap)) {
        $tempPrefix = [IO.Path]::GetFullPath($env:TEMP).TrimEnd('\') + '\GenesisNewPY-'
        if (-not [IO.Path]::GetFullPath($bootstrap).StartsWith($tempPrefix, [StringComparison]::OrdinalIgnoreCase) -or
            [IO.Path]::GetFileName($bootstrap) -notmatch '^GenesisNewPY-[0-9a-f]{32}$') { throw 'Invalid bootstrap cleanup path.' }
        [IO.Directory]::Delete($bootstrap, $true)
    }
}
