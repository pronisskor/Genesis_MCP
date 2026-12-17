param([Parameter(Mandatory=$true)][string]$Source,[Parameter(Mandatory=$true)][string]$Destination)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.IO.Compression
$root=[IO.Path]::GetFullPath($Source).TrimEnd('\')
$zip=[IO.Compression.ZipFile]::Open([IO.Path]::GetFullPath($Destination),[IO.Compression.ZipArchiveMode]::Create)
try{Get-ChildItem -LiteralPath $root -File -Recurse | Sort-Object FullName | ForEach-Object {
 if(($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0){throw 'Linked packaging input'}
 $name=$_.FullName.Substring($root.Length+1).Replace('\','/')
 [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip,$_.FullName,$name,[IO.Compression.CompressionLevel]::Optimal) | Out-Null
}}finally{$zip.Dispose()}
