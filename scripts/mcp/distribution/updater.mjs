import fs from 'node:fs';import path from 'node:path';import crypto from 'node:crypto';import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import {setTimeout as pause} from 'node:timers/promises';
import {read,json,digest,owned,unlinked,download,powershell,run} from './io.mjs';
const repository='pronisskor/Genesis_MCP',productId='com.genesis.mcp',checks=new Map(),downloads=new Map();
const supportArchive='backend/genesis/runtime/resources/minigene-h3-support.zip',voiceConfig='voxcpm2-runtime.json';
// Inspect the physical archive file. Electron's virtual filesystem opens and
// holds a Windows handle if it treats a backup app.asar as an archive.
const physicalFs=process.versions.electron?createRequire(import.meta.url)('original-fs').promises:fs.promises;
const root=ctx=>owned(ctx.paths.dataRoot,'updates');
function release(ctx){return read(path.join(ctx.configuration.resourcesRoot||ctx.paths.installationRoot,'update-release.json'),{version:'0.1.0',repository});}
function appliedUpdate(ctx){
 const {resourcesRoot,packaged}=ctx.configuration;
 if(!packaged||!resourcesRoot)return null;
 const {installationRoot,dataRoot,id}=ctx.paths;
 if(path.basename(installationRoot).toLowerCase()!=='app'||path.relative(owned(installationRoot,'resources'),resourcesRoot))return null;
 const installed=release(ctx);
 const transaction=read(owned(root(ctx),'transaction.json'),null);
 if(installed.repository!==repository||installed.product!==productId||!/^\d+\.\d+\.\d+$/.test(installed.version)||transaction?.schema!==1||transaction.state!=='applied'||
    !/^[a-f0-9]{32}$/.test(transaction.id)||transaction.installation_id!==id||
    typeof transaction.target!=='string'||path.relative(installationRoot,transaction.target)||
    typeof transaction.data_root!=='string'||path.relative(dataRoot,transaction.data_root)||
    transaction.release?.version!==installed.version||transaction.release.repository!==repository||transaction.release.product!==productId)return null;
 return transaction;
}
export async function restoreInstalledComponents(ctx){
 const transaction=appliedUpdate(ctx);
 if(!transaction)return null;
 const {resourcesRoot}=ctx.configuration,{installationRoot,dataRoot}=ctx.paths;
 const backup=owned(path.dirname(installationRoot),'.gm-old-'+transaction.id.slice(0,8));
 if(!fs.existsSync(backup))return transaction.id;
 const previous=owned(backup,'resources');
 const previousRelease=read(owned(previous,'update-release.json'),null);
 if(previousRelease?.repository!==repository||!newer(transaction.release.version,previousRelease.version))return null;

 // An older updater swaps the whole app directory. Carry forward only the
 // optional files installed inside it, using the new program's pinned manifest.
 const source=owned(previous,supportArchive),target=owned(resourcesRoot,supportArchive);
 let archiveReady=true;
 if(!fs.existsSync(target)&&fs.existsSync(source)){
  const metadata=read(owned(resourcesRoot,'backend/genesis/runtime/resources/minigene-support.json'),null);
  archiveReady=false;
  if(metadata?.schema_version===2&&metadata.archive===supportArchive&&fs.statSync(source).size===metadata.bytes){
   const temporary=target+'.'+crypto.randomUUID()+'.tmp';
   try{
    await fs.promises.copyFile(source,temporary,fs.constants.COPYFILE_EXCL);
    if(await digest(temporary)===metadata.sha256){await fs.promises.rename(temporary,target);archiveReady=true;}
   }finally{await fs.promises.rm(temporary,{force:true});}
  }
 }
 const targetVoice=owned(resourcesRoot,voiceConfig);
 if(!fs.existsSync(targetVoice)){
  const previousVoice=read(owned(previous,voiceConfig),null),voiceRoot=owned(dataRoot,'tts');
  if(previousVoice&&previousVoice.root!==voiceRoot)return null;
  if(previousVoice?.root===voiceRoot)json(targetVoice,{root:voiceRoot});
 }
 return archiveReady?transaction.id:null;
}

