param([Parameter(Mandatory=$true)][string]$Archive,[Parameter(Mandatory=$true)][string]$Destination,[long]$MaximumBytes=17179869184,[int]$MaximumFiles=100000,[ValidateSet('all','node')][string]$Only='all')
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$targetRoot=[IO.Path]::GetFullPath($Destination).TrimEnd('\')
if(-not(Test-Path -LiteralPath $targetRoot -PathType Container)){throw 'Destination must already exist'}
$zip=[IO.Compression.ZipFile]::OpenRead([IO.Path]::GetFullPath($Archive))
try{
 $seen=New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
 [long]$total=0
 if($zip.Entries.Count -gt $MaximumFiles){throw 'Archive file count exceeded'}
 foreach($entry in $zip.Entries){
  $name=$entry.FullName
  if($name.EndsWith('/')){continue}
  if($name.Length -gt 220 -or $name -match '[\\:\x00-\x1f<>"|?*]' -or $name.StartsWith('/') -or -not $seen.Add($name)){throw 'Invalid archive member'}
  foreach($part in $name.Split('/')){if($part -in @('','.','..') -or $part -match '[ .]$' -or $part -match '^(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)'){throw 'Invalid archive path'}}
  if((($entry.ExternalAttributes -shr 16) -band 61440) -eq 40960){throw 'Archive links are forbidden'}
  $total+=$entry.Length
  if($total -gt $MaximumBytes){throw 'Archive expansion exceeded'}
  if($Only -eq 'node' -and $name -notmatch '^node-v24\.24\.0-win-x64/(node\.exe|LICENSE)$'){continue}
  $target=[IO.Path]::GetFullPath((Join-Path $targetRoot $name))
  if(-not $target.StartsWith($targetRoot+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Archive path escaped'}
  $parent=[IO.Path]::GetDirectoryName($target)
  [IO.Directory]::CreateDirectory($parent) | Out-Null
  for($at=$parent;$at.Length -ge $targetRoot.Length;$at=[IO.Path]::GetDirectoryName($at)){if(([IO.File]::GetAttributes($at) -band [IO.FileAttributes]::ReparsePoint) -ne 0){throw 'Linked destination'};if($at -eq $targetRoot){break}}
  $input=$entry.Open();$output=[IO.File]::Open($target,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write)
  try{$input.CopyTo($output)}finally{$output.Dispose();$input.Dispose()}
 }
}finally{$zip.Dispose()}
