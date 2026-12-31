import fs from 'node:fs';
import {acquireService} from './client.mjs';
import {layout,unlinked} from './layout.mjs';
import {assertAvailable} from './maintenance.mjs';

const failure=code=>Object.assign(Error(code),{code});
const connectionError=error=>error instanceof TypeError||['ECONNRESET','ECONNREFUSED','EPIPE','ETIMEDOUT'].includes(error?.cause?.code||error?.code);

/** One agent session; service recovery never broadens the saved grant. */
export class McpSession{
 constructor(configuration,{grantId,grantToken,connect=acquireService,fetchImpl=fetch}={}){
  this.configuration=configuration;this.paths=layout(configuration.installationRoot,configuration.dataRoot);
  this.credentials={role:'mcp',grantId,grantToken};this.connect=connect;this.fetch=fetchImpl;
  this.lease=null;this.opening=null;this.closed=false;
 }
 selectedConfiguration(){
  assertAvailable(this.paths);
  if(!fs.existsSync(this.paths.configuration))return this.configuration;
  const selected=JSON.parse(fs.readFileSync(unlinked(this.paths.configuration),'utf8'));
  const paths=layout(selected.installationRoot,selected.dataRoot);
  if(paths.id!==this.paths.id||paths.dataRoot!==this.paths.dataRoot)throw failure('PERMISSION_DENIED');
  return selected;
 }
 async invalidate(lease){
  if(this.lease===lease)this.lease=null;
  await lease?.release().catch(()=>{});
 }
 async refresh(){
  if(this.closed)throw failure('MCP_SESSION_CLOSED');
  const previous=this.lease;
  if(previous){
   try{await (previous.validate?previous.validate():previous.status());return previous;}
   catch(error){if(['PERMISSION_DENIED','SERVICE_DRAINING'].includes(error.code))throw error;await this.invalidate(previous);}
  }
  if(this.closed)throw failure('MCP_SESSION_CLOSED');
  const lease=await this.connect(this.selectedConfiguration(),this.credentials);
  if(this.closed){await lease.release().catch(()=>{});throw failure('MCP_SESSION_CLOSED');}
  this.lease=lease;return lease;
 }
 async open(){
  if(this.closed)throw failure('MCP_SESSION_CLOSED');
  this.opening??=this.refresh().finally(()=>{this.opening=null;});
  const lease=await this.opening;
  if(this.closed)throw failure('MCP_SESSION_CLOSED');
  return lease;
 }
 async call(tool,args,{signal,mutating=false}={}){
  for(let attempt=0;attempt<2;attempt++){
   signal?.throwIfAborted();const lease=await this.open();signal?.throwIfAborted();
   let response,body;
   try{
    response=await this.fetch(lease.baseUrl+'/_mcp/call',{method:'POST',headers:{'Content-Type':'application/json','X-Genesis-Token':lease.token},body:JSON.stringify({tool,arguments:args}),signal});
    body=await response.json();
   }catch(error){
    if(signal?.aborted)throw error;
    if(!connectionError(error)&&!(error instanceof SyntaxError))throw error;
    await this.invalidate(lease);
    // Delivery can be ambiguous after sending a write. The caller must inspect
    // the recorded job/request; it must never be replayed with a new request key.
    if(mutating)throw failure('REQUEST_INTERRUPTED');
    if(attempt===0)continue;
    throw error;
   }
   if(response.status===401&&['SESSION_REQUIRED','SESSION_MISSING'].includes(body?.error?.code)&&attempt===0){
    // The broker rejected this request before admission, so reconnecting is safe.
    await this.invalidate(lease);continue;
   }
   return {response,body};
  }
 }
 async close(){
  this.closed=true;
  await this.opening?.catch(()=>{});
  const lease=this.lease;this.lease=null;await lease?.release().catch(()=>{});
 }
}
