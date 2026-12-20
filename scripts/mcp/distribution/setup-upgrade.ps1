param(
 [Parameter(Mandatory=$true)][string]$InstallRoot,
 [Parameter(Mandatory=$true)][string]$Archive,
 [Parameter(Mandatory=$true)][string]$ArchiveSHA256,
 [Parameter(Mandatory=$true)][string]$Version
)
$ErrorActionPreference='Stop'

function No-Links($file){
 for($at=[IO.Path]::GetFullPath($file);$at;$at=[IO.Path]::GetDirectoryName($at)){
  if((Test-Path -LiteralPath $at) -and ([IO.File]::GetAttributes($at) -band [IO.FileAttributes]::ReparsePoint)){throw 'INSTALL_LINKED_PATH'}
 }
}
function Read-Json($file){No-Links $file;Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json}
function Write-Json($file,$value){No-Links $file;$value | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath $file -Encoding UTF8}
function Hash($file){
 $stream=[IO.File]::OpenRead($file);$algorithm=[Security.Cryptography.SHA256]::Create()
 try{([BitConverter]::ToString($algorithm.ComputeHash($stream))).Replace('-','').ToLowerInvariant()}
 finally{$algorithm.Dispose();$stream.Dispose()}
}
function Read-DataRoot($file,$fallback){
 if(!(Test-Path -LiteralPath $file -PathType Leaf)){return $fallback}
 $value=Read-Json $file
 if($value.schema_version -ne 1){throw 'INSTALL_INVALID_CONFIGURATION'}
 if($null -eq $value.data_root){return $fallback}
 if($value.data_root -isnot [string] -or [string]::IsNullOrWhiteSpace($value.data_root)){throw 'INSTALL_INVALID_CONFIGURATION'}
 if([IO.Path]::IsPathRooted($value.data_root)){return [IO.Path]::GetFullPath($value.data_root)}
 return [IO.Path]::GetFullPath((Join-Path ([IO.Path]::GetDirectoryName($file)) $value.data_root))
}
function Assert-Closed($file,$service,$installationId){
 if(Get-Process -Name Genesis -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $file}){throw 'INSTALL_APP_RUNNING'}
 foreach($name in @('launch.lock','backend.json')){
  $record=Join-Path $service $name
  if(!(Test-Path -LiteralPath $record -PathType Leaf)){continue}
  $owner=Read-Json $record
  if($owner.installation_id -eq $installationId -and $owner.pid -gt 0 -and (Get-Process -Id $owner.pid -ErrorAction SilentlyContinue)){throw 'INSTALL_APP_RUNNING'}
 }
}

