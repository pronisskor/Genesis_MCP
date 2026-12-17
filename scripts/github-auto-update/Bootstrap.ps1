param([Parameter(Mandatory=$true)][string]$Target, [ValidateSet('base','minimax')][string]$Track)
$ErrorActionPreference = 'Stop'
$appRoot = (Resolve-Path -LiteralPath $Target).Path
if (-not (Test-Path -LiteralPath (Join-Path $appRoot 'Genesis.exe') -PathType Leaf)) { throw 'Select an extracted Genesis app folder.' }
$packageRoot = $PSScriptRoot
$descriptors = @('base-update.json','minimax-update.json' | Where-Object { Test-Path -LiteralPath (Join-Path $packageRoot $_) -PathType Leaf })
if ($descriptors.Count -ne 1) { throw 'Expected exactly one release track descriptor.' }
$descriptorName = $descriptors[0]
$packageTrack = $descriptorName -replace '-update\.json$',''
if ($Track -and $Track -cne $packageTrack) { throw 'Bootstrap track mismatch.' }
# Verify the locally unpacked bootstrap inventory before running its Python code.
$seen = @()
foreach ($line in Get-Content -LiteralPath (Join-Path $packageRoot 'BOOTSTRAP.sha256')) {
  if ($line -notmatch '^([a-f0-9]{64})  (updater.py|Bootstrap.ps1|base-update.json|minimax-update.json)$') { throw 'Invalid bootstrap inventory.' }
  $expectedHash = $Matches[1]; $fileName = $Matches[2]
  if ($seen -ccontains $fileName) { throw 'Duplicate bootstrap inventory.' }
  $seen += $fileName
  if ((Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $packageRoot $fileName)).Hash.ToLowerInvariant() -ne $expectedHash) { throw 'Bootstrap digest mismatch.' }
}
if ($seen.Count -ne 3 -or (Compare-Object @('updater.py','Bootstrap.ps1',$descriptorName) $seen -CaseSensitive)) { throw 'Incomplete bootstrap inventory.' }
$release = Get-Content -Raw -LiteralPath (Join-Path $packageRoot $descriptorName) | ConvertFrom-Json
if ($release.track -cne $packageTrack) { throw 'Descriptor track mismatch.' }
$archiveName = $release.package.name
if ($archiveName -cnotmatch ('^Genesis-' + $packageTrack + '-\d+\.\d+\.\d+-\d{8}\.\d{1,14}\.zip$')) { throw 'Invalid archive name.' }
$archive = Join-Path $packageRoot $archiveName
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash.ToLowerInvariant() -ne $release.package.sha256) { throw 'Program ZIP digest mismatch.' }
$python = Join-Path $appRoot 'resources/runtime/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'The existing private Python runtime is required.' }
& $python -I -B (Join-Path $packageRoot 'updater.py') bootstrap --target $appRoot --archive $archive --descriptor (Join-Path $packageRoot $descriptorName)
if ($LASTEXITCODE -ne 0) { throw 'Update not applied. Close Genesis or inspect GenesisUpdates status/backups.' }
Write-Output ('Verified ' + $packageTrack + ' program update applied. Launch the existing Genesis.exe when ready.')
