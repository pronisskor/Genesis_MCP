import fs from 'node:fs';import path from 'node:path';import crypto from 'node:crypto';import {fileURLToPath} from 'node:url';
import {setTimeout as delay} from 'node:timers/promises';
import {digest,owned,unlinked,json,read,space,download,extract,removeOwn,run} from './io.mjs';
import {voiceReferenceWheels,voiceReferenceReady,stageVoiceReference,publishVoiceReference} from './voice-reference.mjs';
const catalogFile=fileURLToPath(new URL('./catalog.json',import.meta.url));
const titles={'common-runtime':'기본 실행환경','mcp-node':'MCP 연결 도구',video:'MiniMax H3 영상',image:'Z-Image 이미지',voice:'VoxCPM 음성',music:'ACE-Step 노래',hyperframes:'HyperFrames 편집',editing:'HyperFrames 편집',upscale:'업스케일',cut:'기존 컷 편집',asr:'자동 음성 인식'};
const instances=new Map(),aliases=f=>f==='editing'?'hyperframes':f;
export const loadCatalog=()=>read(catalogFile);
function instance(ctx){const key=ctx.paths.dataRoot;if(!instances.has(key))instances.set(key,new Installer(ctx,loadCatalog()));const value=instances.get(key);value.ctx=ctx;return value;}
export function busy(configuration){return !!instances.get(configuration.dataRoot)?.running;}
export async function dispatch(args,ctx){return instance(ctx).dispatch(args);}
export async function stopInstallation(configuration){
 const job=instances.get(configuration.dataRoot)?.running;
 if(!job)return;
 if(job.state!=='applying')job.abort.abort();
 await job.finished;
}
async function files(root,prefix=''){if(!prefix)unlinked(root);let rows=[];for(const row of await fs.promises.readdir(root,{withFileTypes:true})){if(row.isSymbolicLink())throw Error('LINKED_COMPONENT_FILE');const name=prefix+row.name,file=path.join(root,row.name);if(row.isDirectory())rows.push(...await files(file,name+'/'));else if(row.isFile())rows.push({name,file});else throw Error('LINKED_COMPONENT_FILE');}return rows;}
async function verifyComponent(directory){const marker=read(path.join(directory,'COMPONENT.json'));if(!marker||!marker.files)throw Error('COMPONENT_MANIFEST_MISSING');const actual=await files(directory),mapped=new Map(actual.map(r=>[r.name,r.file]));if(actual.length!==Object.keys(marker.files).length+1)throw Error('COMPONENT_FILES_DIFFER');for(const[name,row]of Object.entries(marker.files)){const file=mapped.get(name);if(!file||fs.statSync(file).size!==row.bytes||await digest(file)!==row.sha256)throw Error('COMPONENT_INTEGRITY_FAILED');}return directory;}
async function overlay(source,target){for(const row of await files(source)){if(row.name==='COMPONENT.json')continue;const file=owned(target,row.name);fs.mkdirSync(path.dirname(file),{recursive:true});if(fs.existsSync(file)&&await digest(file)!==await digest(row.file))throw Error('COMPONENT_FILE_CONFLICT');fs.copyFileSync(row.file,file);}}
async function moveRuntime(source,target){
 for(let attempt=0;;attempt++){
  try{await fs.promises.rename(source,target);return;}
  catch(error){
   if(process.platform!=='win32'||!['EPERM','EBUSY','EACCES'].includes(error.code))throw error;
   if(attempt===5)throw Object.assign(Error('RUNTIME_PUBLISH_BUSY'),{cause:error});
   await delay(200*(attempt+1));
  }
 }
}
export class Installer{
 constructor(ctx,catalog){this.ctx=ctx;this.catalog=catalog;this.root=owned(ctx.paths.dataRoot,'setup');this.cache=owned(this.root,'downloads');this.receipts=owned(this.root,'installed');this.running=null;fs.mkdirSync(this.receipts,{recursive:true});}
 receipt(feature,{allowMissingReference=false}={}){
  const row=read(owned(this.receipts,aliases(feature)+'.json'),null);
  if(!row)return null;
  if(row.source==='validated-local-link'){
   if(!Array.isArray(row.checks)||!row.checks.length)return null;
   for(const check of row.checks){try{const value=fs.statSync(unlinked(check.path));if(!value.isFile()||value.size!==check.bytes||value.mtimeMs!==check.mtime)return null}catch{return null}}
   return row;
  }
  const {configuration,paths}=this.ctx;
  if(feature==='mcp-node')return configuration.serviceNode&&fs.existsSync(configuration.serviceNode.executable)?row:null;
  if(!configuration.python||!fs.existsSync(configuration.python))return null;
  if(feature==='common-runtime')return row;
  const pins=new Map((row.components||[]).map(component=>[component.id,component.sha256]));
  if(this.dependencies(feature).some(component=>pins.get(component.id)!==component.sha256))return null;
  const modelRoot=feature==='voice'?owned(paths.dataRoot,'tts/model'):configuration.modelRoot||owned(paths.dataRoot,'models');
  for(const model of this.catalog.models[feature]||[]){
   const file=owned(modelRoot,model.target);
   if(!fs.existsSync(file)||fs.statSync(file).size!==model.bytes)return null;
  }
  if(feature==='voice'&&!allowMissingReference&&!voiceReferenceReady(paths.dataRoot))return null;
  if(feature==='hyperframes'&&!fs.existsSync(owned(paths.dataRoot,'mcp/hyperframes-toolchain.json')))return null;
  return row;
 }
 dependencies(feature){const f=aliases(feature),c=this.catalog.components,find=id=>{const row=c.find(r=>r.id===id);if(!row)throw Error('COMPONENT_NOT_PINNED');return row};
  if(f==='mcp-node')return[find('mcp-node')];
  if(['upscale','cut','asr'].includes(f))return[];
  const result=[find('python-3.13.18-cp313-win-amd64'),find('pip'),...this.catalog.wheels.filter(w=>w.group==='base')];
  if(['video','image','voice','music'].includes(f))result.push(find('common-code-cp313'),...this.catalog.wheels.filter(w=>w.group==='ml'));
  if(['video','image','music'].includes(f))result.push(find('h3-workflow-code'),find('h3-support'),find('engine-dependencies-h3'));
  if(f==='voice')result.push(find('engine-dependencies-tts'));
  if(f==='hyperframes')result.push(find('mcp-node'),find('hyperframes-0.10.46'),find('chromium'),find('ffmpeg-9.0.1-win64'));
  return [...result,...(this.catalog.models[f]||[])];
 }
 installationPlan(feature){
  const repair=feature==='voice'&&!voiceReferenceReady(this.ctx.paths.dataRoot)&&!!this.receipt(feature,{allowMissingReference:true});
  const rows=repair?voiceReferenceWheels:this.dependencies(feature);
  return {repair,rows:feature==='voice'&&!repair?[...rows,...voiceReferenceWheels]:rows};
 }
 manifest(feature){
  const f=aliases(feature),{rows,repair}=this.installationPlan(f),unavailable=['upscale','cut','asr'].includes(f),receipt=this.receipt(f),ready=!!receipt;
  const missing=[];
  if(!ready){
   if(!repair&&f!=='mcp-node'&&!this.receipt('common-runtime'))missing.push('Python 실행환경');
   if((f==='mcp-node'||f==='hyperframes')&&!this.receipt('mcp-node'))missing.push('Node.js 실행 도구');
   if(repair)missing.push('참조 음성 처리 라이브러리');
   else if(['video','image','voice','music'].includes(f))missing.push(titles[f]+' 모델 및 구성');
   if(f==='hyperframes')missing.push('HyperFrames 편집 도구');
  }
  return{feature:f,title:titles[f],ready,missing,source:receipt?.source||null,available:ready||!unavailable&&rows.every(r=>r.published),reason:ready?null:unavailable?'이 기능의 Windows 선택 설치 파일은 준비 중입니다.':rows.some(r=>!r.published)?'이 기능의 다운로드 파일은 공개 준비 중입니다.':null,download_bytes:rows.reduce((s,r)=>s+r.bytes,0),additional_space_bytes:rows.reduce((s,r)=>s+(r.target?r.bytes:r.expanded_bytes||r.bytes*4),0),components:rows.map(r=>({id:r.id,version:r.version||null,url:r.url,bytes:r.bytes,sha256:r.sha256,license:r.license,license_url:r.license_url||null,published:r.published}))};
 }
 status(feature){
  const f=aliases(feature),saved=read(owned(this.root,'jobs/'+f+'.json'),null),ready=!!this.receipt(f);
  const job=this.running?.feature===f?this.running:null;
  let transfer;
  if(job?.phase==='downloading'&&job.transferTotal){
   const received=[...job.transfers.values()].reduce((sum,bytes)=>sum+bytes,0),now=Date.now();
   const previous=job.transferSample||{at:job.transferStarted,bytes:0,rate:0};
   if(now-previous.at>=1000)job.transferSample={at:now,bytes:received,rate:Math.max(0,Math.round((received-previous.bytes)*1000/(now-previous.at)))};
   transfer={received_bytes:received,total_bytes:job.transferTotal,bytes_per_second:job.transferSample?.rate||0,files:[...job.activeTransfers.values()]};
  }
  return{feature:f,ready,state:job?.state||(ready?'ready':['running','downloading','installing','validating','waiting_for_idle','applying'].includes(saved?.state)?'interrupted':saved?.state||'not_installed'),phase:job?.phase??saved?.phase??null,progress:job?.progress??saved?.progress??0,error:saved?.error||null,job_id:saved?.id||null,cancel_requested:!!job?.abort.signal.aborted,transfer};
 }
 async dispatch(args){const f=aliases(args.feature);if(!Object.hasOwn(titles,f))throw Error('INVALID_FEATURE');if(args.action==='manifest')return this.manifest(f);if(args.action==='status')return this.status(f);
  if(args.action==='cancel'){if(this.running?.feature===f&&this.running.state!=='applying')this.running.abort.abort();return this.status(f);}
  if(args.action!=='install')throw Error('INVALID_SETUP_ACTION');if(this.receipt(f))return this.status(f);const specification=this.manifest(f);if(!specification.available)throw Error('COMPONENT_NOT_PUBLISHED');
  const key=crypto.createHash('sha256').update((this.ctx.grant?.id||'gui')+'\0'+args.request_key).digest('hex'),existing=read(owned(this.root,'requests/'+key+'.json'),null);if(existing&&existing.feature!==f)throw Error('IDEMPOTENCY_CONFLICT');if(existing&&(existing.state==='completed'||this.running?.id===existing.id))return this.status(f);if(this.running)throw Error('INSTALL_BUSY');if(await this.ctx.busy())throw Error('GENERATION_BUSY');
  const job={id:crypto.randomUUID(),feature:f,state:'downloading',progress:0,abort:new AbortController()};this.running=job;
  const record=state=>{job.state=state;const row={id:job.id,feature:f,state,phase:job.phase||null,progress:job.progress,...(job.error?{error:job.error}:{})};json(owned(this.root,'jobs/'+f+'.json'),row);json(owned(this.root,'history/'+job.id+'.json'),row);json(owned(this.root,'requests/'+key+'.json'),row);};job.phaseUpdate=(state,phase,progress)=>{job.phase=phase;job.progress=progress;record(state);fs.appendFileSync(owned(this.root,'history/'+job.id+'.events.jsonl'),JSON.stringify({at:new Date().toISOString(),state,phase,progress})+'\n');};record('running');
  // Async setup must outlive its HTTP request; publication waits for the idle fence.
  job.finished=delay(0).then(()=>this.install(f,job)).then(()=>record('completed'),error=>{
   job.error=job.abort.signal.aborted?'CANCELLED':String(error.message||'INSTALL_FAILED').slice(0,100);
   if(error.diagnostic)json(owned(this.root,'history/'+job.id+'-diagnostic.json'),{error:job.error,detail:String(error.diagnostic).slice(0,1000)});
   record(job.abort.signal.aborted?'cancelled':'failed');
  }).finally(()=>{this.running=null;});
  return this.status(f);
 }
 async get(row,job){
  const file={name:row.filename||row.id,attempt:1};
  job.activeTransfers?.set(row.sha256,file);
  try{return await download(row,this.cache,{signal:job.transferAbort?AbortSignal.any([job.abort.signal,job.transferAbort.signal]):job.abort.signal,validationOnly:this.catalog.validation_only,onAttempt:attempt=>{file.attempt=attempt;},progress:value=>{job.transfers?.set(row.sha256,Math.round(row.bytes*value));job.progress=Math.min(.8,.8*[...(job.transfers?.values()||[])].reduce((a,b)=>a+b,0)/(job.transferTotal||row.bytes));}});}
  finally{job.activeTransfers?.delete(row.sha256);}
 }
 async unpack(row,stage,job){const archive=await this.get(row,job),destination=owned(stage,'unpack-'+crypto.randomUUID());await extract(archive,destination,{maximumBytes:row.expanded_bytes,maximumFiles:row.files,signal:job.abort.signal,only:row.id==='mcp-node'?'node':'all'});if(row.id!=='mcp-node'&&row.id!=='chromium'&&row.id!=='pip'&&row.id!=='h3-support')await verifyComponent(destination);return destination;}
 async publish(operation,job){for(let attempt=0;attempt<600;attempt++){job.abort.signal.throwIfAborted();try{return await operation();}catch(e){if(e.code!=='SERVICE_DRAINING'&&e.message!=='SERVICE_DRAINING')throw e;await new Promise(r=>setTimeout(r,100));}}throw Error('WAITING_FOR_IDLE');}
 async install(feature,job){
  const stage=owned(this.root,'staging/'+job.id);let candidate;fs.mkdirSync(stage,{recursive:true});const {repair,rows}=this.installationPlan(feature),find=id=>rows.find(r=>r.id===id);space(this.root,this.manifest(feature).additional_space_bytes+256*1024**2);
  try{
   // Download only this chosen feature and its declared dependencies.
   const obtained=new Map();job.transfers=new Map();job.activeTransfers=new Map();job.transferStarted=Date.now();job.transferTotal=rows.reduce((sum,row)=>sum+row.bytes,0);job.transferAbort=new AbortController();job.phaseUpdate('downloading','downloading',0);let cursor=0,transferError;
   await Promise.allSettled(Array.from({length:Math.min(4,rows.length)},async()=>{while(cursor<rows.length&&!transferError){const row=rows[cursor++];try{job.abort.signal.throwIfAborted();obtained.set(row.id,await this.get(row,job));job.transfers.set(row.sha256,row.bytes);}catch(error){if(!transferError)transferError=error;job.transferAbort.abort();}}}));if(transferError)throw transferError;job.phaseUpdate('installing','copying_runtime',.8);
   let referenceLibraries;
   if(repair){
    const {configuration,paths}=this.ctx;
    job.phaseUpdate('installing','installing_libraries',.84);
    referenceLibraries=await stageVoiceReference({stage,python:configuration.python,runtime:configuration.generationRuntime.runtime_root,obtained,signal:job.abort.signal});
    job.phaseUpdate('waiting_for_idle','waiting_for_idle',.96);
    await this.publish(()=>this.ctx.publish(async()=>{
     job.phaseUpdate('applying','applying',.98);
     await publishVoiceReference(paths.dataRoot,stage,referenceLibraries);
    }),job);
    job.progress=1;
    return;
   }
   const runtime=owned(this.ctx.paths.dataRoot,'runtime'),hasRuntime=!!this.ctx.configuration.python,needsMl=['video','image','voice','music'].includes(feature),needsRuntime=feature!=='mcp-node';let configuration=this.ctx.configuration;
   if(needsRuntime){
    candidate=owned(stage,'runtime');fs.mkdirSync(candidate,{recursive:true});if(hasRuntime)await fs.promises.cp(unlinked(configuration.generationRuntime.runtime_root),candidate,{recursive:true,dereference:false});else{await overlay(await this.unpack(find('python-3.13.18-cp313-win-amd64'),stage,job),candidate);const pip=await this.unpack(find('pip'),stage,job);await overlay(pip,owned(candidate,'Lib/site-packages'));}
    const generationCode=find('common-code-cp313');
    if(generationCode)await overlay(await this.unpack(generationCode,stage,job),candidate);
    const wheelRows=this.catalog.wheels.filter(w=>w.group==='base'||needsMl),wheelCache=owned(stage,'wheels');fs.mkdirSync(wheelCache);for(const row of wheelRows)fs.copyFileSync(obtained.get(row.id)||await this.get(row,job),owned(wheelCache,row.filename));
    const requirement=owned(stage,'requirements.txt');fs.writeFileSync(requirement,wheelRows.map(w=>`${w.name}==${w.version} --hash=sha256:${w.sha256}`).join('\n'));
    job.phaseUpdate('installing','installing_libraries',.84);await run(owned(candidate,'python.exe'),['-I','-B','-m','pip','install','--isolated','--no-index','--no-deps','--no-compile','--disable-pip-version-check','--no-cache-dir','--upgrade','--target',owned(candidate,'Lib/site-packages'),'--find-links',wheelCache,'--require-hashes','-r',requirement],{signal:job.abort.signal,env:{PYTHONDONTWRITEBYTECODE:'1'}});
    // Selected overrides use the original per-engine package bytes, no new Python.
    for(const name of ['h3','tts']){const row=find('engine-dependencies-'+name);if(row){const dest=owned(candidate,'engine-dependencies/'+name);if(fs.existsSync(dest))removeOwn(candidate,dest);fs.mkdirSync(dest,{recursive:true});await overlay(await this.unpack(row,stage,job),dest);}}
    if(feature==='voice')referenceLibraries=await stageVoiceReference({stage,python:owned(candidate,'python.exe'),runtime:candidate,obtained,signal:job.abort.signal});
    job.phaseUpdate('validating','hashing_inventory',.87);const entries=(await files(candidate)).filter(row=>!['FILES.sha256','generation-runtime.json'].includes(row.name)),hashes=new Array(entries.length);let hashCursor=0,checked=0;const checkedHashes=await Promise.allSettled(Array.from({length:4},async()=>{while(hashCursor<entries.length){job.abort.signal.throwIfAborted();const index=hashCursor++,row=entries[index];hashes[index]=await digest(row.file)+'  '+row.name+'\n';job.progress=.87+.05*(++checked)/entries.length;}}));const failedHash=checkedHashes.find(r=>r.status==='rejected');if(failedHash)throw failedHash.reason;fs.writeFileSync(owned(candidate,'FILES.sha256'),hashes.join(''));
    const manifest=structuredClone(this.catalog.runtime_template);manifest.inventory.sha256=await digest(owned(candidate,'FILES.sha256'));manifest.provenance.installer={product:'com.genesis.mcp',av:'18.1.1',wheels:this.catalog.wheels.filter(w=>w.group==='base'||needsMl).map(w=>({name:w.name,version:w.version,sha256:w.sha256}))};json(owned(candidate,'generation-runtime.json'),manifest);const identity=await digest(owned(candidate,'generation-runtime.json'));
    configuration={...configuration,python:path.join(runtime,'python.exe'),generationRuntime:{mode:'common',python_executable:path.join(runtime,'python.exe'),runtime_root:runtime,identity_path:path.join(runtime,'generation-runtime.json'),identity_sha256:identity}};
    job.phaseUpdate('validating','validating_runtime',.92);await run(owned(candidate,'python.exe'),['-I','-B','-c','import sys,fastapi,uvicorn,numpy,av; assert sys.version_info[:3]==(3,13,18); assert av.__version__=="18.1.1"'],{signal:job.abort.signal});
   }
   job.phaseUpdate('installing','unpacking_tools',.94);const publications=[];const product=this.ctx.configuration.packaged?path.dirname(this.ctx.paths.installationRoot):this.ctx.paths.installationRoot;
   if(find('h3-workflow-code'))publications.push({source:await this.unpack(find('h3-workflow-code'),stage,job),target:owned(product,'h3-workflow-engine')});
   if(find('h3-support')){if(!configuration.resourcesRoot)throw Error('PACKAGED_INSTALLATION_REQUIRED');publications.push({source:obtained.get('h3-support'),target:owned(configuration.resourcesRoot,'backend/genesis/runtime/resources/minigene-h3-support.zip'),file:true});}
   if(find('mcp-node')){const source=await this.unpack(find('mcp-node'),stage,job),folder=owned(source,'node-v24.24.0-win-x64'),target=owned(this.ctx.paths.dataRoot,'tools/node');if(await digest(owned(folder,'node.exe'))!==find('mcp-node').executable_sha256)throw Error('NODE_IDENTITY_FAILED');publications.push({source:folder,target});configuration={...configuration,serviceLauncher:undefined,serviceNode:{executable:path.join(target,'node.exe'),sha256:find('mcp-node').executable_sha256,version:'24.24.0'}};}
   if(feature==='hyperframes'){for(const[id,name]of [['hyperframes-0.10.46','hyperframes'],['chromium','chromium'],['ffmpeg-9.0.1-win64','ffmpeg']])publications.push({source:await this.unpack(find(id),stage,job),target:owned(this.ctx.paths.dataRoot,'tools/'+name)});}
   const modelRoot=configuration.modelRoot||owned(this.ctx.paths.dataRoot,'models');for(const row of this.catalog.models[feature]||[]){const root=feature==='voice'?owned(this.ctx.paths.dataRoot,'tts/model'):modelRoot;publications.push({source:obtained.get(row.id),target:owned(root,row.target),file:true,model:true,sha256:row.sha256});}
   job.abort.signal.throwIfAborted();job.phaseUpdate('waiting_for_idle','waiting_for_idle',.96);const next=configuration,backup=owned(stage,'previous-runtime');
   const commit=async()=>{
    job.phaseUpdate('applying','applying',.98);
    // No cancellation once publishing begins; journal permits deterministic recovery.
    const runtimeConfig=owned(this.root,'runtime.json'),oldConfig=read(runtimeConfig,null);json(owned(this.root,'transaction.json'),{schema:1,state:'prepared',owner_pid:process.pid,runtime,backup,candidate,old_config:oldConfig,next_config:needsRuntime?{schema_version:1,generation_runtime_root:runtime,generation_runtime_sha256:next.generationRuntime.identity_sha256}:null});
    let rollbackReference;
    const rollback=async()=>{if(needsRuntime){if(fs.existsSync(backup)){if(fs.existsSync(runtime))await moveRuntime(runtime,owned(stage,'failed-runtime'));await moveRuntime(backup,runtime);}else if(!oldConfig&&!fs.existsSync(candidate)&&fs.existsSync(runtime)){await moveRuntime(runtime,owned(stage,'failed-runtime'));}if(oldConfig)json(runtimeConfig,oldConfig);else if(fs.existsSync(runtimeConfig))fs.unlinkSync(runtimeConfig);}if(rollbackReference)await rollbackReference();json(owned(this.root,'transaction.json'),{schema:1,state:'rolled_back'});};
    try{
    for(const row of publications){fs.mkdirSync(path.dirname(row.target),{recursive:true});unlinked(row.target);if(fs.existsSync(row.target)){if(row.file){if(await digest(row.target)!==await digest(row.source))throw Error('EXISTING_COMPONENT_DIFFERS');}continue;}if(row.model){try{fs.renameSync(row.source,row.target)}catch(e){if(e.code!=='EXDEV')throw e;await fs.promises.copyFile(row.source,row.target,fs.constants.COPYFILE_EXCL);if(await digest(row.target)!==row.sha256)throw Error('MODEL_PUBLISH_INTEGRITY');fs.unlinkSync(row.source);}}else if(row.file)await fs.promises.copyFile(row.source,row.target,fs.constants.COPYFILE_EXCL);else fs.renameSync(row.source,row.target);}
    if(needsRuntime){if(fs.existsSync(runtime))await moveRuntime(runtime,backup);await moveRuntime(candidate,runtime);json(runtimeConfig,{schema_version:1,generation_runtime_root:runtime,generation_runtime_sha256:next.generationRuntime.identity_sha256});}
    if(next.serviceNode)json(owned(this.root,'node.json'),next.serviceNode);
    if(feature==='voice'){
     rollbackReference=await publishVoiceReference(this.ctx.paths.dataRoot,stage,referenceLibraries);
     json(owned(next.resourcesRoot,'voxcpm2-runtime.json'),{root:owned(this.ctx.paths.dataRoot,'tts')});
    }
    if(feature==='music')json(owned(this.ctx.paths.dataRoot,'music-runtime.json'),{root:modelRoot,sdk:path.join(product,'h3-workflow-engine/build/ComfyUI')});
    if(feature==='hyperframes'){
     const tools={version:'0.10.46',node:next.serviceNode.executable,cli:owned(this.ctx.paths.dataRoot,'tools/hyperframes/node_modules/hyperframes/bin/hyperframes.mjs'),browser:owned(this.ctx.paths.dataRoot,'tools/chromium/chrome-headless-shell-win64/chrome-headless-shell.exe'),ffmpeg:owned(this.ctx.paths.dataRoot,'tools/ffmpeg/ffmpeg.exe'),ffprobe:owned(this.ctx.paths.dataRoot,'tools/ffmpeg/ffprobe.exe')};
     const probe=await run(tools.node,[tools.cli,'--version'],{env:{CI:'1',HYPERFRAMES_NO_TELEMETRY:'1',DO_NOT_TRACK:'1',HOME:owned(stage,'tool-profile'),USERPROFILE:owned(stage,'tool-profile')}});if(!probe.includes('0.10.46'))throw Error('HYPERFRAMES_VERSION_MISMATCH');
     if(!(await run(tools.browser,['--version'])).includes('158.0.8127.107'))throw Error('BROWSER_VERSION_MISMATCH');
     for(const key of ['ffmpeg','ffprobe'])if(!(await run(tools[key],['-version'])).includes('9.0.1'))throw Error('FFMPEG_VERSION_MISMATCH');
     json(owned(this.ctx.paths.dataRoot,'mcp/hyperframes-toolchain.json'),tools);
    }
    return rollback;
    }catch(error){await rollback();throw error;}
   };
   await this.publish(()=>this.ctx.commitRuntime(next,commit),job);json(owned(this.root,'transaction.json'),{schema:1,state:'committed'});json(owned(this.receipts,feature+'.json'),{schema:1,feature,version:this.catalog.version,installed_at:new Date().toISOString(),components:rows.map(r=>({id:r.id,sha256:r.sha256}))});if(needsRuntime)json(owned(this.receipts,'common-runtime.json'),{schema:1,version:this.catalog.version});if(next.serviceNode)json(owned(this.receipts,'mcp-node.json'),{schema:1,version:'24.24.0'});job.progress=1;
  }finally{const pending=read(owned(this.root,'transaction.json'),{});if(pending.state!=='prepared'||pending.candidate!==candidate)removeOwn(this.root,stage);}
 }
}