$created=$false;$journalWritten=$false;$result=1
$temporary=[IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($Archive))
try{
 $root=[IO.Path]::GetFullPath($InstallRoot).TrimEnd('\');$app=Join-Path $root 'app';$exe=Join-Path $app 'Genesis.exe'
 No-Links $exe;No-Links $Archive
 $installed=Read-Json (Join-Path $app 'resources/update-release.json')
 if($installed.repository -ne 'pronisskor/Genesis_MCP' -or $installed.product -ne 'com.genesis.mcp' -or $installed.track -ne 'mcp' -or
    $Version -notmatch '^\d+\.\d+\.\d+$' -or $installed.version -notmatch '^\d+\.\d+\.\d+$' -or [version]$Version -le [version]$installed.version -or
    $ArchiveSHA256 -notmatch '^[a-f0-9]{64}$'){throw 'INSTALL_WRONG_UPGRADE'}
 $hash=[Security.Cryptography.SHA256]::Create()
 try{$installationId=([BitConverter]::ToString($hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($app.ToLowerInvariant())))).Replace('-','').Substring(0,24).ToLowerInvariant()}
 finally{$hash.Dispose()}
 $fallback=Read-DataRoot (Join-Path $root 'mcp-installation.json') (Join-Path $env:LOCALAPPDATA ('GenesisMCP/'+$installationId))
 $data=Read-DataRoot (Join-Path $app 'startup.json') $fallback
 if($env:GENESIS_MCP_DATA_ROOT){$data=[IO.Path]::GetFullPath($env:GENESIS_MCP_DATA_ROOT)}
 $data=$data.TrimEnd('\')
 if($data -eq $app -or $data.StartsWith($app+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'INSTALL_INVALID_CONFIGURATION'}
 $service=Join-Path $data 'service';$cache=Join-Path $data 'updates';$helpers=Join-Path $cache 'helpers'
 $maintenance=Join-Path $service 'maintenance.json';$journal=Join-Path $cache 'transaction.json';$setup=Join-Path $data 'setup/transaction.json'
 foreach($file in @($service,$helpers,$maintenance,$journal,$setup)){No-Links $file}
 Assert-Closed $exe $service $installationId
 if((Test-Path -LiteralPath $maintenance) -or ((Test-Path -LiteralPath $journal) -and (Read-Json $journal).state -notin @('applied','rolled_back','aborted_busy')) -or
    ((Test-Path -LiteralPath $setup) -and (Read-Json $setup).state -eq 'prepared')){throw 'INSTALL_UPDATE_PENDING'}
 [IO.Directory]::CreateDirectory($helpers)|Out-Null;[IO.Directory]::CreateDirectory($service)|Out-Null
 $id=[guid]::NewGuid().ToString('N');$owner=@{schema=1;installation_id=$installationId;owner_pid=$PID;transaction_id=$id}
 $stream=[IO.File]::Open($maintenance,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None);$created=$true
 try{$bytes=[Text.Encoding]::UTF8.GetBytes(($owner | ConvertTo-Json -Compress));$stream.Write($bytes,0,$bytes.Length)}finally{$stream.Dispose()}
 Assert-Closed $exe $service $installationId

 $source=Join-Path $PSScriptRoot 'update-helper.ps1';No-Links $source
 $helperHash=Hash $source
 $helper=Join-Path $helpers ($helperHash+'.ps1');No-Links $helper
 if(!(Test-Path -LiteralPath $helper)){[IO.File]::Copy($source,$helper)}
 if((Hash $helper) -ne $helperHash){throw 'INSTALL_INVALID_HELPER'}
 $transaction=$owner.Clone()
 $transaction.id=$id;$transaction.target=$app;$transaction.data_root=$data;$transaction.broker_pid=$PID
 $transaction.state='waiting';$transaction.source='installer';$transaction.helper=$helper;$transaction.helper_sha256=$helperHash
 $transaction.release=@{schema_version=1;product='com.genesis.mcp';track='mcp';repository='pronisskor/Genesis_MCP';version=$Version;archive=$Archive;archive_sha256=$ArchiveSHA256}
 Write-Json $journal $transaction;$journalWritten=$true
 & (Join-Path $PSHOME 'powershell.exe') -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $helper -Journal $journal -Installer
 if($LASTEXITCODE -ne 0){throw 'INSTALL_UPGRADE_FAILED'}
 $result=0
}catch{
 $_.Exception.Message | Set-Content -LiteralPath (Join-Path $temporary 'upgrade-error.txt') -Encoding UTF8
}finally{
 if($created -and (Test-Path -LiteralPath $maintenance) -and (
  !$journalWritten -or (Read-Json $journal).state -in @('applied','rolled_back','aborted_busy') -or
  ((Read-Json $journal).state -in @('waiting','extracting') -and (Test-Path -LiteralPath $exe))
 )){
  if($journalWritten -and (Read-Json $journal).state -in @('waiting','extracting')){$transaction.state='rolled_back';Write-Json $journal $transaction}
  No-Links $maintenance
  if((Read-Json $maintenance).transaction_id -eq $id){Remove-Item -LiteralPath $maintenance}
 }
}
exit $result