function helperRunning(ctx,transactionId){
 const ready=read(owned(root(ctx),'helpers/'+transactionId+'.ready.json'),null);
 if(ready?.transaction_id!==transactionId||!Number.isSafeInteger(ready.helper_pid)||ready.helper_pid<=0)return false;
 try{process.kill(ready.helper_pid,0);return true;}catch(error){return error.code!=='ESRCH';}
}

async function verifyPlainUpdateTree(directory){
 if(path.relative(directory,await physicalFs.realpath(directory)))throw Error('LINKED_UPDATE_RESIDUE');
 for(const entry of await physicalFs.readdir(directory,{withFileTypes:true})){
  if(entry.isDirectory())await verifyPlainUpdateTree(path.join(directory,entry.name));
  else if(!entry.isFile())throw Error('LINKED_UPDATE_RESIDUE');
 }
}

async function removeUpdateBackup(backup){
 await verifyPlainUpdateTree(backup);
 // Keep the ownership record readable if an open file prevents cleanup.
 const resources=owned(backup,'resources');
 for(const name of await physicalFs.readdir(backup)){
  if(name!=='resources')await physicalFs.rm(path.join(backup,name),{recursive:true,force:true,maxRetries:2,retryDelay:100});
 }
 for(const name of await physicalFs.readdir(resources)){
  if(name!=='update-release.json')await physicalFs.rm(path.join(resources,name),{recursive:true,force:true,maxRetries:2,retryDelay:100});
 }
 await physicalFs.unlink(owned(resources,'update-release.json'));
 await physicalFs.rmdir(resources);
 await physicalFs.rmdir(backup);
}

