import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import {Readable} from 'node:stream';
import {BackendHost} from './backend.mjs';
import {layout,secureDirectory,writePrivate,secret,sameSecret,processAlive,PRODUCT} from './layout.mjs';
import {parseCall,requirement} from '../contracts.mjs';
import {GrantStore,effectKey,fail,publicData,publicError} from '../security.mjs';
import {beginMaintenance,assertAvailable,replaceConfiguration} from './maintenance.mjs';
import {pathToFileURL} from 'node:url';
import {appVersion} from './version.mjs';
import {prepareConnection} from '../registration/connection.mjs';
const terminal=new Set(['completed','failed','cancelled','interrupted']);
const respond=(res,status,value)=>{const body=JSON.stringify(value);res.writeHead(status,{'Content-Type':'application/json; charset=utf-8','Content-Length':Buffer.byteLength(body),'Cache-Control':'no-store'});res.end(body);};
async function jsonBody(req,maximum=1048576){let size=0,chunks=[];for await(const chunk of req){size+=chunk.length;if(size>maximum)throw Object.assign(Error('요청 크기를 확인하세요.'),{status:413});chunks.push(chunk);}return chunks.length?JSON.parse(Buffer.concat(chunks).toString('utf8')):{};}
export class ServiceBroker{
 constructor(configuration,{backend,idleMilliseconds=30000,leaseMilliseconds=60000,updateFirst=false}={}){
  this.paths=layout(configuration.installationRoot,configuration.dataRoot);
  this.configuration={...configuration,dataRoot:this.paths.dataRoot,installationId:this.paths.id};
  this.ownerToken=secret();this.nonce=secret();this.backend=backend||new BackendHost(this.configuration);
  this.sessions=new Map();this.server=null;this.timer=null;this.idleMilliseconds=idleMilliseconds;this.leaseMilliseconds=leaseMilliseconds;
  this.lastUse=Date.now();this.activityUnknown=false;this.closing=false;this.inflight=0;this.onClose=null;
  this.grants=new GrantStore(this.paths);this.paused=false;this.setupProvider=null;this.updateFirst=updateFirst;this.updateDraining=false;
 }
 async start(){
  assertAvailable(this.paths);
  secureDirectory(this.paths.privateRoot);
  try{const descriptor=fs.openSync(this.paths.lock,'wx',0o600);fs.writeFileSync(descriptor,JSON.stringify({pid:process.pid,installation_id:this.paths.id,nonce:this.nonce}));fs.closeSync(descriptor);}
  catch(error){if(error.code!=='EEXIST')throw error;const previous=JSON.parse(fs.readFileSync(this.paths.lock));if(processAlive(previous.pid))throw Error('SERVICE_ALREADY_STARTING');fs.unlinkSync(this.paths.lock);return this.start();}
  try{
   this.server=http.createServer((req,res)=>{void this.handle(req,res).catch(error=>{if(!res.headersSent)respond(res,error.status||500,{error:{code:'SERVICE_ERROR',message:error.status?error.message:'서비스 요청을 처리하지 못했습니다.'}});else res.destroy();});});
   await new Promise((resolve,reject)=>{this.server.once('error',reject);this.server.listen(0,'127.0.0.1',resolve);});
   const descriptor={schema:1,product:PRODUCT.id,installation_id:this.paths.id,pid:process.pid,port:this.server.address().port,token:this.ownerToken,nonce:this.nonce};
   writePrivate(this.paths.descriptor,descriptor);this.timer=setInterval(()=>{void this.tick().catch(()=>{});},500);
   this.providerReady=this.loadProvider();
   this.componentsRestored=this.providerReady.then(value=>value?.restoreInstalledComponents?.(this.providerContext()));
   void this.componentsRestored.catch(()=>{this.backendStartFailed=true;});
   if(!this.updateFirst)this.startBackend();
   return {pid:process.pid,port:descriptor.port,installation_id:this.paths.id};
  }catch(error){await this.cleanup();throw error;}
 }
 startBackend(){
  if(this.startupReady||this.closing||this.paused)return;
  this.updateFirst=false;
  this.startupReady=this.componentsRestored.then(async transactionId=>{
   if(this.closing||this.paused)return null;
   const connection=await this.backend.start();
   return connection||!this.backend.configured()?transactionId:null;
  }).catch(()=>{this.backendStartFailed=true;return null;});
  // Start the normal update check after the update-only startup has finished.
  void this.providerReady.then(value=>value?.onStart?.(this.providerContext())).catch(()=>{this.updateCheckFailed=true;});
 }
 owner(req,url){return sameSecret(req.headers['x-genesis-service-token'],this.ownerToken);}
 session(req,url){
  const token=req.headers['x-genesis-token']||url.searchParams.get('token');
  for(const [id,value]of this.sessions)if(sameSecret(token,value.token)){value.touched=Date.now();return {id,...value};}
  return null;
 }
 readiness(){const configured=this.backend.configured(),ready=!!this.backend.connection&&!this.backend.starting&&!this.backendStartFailed,state=this.closing||this.paused?'draining':ready?'ready':this.backendStartFailed?'failed':configured?'starting':'needs_setup';return {product:PRODUCT.id,state,service_ready:true,backend_ready:ready,backend_starting:!!this.backend.starting,setup_required:!configured,backend_error:!!this.backendStartFailed,release_track:PRODUCT.releaseTrack};}
 async handle(req,res){
  this.inflight++;this.lastUse=Date.now();
  try{
   const url=new URL(req.url,'http://127.0.0.1'),route=url.pathname;
   if(this.closing){respond(res,503,{error:{code:'SERVICE_DRAINING'}});return;}
   const host=req.headers.host;if(!host||!/^127\.0\.0\.1:\d+$/.test(host)){respond(res,403,{error:{code:'HOST_DENIED'}});return;}
   const origin=req.headers.origin,allowedOrigin=origin==='null'||typeof origin==='string'&&/^http:\/\/(localhost|127\.0\.0\.1):\d+$/.test(origin);
   if(allowedOrigin)res.setHeader('Access-Control-Allow-Origin',origin);
   if(req.method==='OPTIONS'){
    res.writeHead(204,{'Access-Control-Allow-Methods':'GET,POST,PUT,DELETE','Access-Control-Allow-Headers':'Content-Type,X-Genesis-Token'});res.end();return;
   }
   if(route.startsWith('/_service/')){
    if(!this.owner(req,url)){respond(res,401,{error:{code:'SERVICE_AUTH_REQUIRED'}});return;}
    if(route==='/_service/session'&&req.method==='POST'){
     const body=await jsonBody(req);if(!['gui','mcp'].includes(body.role)||body.update_only!==undefined&&(body.role!=='gui'||body.update_only!==true)){respond(res,422,{error:{code:'INVALID_ROLE'}});return;}
     if(this.closing||this.updateDraining){respond(res,503,{error:{code:'SERVICE_DRAINING'}});return;}
     let grantId=null;
     if(body.role==='mcp'){
      try{
       if(!this.grants.enabled)throw fail('PERMISSION_DENIED');
       grantId=this.grants.authenticate(body.grant_id,body.grant_token);
      }catch{respond(res,403,publicError(fail('PERMISSION_DENIED')));return;}
     }
     const id=secret(),token=secret();this.sessions.set(id,{token,role:body.role,grantId,updateOnly:body.update_only===true,touched:Date.now()});
     if(!body.update_only)this.startBackend();
     respond(res,200,{id,token,baseUrl:'http://127.0.0.1:'+this.server.address().port,...this.readiness()});return;
    }
    if(route==='/_service/heartbeat'&&req.method==='POST'){const body=await jsonBody(req),session=this.sessions.get(body.id);if(!session){respond(res,404,{error:{code:'SESSION_MISSING'}});return;}session.touched=Date.now();respond(res,200,this.readiness());return;}
    if(route==='/_service/release'&&req.method==='POST'){const body=await jsonBody(req);this.sessions.delete(body.id);respond(res,200,{released:true});return;}
    if(route==='/_service/shutdown'&&req.method==='POST'){
     const {id}=await jsonBody(req,1024);
     if(this.sessions.get(id)?.role!=='gui'){respond(res,403,{error:{code:'GUI_SESSION_REQUIRED'}});return;}
     res.once('finish',()=>{void this.close({cancelActive:true}).catch(()=>{});});
     respond(res,200,{accepted:true});return;
    }
    if(route==='/_service/status'&&req.method==='GET'){respond(res,200,{...this.readiness(),sessions:this.sessions.size,backend_pid:this.backend.pid??this.backend.child?.pid??null});return;}
    respond(res,404,{error:{code:'UNKNOWN_SERVICE_ACTION'}});return;
   }
   const session=this.session(req,url);if(!session){respond(res,401,{error:{code:'SESSION_REQUIRED'}});return;}
   if(session.updateOnly&&route!=='/_gui/mcp/update'){respond(res,403,publicError(fail('PERMISSION_DENIED')));return;}
   if(route==='/_mcp/call'&&req.method==='POST'){
    if(session.role!=='mcp'){respond(res,403,publicError(fail('PERMISSION_DENIED')));return;}
    try{
     const body=await jsonBody(req,262144);
     if(!body||Object.keys(body).some(key=>!['tool','arguments'].includes(key)))throw fail('INVALID_INPUT');
     const args=parseCall(body.tool,body.arguments),grant=this.grants.authorize(session.grantId,body.tool,args);
     if(this.closing||this.paused)throw fail('SERVICE_DRAINING');
     const data=await this.dispatch(body.tool,args,grant);
     respond(res,200,{ok:true,data:publicData(data)});
    }catch(error){respond(res,200,publicError(error));}
    return;
   }
   if(route.startsWith('/_gui/mcp/')){
    if(session.role!=='gui'){respond(res,403,publicError(fail('PERMISSION_DENIED')));return;}
    try{
     if(route==='/_gui/mcp/access'&&req.method==='GET'){respond(res,200,{enabled:this.grants.enabled});return;}
     if(route==='/_gui/mcp/access'&&req.method==='POST'){
      const body=await jsonBody(req,1024);
      if(!body||Object.keys(body).join()!=='enabled')throw fail('INVALID_INPUT');
      const state=this.grants.setEnabled(body.enabled);
      if(!state.enabled)for(const [id,client] of this.sessions)if(client.role==='mcp')this.sessions.delete(id);
      respond(res,200,state);return;
     }
     if(route==='/_gui/mcp/prepare'&&req.method==='POST'){
      respond(res,200,prepareConnection(this.configuration,this.grants));return;
     }
     if(route==='/_gui/mcp/grants'&&req.method==='GET'){respond(res,200,{items:this.grants.list()});return;}
     if(route==='/_gui/mcp/grants'&&req.method==='POST'){respond(res,200,this.grants.create(await jsonBody(req,32768)));return;}
     if(route==='/_gui/mcp/project-scope'&&req.method==='POST'){
      const body=await jsonBody(req,1024);
      if(!body||Object.keys(body).length!==2||typeof body.id!=='string'||!/^[a-f0-9]{32}$/.test(body.id)||body.project_scope!=='all')throw fail('INVALID_INPUT');
      respond(res,200,this.grants.allowAllProjects(body.id));return;
     }
     if(route==='/_gui/mcp/import-root'&&req.method==='POST'){
      const body=await jsonBody(req,4096);
      if(!body||Object.keys(body).length!==2||typeof body.id!=='string'||!/^[a-f0-9]{32}$/.test(body.id)||!Object.hasOwn(body,'path'))throw fail('INVALID_INPUT');
      respond(res,200,this.grants.allowImportFolder(body.id,body.path));return;
     }
     if(route==='/_gui/mcp/revoke'&&req.method==='POST'){const body=await jsonBody(req,1024);if(Object.keys(body).join()!=='id')throw fail('INVALID_INPUT');respond(res,200,this.grants.revoke(body.id));return;}
     if(route==='/_gui/mcp/setup'&&req.method==='POST'){const args=parseCall('genesis_setup',await jsonBody(req,4096));respond(res,200,await this.setup(args,{id:'gui',setup_features:[args.feature]}));return;}
     if(route==='/_gui/mcp/update'&&req.method==='POST'){
      const body=await jsonBody(req,1024);if(Object.keys(body).join()!=='action'||!['status','check','apply','finish-startup'].includes(body.action))throw fail('INVALID_INPUT');
      if(session.updateOnly&&body.action!=='apply')throw fail('PERMISSION_DENIED');
      const provider=await this.loadProvider();if(!provider?.update)throw fail('NEEDS_SETUP');
      if(body.action==='finish-startup'){
       this.updateCleanup??=this.startupReady.then(transactionId=>{
        if(transactionId&&!this.closing&&!this.paused)return provider.cleanupCompletedUpdates?.(this.providerContext(),transactionId,()=>!this.closing&&!this.paused);
       }).catch(()=>{});
       respond(res,200,{accepted:true});return;
      }
      if(body.action==='apply')await this.componentsRestored;
      respond(res,200,await provider.update(body,this.providerContext()));return;
     }
     if(route==='/_gui/mcp/maintenance'&&req.method==='POST'){
      if(this.inflight>1||await this.active())throw fail('SERVICE_DRAINING');
      beginMaintenance(this.paths,await jsonBody(req,1024));this.paused=true;await this.backend.stop();respond(res,200,{draining:true});return;
     }
    }catch(error){respond(res,422,publicError(error));return;}
    respond(res,404,{error:{code:'UNKNOWN_GUI_ACTION'}});return;
   }
   if(route.startsWith('/_mcp/')||route==='/_mcp-service/window-close'||this.paused){respond(res,403,publicError(fail(this.paused?'SERVICE_DRAINING':'PERMISSION_DENIED')));return;}
   if(session.role!=='gui'){respond(res,403,{error:{code:'MCP_ADAPTER_REQUIRED'}});return;}
   if(!this.backend.connection){
    if(route==='/health'&&req.method==='GET'){const readiness=this.readiness();respond(res,200,{status:readiness.state,release_track:PRODUCT.releaseTrack,video_ready:false,image_ready:false,models:null,video_models:[],image_models:null,image_engines:[],...readiness});return;}
    if(route==='/projects'&&req.method==='GET'){respond(res,200,[]);return;}
    if(route==='/h3/projects'&&req.method==='GET'){respond(res,200,{workspace:'genesis-mcp-needs-setup-'+this.paths.id,projects:[],setup_required:true});return;}
    if(route==='/jobs/events'&&req.method==='GET'){respond(res,200,{cursor:0,baseline:true,events:[]});return;}
    if(route==='/upscale/health'&&req.method==='GET'){respond(res,200,{ready:false,missing:['common-runtime']});return;}
    if(route==='/system/resources'&&req.method==='GET'){respond(res,200,{sampled_at:null,age_ms:null,interval_ms:1000,status:'unavailable',scope:'system',cpu_percent:null,ram_used_bytes:null,ram_total_bytes:null,ram_percent:null,selected_gpu_id:null,gpus:[],unavailable:['runtime']});return;}
    const state=this.readiness().state;respond(res,503,{error:{code:state==='starting'?'BACKEND_STARTING':state==='failed'?'BACKEND_START_FAILED':'NEEDS_SETUP',message:state==='starting'?'프로그램을 준비하고 있습니다. 잠시 기다려 주세요.':state==='failed'?'실행환경을 시작하지 못했습니다. 프로그램을 다시 실행해 주세요.':'필요한 실행환경을 먼저 준비해 주세요.'}});return;
   }
   url.searchParams.delete('token');
   const headers={};for(const key of ['content-type','range','if-none-match','if-modified-since'])if(req.headers[key])headers[key]=req.headers[key];
   let body;if(!['GET','HEAD'].includes(req.method)){let size=0,chunks=[];for await(const chunk of req){size+=chunk.length;if(size>67108864)throw Object.assign(Error('가져오기 파일 크기를 확인하세요.'),{status:413});chunks.push(chunk);}body=Buffer.concat(chunks);}
   if(this.closing){respond(res,503,{error:{code:'SERVICE_DRAINING'}});return;}
   const response=await this.backend.fetch(url.pathname+url.search,{method:req.method,headers,...(body?{body}:{})});
   for(const key of ['content-type','content-length','content-range','accept-ranges','etag','last-modified','cache-control','content-security-policy','referrer-policy','x-content-type-options']){const value=response.headers.get(key);if(value)res.setHeader(key,value);}
   res.statusCode=response.status;
   if(response.body)await new Promise((resolve,reject)=>{const stream=Readable.fromWeb(response.body);stream.once('error',reject);res.once('finish',resolve);res.once('close',()=>{stream.destroy();resolve();});stream.pipe(res);});else res.end();
  }finally{this.inflight--;this.lastUse=Date.now();}
 }
 async dispatch(tool,args,grant){
  if(tool==='genesis_status'&&(!grant||!this.backend.connection))return this.statusDetails({...this.readiness(),generation_admitted:false},grant);
  if(tool==='genesis_setup')return this.setup(args,grant);
  if(!this.backend.connection){const state=this.readiness().state;throw fail(state==='starting'?'BACKEND_STARTING':state==='failed'?'BACKEND_START_FAILED':'NEEDS_SETUP');}
  const context={installation_id:this.paths.id,grant_id:grant.id,projects:grant.projects,project_scope:grant.project_scope??'selected',rights:grant.rights,features:grant.features,setup_features:grant.setup_features,allow_create:grant.allow_create,import_roots:grant.import_roots};
  const key=requirement(tool,args).mutating?effectKey(this.paths.id,grant.id,tool,args):null;
  const response=await this.backend.fetch('/_mcp/dispatch',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({tool,arguments:args,grant:context,effect_key:key})});
  const value=await response.json();if(!response.ok||!value.ok)throw fail(value.error?.code||'APP_REQUEST_FAILED');
  if(Buffer.byteLength(JSON.stringify(value.data))>1048576)throw fail('RESPONSE_TOO_LARGE');
  if(tool==='genesis_projects'&&args.action==='create'&&value.data.project_id)this.grants.addCreatedProject(grant.id,value.data.project_id);
  if(tool==='genesis_status')return this.statusDetails(value.data,grant);
  return value.data;
 }
 async statusDetails(value,grant){
  const provider=await this.loadProvider(),features={...value.features};
  if(provider?.dispatch)for(const feature of ['video','image','voice','music','upscale','cut','editing']){
   const setupFeature=feature==='editing'?'hyperframes':feature;
   const manifest=await provider.dispatch({action:'manifest',feature:setupFeature},this.providerContext(grant));
   const status=features[feature]||{ready:false};
   const missing=manifest.missing.filter(item=>item!=='Python 실행환경'||!this.backend.configured());
   features[feature]={...status,setup:{feature:setupFeature,available:status.ready||manifest.available,missing:status.ready?[]:missing,reason:status.ready?null:manifest.reason,download_bytes:manifest.download_bytes}};
  }
  const permissions=grant?{project_scope:grant.project_scope??'selected',projects:grant.projects,features:grant.features,rights:grant.rights,
   allow_create:grant.allow_create===true,setup_features:grant.setup_features||[],
   asset_roots:(grant.import_roots||[]).map(root=>({root_id:root.id,name:path.basename(root.path)||'선택한 폴더'}))}:undefined;
  return {...value,version:appVersion(this.configuration),features,...(permissions?{permissions}:{})};
 }
 async loadProvider(){
  if(!this.setupProvider){
   const file=path.join(this.paths.installationRoot,this.configuration.packaged?'resources/setup':'scripts/mcp','setup-provider.mjs');
   if(!fs.existsSync(file))return null;
   this.setupProvider=await import(pathToFileURL(file).href);
  }
  return this.setupProvider;
 }
 providerContext(grant){const owner=this;return {get configuration(){return owner.configuration;},paths:this.paths,grant,
   busy:()=>this.closing||this.backendActive(),clients:()=>({mcp:[...this.sessions.values()].filter(s=>s.role==='mcp').length,gui:[...this.sessions.values()].filter(s=>s.role==='gui').length}),
   publish:operation=>this.mutateIdle(operation),commitRuntime:(configuration,operation=async()=>{})=>this.mutateIdle(async()=>{
    const previous=this.configuration;await this.backend.stop();let rollback;
    try{rollback=await operation();replaceConfiguration(this.paths,configuration);this.configuration={...configuration};this.backend=new BackendHost(this.configuration);if(!this.closing)await this.backend.start();this.backendStartFailed=false;}
    catch(error){try{await this.backend.stop();if(rollback)await rollback();replaceConfiguration(this.paths,previous);this.configuration=previous;this.backend=new BackendHost(previous);if(!this.closing)await this.backend.start();}catch{this.backendStartFailed=true;}throw error;}
   }),abortUpdate:async record=>{(await import('./maintenance.mjs')).finishMaintenance(this.paths,record);this.updateDraining=false;this.paused=false;if(!this.closing&&!this.updateFirst)await this.backend.start();},drainForUpdate:async record=>{
   if(this.closing||this.paused||this.inflight>1||await this.setupProvider?.busy?.(this.configuration)||[...this.sessions.values()].some(s=>s.role==='mcp')||this.sessions.size>1)throw fail('SERVICE_DRAINING');
    this.paused=true;this.updateDraining=true;let marked=false;
    try{if(await this.backendActive())throw fail('SERVICE_DRAINING');beginMaintenance(this.paths,record);marked=true;await this.backend.stop();}
    catch(error){this.updateDraining=false;this.paused=false;if(marked)(await import('./maintenance.mjs')).finishMaintenance(this.paths,record);throw error;}
   }};}
 async mutateIdle(operation){
  if(this.closing||this.paused||this.inflight!==0)throw fail('SERVICE_DRAINING');
  this.paused=true;
  try{if(await this.backendActive()||this.closing)throw fail('SERVICE_DRAINING');return await operation();}
  finally{this.paused=false;}
 }
 async setup(args,grant){
  const provider=await this.loadProvider();if(!provider)throw fail('NEEDS_SETUP');
  if(this.closing)throw fail('SERVICE_DRAINING');
  return provider.dispatch(args,this.providerContext(grant));
 }
 async active(){
  if(await this.setupProvider?.busy?.(this.configuration))return true;
  return this.backendActive();
 }
 async backendActive(){
  if(!this.backend.connection)return !this.backend.exited&&!!this.backend.starting;
  try{const response=await this.backend.fetch('/_mcp-service/state');if(!response.ok){this.activityUnknown=true;return true;}const value=await response.json();this.activityUnknown=false;return value.busy===true;}
  catch{if(this.backend.exited)return false;this.activityUnknown=true;return true;}
 }
 async tick(){
  if(this.closing)return;
  const now=Date.now();for(const [id,value]of this.sessions)if(now-value.touched>this.leaseMilliseconds)this.sessions.delete(id);
  if(this.sessions.size||this.inflight||now-this.lastUse<this.idleMilliseconds)return;
  if(await this.active())return;
  if(this.sessions.size||this.inflight||Date.now()-this.lastUse<this.idleMilliseconds)return;
  await this.close();
 }
 async close({cancelActive=false}={}){
  if(this.closing)return;this.closing=true;clearInterval(this.timer);
  try{
   if(cancelActive){
    this.sessions.clear();
    await this.setupProvider?.stopInstallation?.(this.configuration).catch(()=>{});
    await this.backend.stopForGui();
   }else await this.backend.stop();
   await new Promise(resolve=>{
    if(!this.server){resolve();return;}
    this.server.close(resolve);
    if(cancelActive)this.server.closeAllConnections();
   });
   await this.cleanup();this.onClose?.();
  }
  catch(error){this.closing=false;this.lastUse=Date.now();this.timer=setInterval(()=>{void this.tick().catch(()=>{});},500);throw error;}
 }
 async cleanup(){
  for(const file of [this.paths.descriptor,this.paths.lock]){
   try{const value=JSON.parse(fs.readFileSync(file));if(value.nonce===this.nonce)fs.unlinkSync(file);}catch(error){if(error.code!=='ENOENT'&&error.name!=='SyntaxError')throw error;}
  }
 }
}

