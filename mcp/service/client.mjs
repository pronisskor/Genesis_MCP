import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import crypto from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {layout,secureDirectory,writePrivate,processAlive,PRODUCT,unlinked} from './layout.mjs';
import {assertAvailable} from './maintenance.mjs';
const delay=milliseconds=>new Promise(resolve=>setTimeout(resolve,milliseconds));
function descriptor(paths){
 try{const value=JSON.parse(fs.readFileSync(unlinked(paths.descriptor)));if(value.schema!==1||value.product!==PRODUCT.id||value.installation_id!==paths.id||!Number.isInteger(value.port)||value.port<1||value.port>65535||typeof value.token!=='string'||value.token.length!==64||!processAlive(value.pid))return null;return value;}catch{return null;}
}
async function control(info,route,body){
 const response=await fetch('http://127.0.0.1:'+info.port+'/_service/'+route,{method:body?'POST':'GET',headers:{'Content-Type':'application/json','X-Genesis-Service-Token':info.token},...(body?{body:JSON.stringify(body)}:{}),signal:AbortSignal.timeout(5000)});
 const value=await response.json();if(!response.ok)throw Object.assign(Error(value.error?.code||'SERVICE_REQUEST_FAILED'),{code:value.error?.code});return value;
}
export async function findService(configuration){
 const paths=layout(configuration.installationRoot,configuration.dataRoot),info=descriptor(paths);
 if(!info)return null;try{const value=await control(info,'status');if(value.product!==PRODUCT.id)return null;return {paths,info,status:value};}catch{return null;}
}
function nodeExecutable(configuration){
 const selected=configuration.serviceNode;
 if(selected){
  const executable=unlinked(path.resolve(selected.executable));
  if(typeof selected.sha256!=='string'||!/^[a-f0-9]{64}$/.test(selected.sha256)||crypto.createHash('sha256').update(fs.readFileSync(executable)).digest('hex')!==selected.sha256)throw Error('MCP Node 실행환경 검증에 실패했습니다.');
  return executable;
 }
 if(configuration.serviceLauncher?.mode==='electron'&&typeof configuration.serviceLauncher.executable==='string')return unlinked(configuration.serviceLauncher.executable);
 if(!process.versions.electron)return process.execPath;
 throw Object.assign(Error('MCP 서비스 실행환경을 준비해 주세요.'),{code:'NEEDS_MCP_NODE'});
}
export async function ensureService(configuration,{launch,updateFirst=false}={}){
 assertAvailable(layout(configuration.installationRoot,configuration.dataRoot));
 const existing=await findService(configuration);if(existing)return existing;
 const paths=layout(configuration.installationRoot,configuration.dataRoot);secureDirectory(paths.privateRoot);
 const selected={...configuration,dataRoot:paths.dataRoot};
 writePrivate(paths.configuration,selected);
 const executable=nodeExecutable(configuration),entry=fileURLToPath(new URL('./run.mjs',import.meta.url));
 const argumentsForNode=configuration.serviceLauncher?.mode==='electron'?[(configuration.packaged?'':configuration.installationRoot),'--service','--config',paths.configuration].filter(Boolean):[entry,'--config',paths.configuration];
 if(updateFirst)argumentsForNode.push('--update-first');
 const environment={...process.env,GENESIS_MCP_SERVICE:'1'};
 if(configuration.serviceLauncher?.mode==='electron')for(const name of Object.keys(environment))if(name.toUpperCase()==='ELECTRON_RUN_AS_NODE')delete environment[name];
 const child=launch?launch(paths.configuration):spawn(executable,argumentsForNode,{windowsHide:true,detached:true,stdio:'ignore',env:environment});
 let error;child.once('error',value=>{error=value;});child.unref();
 const deadline=Date.now()+15000;
 while(Date.now()<deadline){
  if(error)throw error;const found=await findService(configuration);if(found)return found;
  if(child.exitCode!==null&&child.exitCode!==0&&!fs.existsSync(paths.lock))throw Error('MCP 서비스 시작에 실패했습니다.');
  await delay(100);
 }
 throw Error('MCP 서비스 연결 시간이 초과됐습니다.');
}
export async function acquireService(configuration,{role='gui',grantId,grantToken,launch,heartbeatMilliseconds=15000,updateFirst=false}={}){
 const forUpdate=role==='gui'&&updateFirst;
 const found=await ensureService(configuration,{launch,updateFirst:forUpdate}),lease=await control(found.info,'session',{role,...(forUpdate?{update_only:true}:{}),...(grantId?{grant_id:grantId,grant_token:grantToken}:{})});
 const heartbeat=setInterval(()=>{void control(found.info,'heartbeat',{id:lease.id}).catch(()=>{});},heartbeatMilliseconds);heartbeat.unref?.();
 let released=false;
 const endHeartbeat=()=>{released=true;clearInterval(heartbeat);};
 return {...lease,status:()=>control(found.info,'status'),
  validate:async()=>{if(released)throw Object.assign(Error('SESSION_MISSING'),{code:'SESSION_MISSING'});return control(found.info,'heartbeat',{id:lease.id});},
  release:async()=>{if(released)return;endHeartbeat();await control(found.info,'release',{id:lease.id});},
  shutdown:async()=>{
   if(released)return;
   endHeartbeat();
   if(!processAlive(found.info.pid))return;
   await control(found.info,'shutdown',{id:lease.id});
   const deadline=Date.now()+15000;
   while(processAlive(found.info.pid)&&Date.now()<deadline)await delay(75);
   if(processAlive(found.info.pid))throw Error('Genesis 백그라운드 서비스 종료를 확인하지 못했습니다.');
  }
 };
}

