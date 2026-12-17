import fs from 'node:fs';import path from 'node:path';import crypto from 'node:crypto';import {spawn} from 'node:child_process';import {fileURLToPath} from 'node:url';
import {read,json,digest,owned,unlinked,download,powershell,run} from './io.mjs';
const repository='pronisskor/Genesis_MCP',checks=new Map();
const root=ctx=>owned(ctx.paths.dataRoot,'updates');
function release(ctx){return read(path.join(ctx.configuration.resourcesRoot||ctx.paths.installationRoot,'update-release.json'),{version:'0.1.0',repository});}
export async function restoreInstalledComponents(ctx){
 const {resourcesRoot,packaged}=ctx.configuration;
 if(!packaged||!resourcesRoot)return;
 const {installationRoot,dataRoot,id}=ctx.paths;
 const transaction=read(owned(root(ctx),'transaction.json'),null);
 const installed=release(ctx);
 if(transaction?.schema!==1||transaction.state!=='applied'||!/^[a-f0-9]{32}$/.test(transaction.id)||transaction.installation_id!==id||transaction.release?.version!==installed.version||transaction.release.repository!==repository)return;
 const previous=owned(path.dirname(installationRoot),'.gm-old-'+transaction.id.slice(0,8)+'/resources');
 const previousRelease=read(owned(previous,'update-release.json'),null);
 if(previousRelease?.repository!==repository||!newer(installed.version,previousRelease.version))return;

 // An older updater swaps the whole app directory. Carry forward only the
 // optional files installed inside it, using the new program's pinned manifest.
 const archive='backend/genesis/runtime/resources/minigene-h3-support.zip';
 const source=owned(previous,archive),target=owned(resourcesRoot,archive);
 if(!fs.existsSync(target)&&fs.existsSync(source)){
  const metadata=read(owned(resourcesRoot,'backend/genesis/runtime/resources/minigene-support.json'),null);
  if(metadata?.schema_version===2&&metadata.archive===archive&&fs.statSync(source).size===metadata.bytes){
   const temporary=target+'.'+crypto.randomUUID()+'.tmp';
   try{
    await fs.promises.copyFile(source,temporary,fs.constants.COPYFILE_EXCL);
    if(await digest(temporary)===metadata.sha256)await fs.promises.rename(temporary,target);
   }finally{await fs.promises.rm(temporary,{force:true});}
  }
 }
 const voice='voxcpm2-runtime.json',targetVoice=owned(resourcesRoot,voice);
 if(!fs.existsSync(targetVoice)){
  const previousVoice=read(owned(previous,voice),null),voiceRoot=owned(dataRoot,'tts');
  if(previousVoice?.root===voiceRoot)json(targetVoice,{root:voiceRoot});
 }
}
export function updateStatus(ctx){const installed=release(ctx),record=read(owned(root(ctx),'status.json'),{}),pending=read(owned(root(ctx),'pending.json'),null);return{currentVersion:installed.version,state:checks.has(ctx.paths.dataRoot)?'checking':pending?'downloaded':record.state||'not_checked',availableVersion:pending?.version||null,canCheck:true,repository,automatic:true,detail:record.detail||null};}
function newer(a,b){if(!/^\d+\.\d+\.\d+$/.test(a)||!/^\d+\.\d+\.\d+$/.test(b))return false;const x=a.split('.').map(Number),y=b.split('.').map(Number);for(let i=0;i<3;i++)if(x[i]!==y[i])return x[i]>y[i];return false;}
async function boundedResponse(url,limit=2*1024**2){const response=await fetch(url,{headers:{Accept:'application/vnd.github+json','User-Agent':'Genesis-MCP-Updater'},signal:AbortSignal.timeout(20000)});if(!response.ok)throw Object.assign(Error('UPDATE_CHANNEL_UNAVAILABLE'),{status:response.status,url});let text='';for await(const chunk of response.body){text+=Buffer.from(chunk).toString('utf8');if(text.length>limit)throw Error('UPDATE_MANIFEST_TOO_LARGE');}return JSON.parse(text);}
export async function checkUpdates(ctx){const key=ctx.paths.dataRoot;if(checks.has(key))return checks.get(key).then(()=>updateStatus(ctx));const promise=(async()=>{
  const installed=release(ctx),cache=root(ctx);fs.mkdirSync(cache,{recursive:true});json(owned(cache,'status.json'),{state:'checking',checked_at:new Date().toISOString()});
  try{
   const fixture=installed.validation_only===true&&installed.validation_feed,feed=fixture||`https://api.github.com/repos/${repository}/releases/latest`;
   if(fixture&&!/^http:\/\/127\.0\.0\.1:\d+\//.test(feed))throw Error('INVALID_VALIDATION_FEED');
   let descriptor;if(fixture)descriptor=await boundedResponse(feed);else{const info=await boundedResponse(feed);const asset=info.assets?.find(row=>row.name==='mcp-program-update.json');if(!asset||!asset.browser_download_url?.startsWith(`https://github.com/${repository}/releases/download/`))throw Error('UPDATE_MANIFEST_MISSING');descriptor=await boundedResponse(asset.browser_download_url);}
   if(descriptor.schema_version!==1||descriptor.repository!==repository||descriptor.product!=='com.genesis.mcp'||descriptor.track!=='mcp')throw Error('INVALID_UPDATE_RELEASE');
   if(!newer(descriptor.version,installed.version)){if(descriptor.version===installed.version){json(owned(cache,'status.json'),{state:'current',checked_at:new Date().toISOString()});return updateStatus(ctx);}throw Error('INVALID_UPDATE_RELEASE');}
   if(!fixture&&!descriptor.payload?.url?.startsWith(`https://github.com/${repository}/releases/download/`))throw Error('INVALID_UPDATE_SOURCE');
   const archive=await download(descriptor.payload,owned(cache,'downloads'),{validationOnly:!!fixture});
   json(owned(cache,'pending.json'),{...descriptor,archive,archive_sha256:await digest(archive),validation_only:!!fixture});json(owned(cache,'status.json'),{state:'downloaded',checked_at:new Date().toISOString()});return updateStatus(ctx);
  }catch(error){const unpublished=error.message==='UPDATE_CHANNEL_UNAVAILABLE'&&error.status===404&&error.url===`https://api.github.com/repos/${repository}/releases/latest`;json(owned(cache,'status.json'),{state:unpublished?'not_published':'failed',detail:unpublished?'UPDATE_CHANNEL_NOT_PUBLISHED':error.message,checked_at:new Date().toISOString(),http_status:error.status||null});return updateStatus(ctx);}
 })().finally(()=>checks.delete(key));checks.set(key,promise);return promise.then(()=>updateStatus(ctx));
}
export async function onStart(ctx){if(ctx.configuration.packaged)await checkUpdates(ctx);}
export async function update(args,ctx){if(args.action==='status')return updateStatus(ctx);if(args.action==='check')return checkUpdates(ctx);if(args.action!=='apply')throw Error('INVALID_UPDATE_ACTION');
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
