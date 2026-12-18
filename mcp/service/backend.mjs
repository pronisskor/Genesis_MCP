import {execFile,spawn} from 'node:child_process';
import {promisify} from 'node:util';
import fs from 'node:fs';
import path from 'node:path';
import {secret,unlinked,processAlive} from './layout.mjs';
const delay=milliseconds=>new Promise(resolve=>setTimeout(resolve,milliseconds));
const run=promisify(execFile);
export class BackendHost{
 constructor(configuration,{spawnProcess=spawn}={}){
  this.configuration=configuration;this.connection=null;this.child=null;this.starting=null;this.exited=false;this.pid=null;
  this.record=path.join(configuration.dataRoot,'service','backend.json');
  this.spawnProcess=spawnProcess;
  this.windowClosing=false;
 }
 configured(){
  const value=this.configuration;
  return typeof value.python==='string'&&fs.existsSync(value.python)&&value.generationRuntime?.mode==='common'&&value.generationRuntime.python_executable===value.python;
 }
 alive(){return this.pid!==null&&processAlive(this.pid);}
 readRecord(){
  try{
   const row=JSON.parse(fs.readFileSync(unlinked(this.record),'utf8'));
   if(row.schema!==1||row.installation_id!==this.configuration.installationId||!processAlive(row.pid)||typeof row.token!=='string'||!/^[a-f0-9]{64}$/.test(row.token))return null;
   return row;
  }catch{return null;}
 }
 async adopt(){
  let row=this.readRecord();if(!row)return null;
  const deadline=Date.now()+600000;
  while(row&&Date.now()<deadline){
   this.pid=row.pid;
   if(Number.isInteger(row.port)&&row.port>0&&row.port<65536){
    const candidate={baseUrl:'http://127.0.0.1:'+row.port,token:row.token};
    try{
     const response=await fetch(candidate.baseUrl+'/_mcp-service/state',{headers:{'X-Genesis-Token':candidate.token},signal:AbortSignal.timeout(5000)});
     const state=await response.json();
     if(response.ok&&state.pid===row.pid&&state.installation_id===this.configuration.installationId){this.connection=candidate;this.exited=false;return candidate;}
    }catch{}
   }
   await delay(250);row=this.readRecord();
  }
  if(row)throw Error('기존 백엔드 준비 상태를 확인하세요.');
  this.pid=null;return null;
 }
 async start(){
  if(this.connection)return this.connection;
  if(this.starting)return this.starting;
  this.starting=(async()=>{const adopted=await this.adopt();if(adopted)return adopted;if(this.windowClosing||!this.configured())return null;return this.launch();})().finally(()=>{this.starting=null;});
  return this.starting;
 }
 async launch(){
  const value=this.configuration,code=unlinked(path.resolve(value.code)),token=secret();
  if(!fs.statSync(code).isDirectory())throw Error('백엔드 코드가 준비되지 않았습니다.');
  if(value.resourcesRoot&&fs.existsSync(path.join(value.resourcesRoot,'backend/genesis/runtime/resources/minigene-h3-support.zip'))){
   const preparation=await import('./preparation.mjs');
   if(this.windowClosing)return null;
   await preparation.prepareMiniGeneSupport(value.resourcesRoot,value.python);
  }
  if(this.windowClosing)return null;
  const args=['-B','-u','-c',"import sys,runpy; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('genesis.runtime.server',run_name='__main__')",code,'--data-root',value.dataRoot,'--mcp-connection',this.record,...(value.modelRoot?['--model-root',value.modelRoot]:[]),...(value.packaged?['--installation-root',value.installationRoot]:[])];
  const environment={...process.env};
  for(const key of ['GENESIS_DATA_ROOT','GENESIS_MODEL_ROOT','GENESIS_TTS_RUNTIME','GENESIS_MUSIC_RUNTIME','GENESIS_CUT_RUNTIME','GENESIS_CUT_MODELS','GENESIS_CUT_CUDA_DLLS','GENESIS_FFMPEG','OPENAI_API_KEY','ANTHROPIC_API_KEY','CLAUDE_CODE_OAUTH_TOKEN','HF_TOKEN','HUGGING_FACE_HUB_TOKEN'])delete environment[key];
  const child=this.spawnProcess(value.python,args,{windowsHide:true,detached:true,stdio:['ignore','pipe','pipe'],env:{...environment,PYTHONDONTWRITEBYTECODE:'1',GENESIS_SESSION_TOKEN:token,GENESIS_RELEASE_TRACK:'minimax-h3-16gb',GENESIS_MCP_SERVICE:'1',GENESIS_MCP_INSTALLATION_ID:value.installationId||'',GENESIS_GENERATION_RUNTIME_CONTEXT:JSON.stringify(value.generationRuntime),GENESIS_VIDEO_ADDON_ROOT:value.addonRoot||'',...(value.cut?{GENESIS_CUT_RUNTIME:value.cut.runtime,GENESIS_CUT_MODELS:value.cut.models,GENESIS_CUT_CUDA_DLLS:value.cut.cuda,GENESIS_FFMPEG:value.cut.ffmpeg}:{}),HF_HUB_OFFLINE:'1',TRANSFORMERS_OFFLINE:'1'}});
  this.child=child;this.pid=child.pid;this.exited=false;child.stderr.on('data',()=>{});
  child.once('exit',()=>{this.exited=true;this.connection=null;});
  try{
   const port=await new Promise((resolve,reject)=>{
    let buffer='';const deadline=setTimeout(()=>reject(Error('백엔드 시작 시간이 초과됐습니다.')),600000);
    const fail=()=>{clearTimeout(deadline);reject(Error('백엔드 시작을 확인하지 못했습니다.'));};
    child.once('error',fail);child.once('exit',fail);
    child.stdout.on('data',chunk=>{
     buffer+=String(chunk);if(buffer.length>1048576)buffer=buffer.slice(-65536);
     for(let at;(at=buffer.indexOf('\n'))>=0;){const line=buffer.slice(0,at);buffer=buffer.slice(at+1);try{const message=JSON.parse(line);if(message.event==='listening'&&Number.isInteger(message.port)&&message.port>0&&message.port<65536){clearTimeout(deadline);resolve(message.port);}}catch{}}
    });
   });
   this.connection={baseUrl:'http://127.0.0.1:'+port,token};
   const response=await this.fetch('/health');if(!response.ok)throw Error('백엔드 준비 확인에 실패했습니다.');
   return this.connection;
  }catch(error){
   if(this.connection&&!this.windowClosing)await this.stop();
   throw error;
  }
 }
 async fetch(route,options={}){
  if(!this.connection)throw Error('NEEDS_SETUP');
  try{return await fetch(this.connection.baseUrl+route,{...options,headers:{...(options.headers||{}),'X-Genesis-Token':this.connection.token}});}
  catch(error){if(this.pid&&!processAlive(this.pid)){this.exited=true;this.connection=null;}throw error;}
 }
 async stop(){
  if(!this.connection){if(this.child&&this.child.exitCode===null)throw Error('백엔드 시작 상태 확인이 필요합니다.');return;}
  const response=await this.fetch('/_mcp-service/shutdown',{method:'POST'});
  if(!response.ok)throw Error('실행 중인 작업의 정리를 기다리고 있습니다.');
  const deadline=Date.now()+30000;
  while(this.alive()&&Date.now()<deadline)await delay(100);
  if(this.alive())throw Error('백엔드 종료를 확인하지 못했습니다.');
  this.child=null;this.connection=null;this.exited=true;
 }
 async stopForGui(){
  this.windowClosing=true;
  if(this.starting){
   const preparation=await import('./preparation.mjs');
   await preparation.stopMiniGeneSupport();
  }
  if(this.pid!==null&&!this.child&&!this.connection&&this.starting){
   await Promise.race([this.starting.catch(()=>{}),delay(2000)]);
  }
  if(this.connection){
   try{
    const response=await this.fetch('/_mcp-service/window-close',{method:'POST',signal:AbortSignal.timeout(1500)});
    if(response.ok){
     const deadline=Date.now()+6500;
     while(this.alive()&&Date.now()<deadline)await delay(75);
    }
   }catch{ /* An unresponsive owned child is stopped below. */ }
  }
  const child=this.child;
  if(this.alive()&&child?.pid===this.pid&&child.exitCode===null&&child.signalCode===null){
   try{
    if(process.platform==='win32')await run('taskkill.exe',['/PID',String(child.pid),'/T','/F'],{windowsHide:true,timeout:3500});
    else process.kill(-child.pid,'SIGKILL');
   }catch(error){if(this.alive())throw error;}
   const deadline=Date.now()+1500;
   while(this.alive()&&Date.now()<deadline)await delay(75);
  }
  if(this.alive())throw Error('Genesis 소유 백엔드 종료를 확인하지 못했습니다.');
  this.child=null;this.connection=null;this.exited=true;
 }
}

