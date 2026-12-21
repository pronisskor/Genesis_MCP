param([Parameter(Mandatory=$true)][string]$Helper,[Parameter(Mandatory=$true)][string]$Journal)
$ErrorActionPreference='Stop'
# Shell launch gives the helper its own lifetime when the Electron broker exits.
$arguments=@('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',('"'+$Helper+'"'),'-Journal',('"'+$Journal+'"'),'-ShowProgress')
$workingDirectory=[IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($Journal))
$started=Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -ArgumentList $arguments -WorkingDirectory $workingDirectory -WindowStyle Hidden -PassThru
@{helper_pid=$started.Id} | ConvertTo-Json -Compress | Write-Output
