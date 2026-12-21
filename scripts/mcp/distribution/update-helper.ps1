param([Parameter(Mandatory=$true)][string]$Journal,[switch]$Recover,[switch]$Installer,[switch]$ShowProgress)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
function Read-Json($file){Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json}
function Save-State($state){
 $script:transaction.state=$state
 $temporary=$Journal+'.'+[Guid]::NewGuid().ToString('N')+'.tmp'
 try{
  [IO.File]::WriteAllText($temporary,($script:transaction | ConvertTo-Json -Depth 40),[Text.UTF8Encoding]::new($false))
  for($attempt=0;;$attempt++){
   try{[IO.File]::Replace($temporary,$Journal,[NullString]::Value);break}
   catch [IO.IOException]{if($attempt -ge 20){throw};Start-Sleep -Milliseconds 100}
  }
 }finally{if([IO.File]::Exists($temporary)){[IO.File]::Delete($temporary)}}
}
function Open-UpdateWindow($state,$language){
 $runspace=[RunspaceFactory]::CreateRunspace()
 $runspace.ApartmentState='STA';$runspace.ThreadOptions='ReuseThread';$runspace.Open()
 $worker=[PowerShell]::Create();$worker.Runspace=$runspace
 $null=$worker.AddScript({param($state,$language)
  Add-Type -AssemblyName System.Windows.Forms
  Add-Type -AssemblyName System.Drawing
  Add-Type -Name UpdateWindow -Namespace Genesis -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("user32.dll")]
public static extern bool ShowWindow(System.IntPtr handle, int command);
'@
  $en=$language -eq 'en'
  $form=[Windows.Forms.Form]::new()
  $form.Text=if($en){'Genesis MCP Update'}else{'Genesis MCP 업데이트'}
  $form.StartPosition='CenterScreen';$form.FormBorderStyle='FixedDialog'
  $form.MaximizeBox=$false;$form.MinimizeBox=$false;$form.ControlBox=$false
  $form.ClientSize=[Drawing.Size]::new(400,136)
  $label=[Windows.Forms.Label]::new()
  $label.SetBounds(20,16,360,54)
  $label.Text=if($en){"Applying the update.`nGenesis will reopen when it finishes."}else{"업데이트를 적용하고 있습니다.`n완료되면 Genesis가 자동으로 열립니다."}
  $bar=[Windows.Forms.ProgressBar]::new()
  $bar.SetBounds(20,82,360,16);$bar.Style='Marquee'
  $form.Controls.AddRange(@($label,$bar))
  $timer=[Windows.Forms.Timer]::new();$timer.Interval=250
  $form.Add_Shown({
   # The PowerShell host is hidden. Reveal the form after the host's initial show state has been consumed.
   $null=$form.BeginInvoke([Action]{[Genesis.UpdateWindow]::ShowWindow($form.Handle,5) | Out-Null;$form.Activate();$state.Visible=$true})
   $timer.Start()
  })
  $form.Add_FormClosing({param($sender,$event) if(!$state.Done -and $event.CloseReason -eq 'UserClosing'){$event.Cancel=$true}})
  $timer.Add_Tick({
   if(!$state.Done){return}
   $seconds=([DateTime]::UtcNow-$state.FinishedAt).TotalSeconds
   if($state.RestartPid){
    $child=Get-Process -Id $state.RestartPid -ErrorAction SilentlyContinue
    if(($child -and $child.MainWindowHandle -ne [IntPtr]::Zero) -or $seconds -ge 10){$form.Close()}
   }else{
    $bar.Visible=$false;$form.ControlBox=$true
    $label.Text=if($en){'The update did not finish. Open Genesis again to retry.'}else{'업데이트를 마치지 못했습니다. Genesis를 다시 실행해 주세요.'}
    if($seconds -ge 12){$form.Close()}
   }
  })
  try{[Windows.Forms.Application]::Run($form)}finally{$timer.Dispose();$form.Dispose()}
 }).AddArgument($state).AddArgument($language)
 return @{Worker=$worker;Runspace=$runspace;Work=$worker.BeginInvoke()}
}
function No-Links($file){for($at=[IO.Path]::GetFullPath($file);$at;$at=[IO.Path]::GetDirectoryName($at)){if((Test-Path -LiteralPath $at) -and (([IO.File]::GetAttributes($at) -band [IO.FileAttributes]::ReparsePoint) -ne 0)){throw 'Linked update path'}}}
function Hash($file){$stream=[IO.File]::OpenRead([IO.Path]::GetFullPath($file));$algorithm=[Security.Cryptography.SHA256]::Create();try{([BitConverter]::ToString($algorithm.ComputeHash($stream))).Replace('-','').ToLowerInvariant()}finally{$algorithm.Dispose();$stream.Dispose()}}
$transaction=Read-Json $Journal
if($Installer -and $transaction.source -ne 'installer'){throw 'Wrong update source'}
$target=[IO.Path]::GetFullPath($transaction.target).TrimEnd('\');$product=[IO.Path]::GetDirectoryName($target);$cache=[IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($Journal))
if($transaction.schema -ne 1 -or $transaction.id -notmatch '^[a-f0-9]{32}$' -or [IO.Path]::GetFileName($target) -ne 'app'){throw 'Invalid owned program root'}
No-Links $target;No-Links $cache
$stage=Join-Path $product ('.gm-update-'+$transaction.id.Substring(0,8));$backup=Join-Path $product ('.gm-old-'+$transaction.id.Substring(0,8))
$identityRoot=$target;if($Recover -and -not(Test-Path -LiteralPath $target) -and (Test-Path -LiteralPath $backup)){$identityRoot=$backup}
$installed=Read-Json (Join-Path $identityRoot 'resources/update-release.json')
if($installed.repository -ne 'pronisskor/Genesis_MCP' -or $transaction.release.repository -ne $installed.repository -or $transaction.release.product -ne 'com.genesis.mcp'){throw 'Wrong update product'}
foreach($candidate in @($stage,$backup)){if(-not [IO.Path]::GetFullPath($candidate).StartsWith($product+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Update root escaped'};No-Links $candidate}
$ready=Join-Path $cache ('helpers/'+$transaction.id+'.ready.json')
$maintenance=Join-Path $transaction.data_root 'service/maintenance.json'
$window=$null;$mutex=$null;$locked=$false
$progress=[hashtable]::Synchronized(@{Visible=$false;Done=$false;FinishedAt=[DateTime]::MinValue;RestartPid=0})
try{
if($ShowProgress -and !$Installer -and !$Recover){
 $language='ko'
 try{$language=(Read-Json (Join-Path $transaction.data_root 'app-preferences.json')).language}catch{}
 try{
  $window=Open-UpdateWindow $progress $language
  $deadline=[DateTime]::UtcNow.AddSeconds(3)
  while(!$progress.Visible -and !$window.Work.IsCompleted -and [DateTime]::UtcNow -lt $deadline){Start-Sleep -Milliseconds 40}
 }catch{Write-Warning 'Genesis update window could not be shown.'}
}
@{schema=1;helper_pid=$PID;transaction_id=$transaction.id} | ConvertTo-Json -Compress | Set-Content -LiteralPath $ready -Encoding UTF8
if(!$Installer){
 $deadline=[DateTime]::UtcNow.AddSeconds(150)
 while((Get-Process -Id $transaction.broker_pid -ErrorAction SilentlyContinue) -and [DateTime]::UtcNow -lt $deadline){Start-Sleep -Milliseconds 200}
 if(Get-Process -Id $transaction.broker_pid -ErrorAction SilentlyContinue){Save-State 'aborted_busy';exit 2}
}
$normalized=$target.ToLowerInvariant();$bytes=[Text.Encoding]::UTF8.GetBytes($normalized);$hasher=[Security.Cryptography.SHA256]::Create();$key=([BitConverter]::ToString($hasher.ComputeHash($bytes))).Replace('-','').ToLowerInvariant();$hasher.Dispose()
$mutex=New-Object Threading.Mutex($false,('Global\GenesisBackendLease-'+$key))
 try{$locked=$mutex.WaitOne(0)}catch [Threading.AbandonedMutexException]{$locked=$true}
 if(-not $locked){Save-State 'aborted_busy';exit 2}
 $owner=Read-Json $maintenance
 if($owner.installation_id -ne $transaction.installation_id -or $owner.transaction_id -ne $transaction.transaction_id -or $owner.owner_pid -ne $transaction.owner_pid){throw 'Maintenance owner differs'}
 if($Recover){
  if((Test-Path -LiteralPath $target) -and (Read-Json (Join-Path $target 'resources/update-release.json')).version -eq $transaction.release.version){
   $manifest=Read-Json (Join-Path $stage 'PROGRAM.json')
   foreach($row in $manifest.files.PSObject.Properties){if(-not $row.Name.StartsWith('app/')){throw 'Recovery inventory boundary'};$relative=$row.Name.Substring(4);if($relative -match '[\\:]|(^|/)\.\.(/|$)'){throw 'Recovery inventory path'};if((Hash (Join-Path $target $relative)) -ne $row.Value){throw 'Recovery inventory mismatch'}}
   Save-State 'applied';if(Test-Path -LiteralPath (Join-Path $cache 'pending.json')){Remove-Item -LiteralPath (Join-Path $cache 'pending.json')}
  }else{
   if(Test-Path -LiteralPath $backup){if(Test-Path -LiteralPath $target){$quarantine=Join-Path $product ('.failed-'+$transaction.id);Move-Item -LiteralPath $target -Destination $quarantine};Move-Item -LiteralPath $backup -Destination $target}
   Save-State 'rolled_back'
  }
  Remove-Item -LiteralPath $maintenance;exit 0
 }
 if((Hash $transaction.release.archive) -ne $transaction.release.archive_sha256){throw 'Update archive changed'}
 Save-State 'extracting';[IO.Directory]::CreateDirectory($stage) | Out-Null
 $archive=[IO.Compression.ZipFile]::OpenRead($transaction.release.archive);$seen=New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase);[long]$total=0
 try{foreach($entry in $archive.Entries){$name=$entry.FullName;if($name.EndsWith('/')){continue};if($name.Length -gt 220 -or $name -match '[\\:\x00-\x1f<>"|?*]' -or $name.StartsWith('/') -or -not $seen.Add($name)){throw 'Invalid update member'};foreach($part in $name.Split('/')){if($part -in @('','.','..') -or $part -match '[ .]$' -or $part -match '^(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)'){throw 'Invalid update path'}};$total+=$entry.Length;if($total -gt 2147483648 -or $seen.Count -gt 30000 -or (($entry.ExternalAttributes -shr 16) -band 61440) -eq 40960){throw 'Update archive limit'};$file=[IO.Path]::GetFullPath((Join-Path $stage $name));if(-not $file.StartsWith($stage+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Update escaped'};[IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($file))|Out-Null;$input=$entry.Open();$output=[IO.File]::Open($file,[IO.FileMode]::CreateNew);try{$input.CopyTo($output)}finally{$output.Dispose();$input.Dispose()}}}finally{$archive.Dispose()}
 $manifest=Read-Json (Join-Path $stage 'PROGRAM.json')
 if($manifest.product -ne 'com.genesis.mcp' -or $manifest.version -ne $transaction.release.version){throw 'Program identity differs'}
 $expected=@($manifest.files.PSObject.Properties)
 if($seen.Count -ne $expected.Count+1){throw 'Program inventory differs'}
 foreach($row in $expected){if(-not $seen.Contains($row.Name)){throw 'Program inventory path invalid'};$file=Join-Path $stage $row.Name;if((Hash $file) -ne $row.Value){throw 'Program file changed'}}
 $newApp=Join-Path $stage 'app';if(-not(Test-Path -LiteralPath (Join-Path $newApp 'Genesis.exe'))){throw 'Program executable missing'}
 # Preserve program-local configuration after verifying the shipped inventory.
 foreach($file in @('startup.json','installation.json')){
  $source=Join-Path $target $file
  if(!(Test-Path -LiteralPath $source -PathType Leaf)){continue}
  No-Links $source
  if((Get-Item -LiteralPath $source).Length -gt 65536 -or (Read-Json $source).schema_version -ne 1){throw 'Invalid installed program settings'}
  $destination=Join-Path $newApp $file
  Copy-Item -LiteralPath $source -Destination $destination -Force
  $name='app/'+$file;$sha=Hash $destination;$entry=$manifest.files.PSObject.Properties[$name]
  if($entry){$entry.Value=$sha}else{$manifest.files | Add-Member -NotePropertyName $name -NotePropertyValue $sha}
 }
 $manifest | ConvertTo-Json -Depth 40 | Set-Content -LiteralPath (Join-Path $stage 'PROGRAM.json') -Encoding UTF8
 Save-State 'prepared';Move-Item -LiteralPath $target -Destination $backup;Save-State 'old_moved';Move-Item -LiteralPath $newApp -Destination $target
 $pending=Join-Path $cache 'pending.json'
 if(Test-Path -LiteralPath $pending){
  $savedVersion=$null
  if($Installer){try{$savedVersion=[version](Read-Json $pending).version}catch{}}
  if(!$savedVersion -or $savedVersion -le [version]$manifest.version){Remove-Item -LiteralPath $pending}
 }
 @{state='current';applied_version=$manifest.version} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $cache 'status.json') -Encoding UTF8
 Save-State 'applied'
 Remove-Item -LiteralPath $maintenance
 if($Installer){exit 0}
 try{
  $restarted=Start-Process -FilePath (Join-Path $target 'Genesis.exe') -WorkingDirectory $target -WindowStyle Hidden -PassThru
  $progress.RestartPid=$restarted.Id
  $transaction | Add-Member -NotePropertyName restarted_pid -NotePropertyValue $restarted.Id -Force
  Save-State 'applied'
 }catch{Write-Warning 'The installed update was retained. Automatic restart reporting failed.'}
}catch{
 $transaction | Add-Member -NotePropertyName error -NotePropertyValue $_.Exception.Message -Force
 if(Test-Path -LiteralPath $backup){if(Test-Path -LiteralPath $target){$failed=Join-Path $product ('.failed-'+$transaction.id);Move-Item -LiteralPath $target -Destination $failed};Move-Item -LiteralPath $backup -Destination $target;Save-State 'rolled_back';if(Test-Path -LiteralPath $maintenance){Remove-Item -LiteralPath $maintenance}}
 elseif($Installer){Save-State 'rolled_back'}else{Save-State 'failed'}
 exit 1
}finally{
 if($locked){$mutex.ReleaseMutex()}
 if($mutex){$mutex.Dispose()}
 if($window){
  $progress.FinishedAt=[DateTime]::UtcNow
  $progress.Done=$true
  try{
   if(!$window.Work.AsyncWaitHandle.WaitOne(16000)){$window.Worker.Stop()}
   else{$null=$window.Worker.EndInvoke($window.Work)}
  }catch{}finally{$window.Worker.Dispose();$window.Runspace.Dispose()}
 }
}