export async function cleanupCompletedUpdates(ctx,transactionId,canContinue){
 const transaction=appliedUpdate(ctx);
 if(!transactionId||transaction?.id!==transactionId)return;
 const {installationRoot,dataRoot}=ctx.paths,product=path.dirname(installationRoot),version=transaction.release.version;
 const maintenance=owned(dataRoot,'service/maintenance.json');
 const safeToClean=()=>canContinue()&&!fs.existsSync(maintenance)&&appliedUpdate(ctx)?.id===transactionId;
 // The previous helper can still write its final state after launching the GUI.
 for(let attempt=0;attempt<20&&safeToClean()&&helperRunning(ctx,transactionId);attempt++)await pause(250);
 if(!safeToClean()||helperRunning(ctx,transactionId))return;

 for(const entry of await fs.promises.readdir(product,{withFileTypes:true})){
  if(!safeToClean())return;
  const match=/^\.gm-update-([a-f0-9]{8})$/.exec(entry.name);
  if(!entry.isDirectory()||!match)continue;
  try{
   const stage=owned(product,entry.name),backup=owned(product,'.gm-old-'+match[1]);
   const entries=await fs.promises.readdir(stage);
   if(entries.length!==1||entries[0]!=='PROGRAM.json')continue;
   const manifestFile=owned(stage,'PROGRAM.json');
   if(!(await fs.promises.lstat(manifestFile)).isFile())continue;
   const manifest=read(manifestFile,null);
   if(manifest?.schema_version!==1||manifest.product!==productId||manifest.repository!==repository||
      (manifest.version!==version&&!newer(version,manifest.version))||
      (match[1]===transactionId.slice(0,8)&&manifest.version!==version))continue;
   if(fs.existsSync(backup)){
    const resources=owned(backup,'resources');
    const previous=read(owned(resources,'update-release.json'),null);
    if(previous?.product!==productId||previous.repository!==repository||!newer(manifest.version,previous.version)||!safeToClean())continue;
    const onlyCopy=[supportArchive,voiceConfig].some(name=>fs.existsSync(owned(resources,name))&&!fs.existsSync(owned(ctx.configuration.resourcesRoot,name)));
    if(onlyCopy)continue;
    await removeUpdateBackup(backup);
   }
   // Keep the stage manifest until the backup has been removed, so a locked
   // backup can be identified and retried on the next startup.
   if(!safeToClean())return;
   await fs.promises.unlink(manifestFile);
   await fs.promises.rmdir(stage);
  }catch{ /* An unverified or locked folder is left for a later launch. */ }
 }
}
function availableUpdate(ctx){
 const cache=root(ctx),installed=release(ctx),valid=row=>row?.product===productId&&row.repository===repository&&newer(row.version,installed.version);
 const available=read(owned(cache,'available.json'),null),pending=read(owned(cache,'pending.json'),null);
 if(valid(available)&&(!valid(pending)||newer(available.version,pending.version)))return available;
 return valid(pending)?pending:valid(available)?available:null;
}
export function updateStatus(ctx){
 const cache=root(ctx),record=read(owned(cache,'status.json'),{}),available=availableUpdate(ctx),pending=read(owned(cache,'pending.json'),null);
 const state=checks.has(ctx.paths.dataRoot)?'checking':downloads.has(ctx.paths.dataRoot)?'downloading':record.state==='failed'?'failed':available?(pending?.version===available.version?'downloaded':'available'):['checking','downloading','available','downloaded'].includes(record.state)?'not_checked':record.state||'not_checked';
 return{currentVersion:release(ctx).version,state,availableVersion:available?.version||null,canCheck:true,repository,automatic:false,progress:state==='downloading'?record.progress||0:null,detail:record.detail||null};
}
function newer(a,b){if(!/^\d+\.\d+\.\d+$/.test(a)||!/^\d+\.\d+\.\d+$/.test(b))return false;const x=a.split('.').map(Number),y=b.split('.').map(Number);for(let i=0;i<3;i++)if(x[i]!==y[i])return x[i]>y[i];return false;}
async function boundedResponse(url,limit=2*1024**2){const response=await fetch(url,{headers:{Accept:'application/vnd.github+json','User-Agent':'Genesis-MCP-Updater'},signal:AbortSignal.timeout(20000)});if(!response.ok)throw Object.assign(Error('UPDATE_CHANNEL_UNAVAILABLE'),{status:response.status,url});let text='';for await(const chunk of response.body){text+=Buffer.from(chunk).toString('utf8');if(text.length>limit)throw Error('UPDATE_MANIFEST_TOO_LARGE');}return JSON.parse(text);}
export async function checkUpdates(ctx){const key=ctx.paths.dataRoot;if(checks.has(key))return checks.get(key).then(()=>updateStatus(ctx));const promise=(async()=>{
  const installed=release(ctx),cache=root(ctx);fs.mkdirSync(cache,{recursive:true});json(owned(cache,'status.json'),{state:'checking',checked_at:new Date().toISOString()});
  try{
   const fixture=installed.validation_only===true&&installed.validation_feed,feed=fixture||`https://api.github.com/repos/${repository}/releases/latest`;
   if(fixture&&!/^http:\/\/127\.0\.0\.1:\d+\//.test(feed))throw Error('INVALID_VALIDATION_FEED');
   let descriptor;if(fixture)descriptor=await boundedResponse(feed);else{const info=await boundedResponse(feed);const asset=info.assets?.find(row=>row.name==='mcp-program-update.json');if(!asset||!asset.browser_download_url?.startsWith(`https://github.com/${repository}/releases/download/`))throw Error('UPDATE_MANIFEST_MISSING');descriptor=await boundedResponse(asset.browser_download_url);}
   if(descriptor.schema_version!==1||descriptor.repository!==repository||descriptor.product!=='com.genesis.mcp'||descriptor.track!=='mcp')throw Error('INVALID_UPDATE_RELEASE');
   if(!newer(descriptor.version,installed.version)){json(owned(cache,'status.json'),{state:'current',checked_at:new Date().toISOString()});return;}
   if(!fixture&&!descriptor.payload?.url?.startsWith(`https://github.com/${repository}/releases/download/`))throw Error('INVALID_UPDATE_SOURCE');
   if(!Number.isSafeInteger(descriptor.payload?.bytes)||descriptor.payload.bytes<=0||!/^[a-f0-9]{64}$/.test(descriptor.payload.sha256))throw Error('INVALID_UPDATE_RELEASE');
   json(owned(cache,'available.json'),{...descriptor,validation_only:!!fixture});
   json(owned(cache,'status.json'),{state:'available',checked_at:new Date().toISOString()});
  }catch(error){const unpublished=error.message==='UPDATE_CHANNEL_UNAVAILABLE'&&error.status===404&&error.url===`https://api.github.com/repos/${repository}/releases/latest`;json(owned(cache,'status.json'),{state:unpublished?'not_published':'failed',detail:unpublished?'UPDATE_CHANNEL_NOT_PUBLISHED':error.message,checked_at:new Date().toISOString(),http_status:error.status||null});return updateStatus(ctx);}
 })().finally(()=>checks.delete(key));checks.set(key,promise);return promise.then(()=>updateStatus(ctx));
}
// Checking or downloading updates is initiated only from App information.
export async function onStart(_ctx){}
async function downloadUpdate(ctx){
 const key=ctx.paths.dataRoot;if(downloads.has(key))return downloads.get(key);
 const work=(async()=>{
  const descriptor=availableUpdate(ctx);if(!descriptor)throw Error('UPDATE_NOT_AVAILABLE');
  const cache=root(ctx),pending=read(owned(cache,'pending.json'),null);
  if(pending?.version===descriptor.version&&pending.archive)return;
  if(await ctx.busy())throw Error('SERVICE_DRAINING');
  json(owned(cache,'status.json'),{state:'downloading',progress:0});
  let last=0;
  try{
   const archive=await download(descriptor.payload,owned(cache,'downloads'),{validationOnly:!!descriptor.validation_only,progress:value=>{
    if(Date.now()-last<250&&value<1)return;last=Date.now();
    json(owned(cache,'status.json'),{state:'downloading',progress:Math.min(99,Math.round(value*100))});
   }});
   json(owned(cache,'pending.json'),{...descriptor,archive,archive_sha256:await digest(archive)});
   json(owned(cache,'status.json'),{state:'downloaded'});
  }catch(error){json(owned(cache,'status.json'),{state:'failed',detail:error.message});throw error;}
 })().finally(()=>downloads.delete(key));downloads.set(key,work);return work;
}
export async function update(args,ctx){if(args.action==='status')return updateStatus(ctx);if(args.action==='check')return checkUpdates(ctx);if(args.action!=='apply')throw Error('INVALID_UPDATE_ACTION');
 await downloadUpdate(ctx);
 const cache=root(ctx),pending=read(owned(cache,'pending.json'),null);if(!pending)return{action:'continue'};
 const installed=release(ctx);if(pending.repository!==repository||pending.product!=='com.genesis.mcp'||!newer(pending.version,installed.version)||await digest(unlinked(pending.archive))!==pending.archive_sha256||pending.archive_sha256!==pending.payload.sha256)throw Error('UPDATE_INTEGRITY_FAILED');
 const transaction=crypto.randomBytes(16).toString('hex'),record={owner_pid:process.pid,transaction_id:transaction};
 const helperSource=fileURLToPath(new URL('./update-helper.ps1',import.meta.url)),helperHash=await digest(helperSource),helper=owned(cache,'helpers/'+helperHash+'.ps1');fs.mkdirSync(path.dirname(helper),{recursive:true});if(!fs.existsSync(helper))fs.copyFileSync(helperSource,helper);if(await digest(helper)!==helperHash)throw Error('UPDATE_HELPER_CHANGED');
 const journal=owned(cache,'transaction.json');await ctx.drainForUpdate(record);
 try{
  json(journal,{schema:1,state:'waiting',id:transaction,target:ctx.paths.installationRoot,data_root:ctx.paths.dataRoot,installation_id:ctx.paths.id,broker_pid:process.pid,...record,release:pending,helper,helper_sha256:helperHash});
  const launcher=fileURLToPath(new URL('./start-helper.ps1',import.meta.url));await run(powershell(),['-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',launcher,'-Helper',helper,'-Journal',journal],{env:{GENESIS_MCP_DATA_ROOT:ctx.paths.dataRoot}});
  const ready=owned(cache,'helpers/'+transaction+'.ready.json'),deadline=Date.now()+30000;let started=false;while(Date.now()<deadline){const value=read(ready,null);if(value?.transaction_id===transaction&&Number.isSafeInteger(value.helper_pid)){try{process.kill(value.helper_pid,0);started=true;break}catch{}}await new Promise(resolve=>setTimeout(resolve,100));}
  if(!started)throw Error('UPDATE_HELPER_NOT_READY');return{action:'exit',version:pending.version};
 }catch(error){await ctx.abortUpdate(record);throw error;}
}
