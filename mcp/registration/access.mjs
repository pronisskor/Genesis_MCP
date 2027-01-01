import fs from 'node:fs';
import path from 'node:path';
import {randomUUID} from 'node:crypto';
import {setTimeout as wait} from 'node:timers/promises';
import {describeConnection,nodeStatus} from './connection.mjs';
import {updateCodexConfig} from './codex-config.mjs';
import {layout,writePrivate} from '../service/layout.mjs';

async function owner(connection,route,body){
 const response=await fetch(connection.baseUrl+'/_gui/mcp/'+route,{
  method:body?'POST':'GET',headers:{'Content-Type':'application/json','X-Genesis-Token':connection.token},
  body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(30000),
 });
 const result=await response.json();
 if(!response.ok)throw Error(result.error?.code||'MCP_SETUP_FAILED');
 return result;
}

async function prepareNode(connection,getPaths){
 if(nodeStatus(getPaths()))return;
 const setup=action=>owner(connection,'setup',{feature:'mcp-node',action,...(action==='install'?{request_key:randomUUID()}:{})});
 const active=status=>['running','downloading','installing','validating','waiting_for_idle','applying'].includes(status.state);
 let status=await setup('status');
 if(!status.ready&&!active(status))status=await setup('install');
 const deadline=Date.now()+600000;
 while(!status.ready&&active(status)&&Date.now()<deadline){
  await wait(1000);
  status=await setup('status');
 }
 if(!nodeStatus(getPaths()))throw Error('MCP_NODE_NOT_READY');
}

export async function changeAccess(connection,getPaths,codexConfig,enabled){
 if(!enabled){
  // Stop admission first, even if the client config is missing or user-edited.
  const state=await owner(connection,'access',{enabled:false});
  if(fs.existsSync(codexConfig)){
   const selected=getPaths();
   for(const {id} of (await owner(connection,'grants')).items){
    try{updateCodexConfig(codexConfig,describeConnection(selected,id),'remove');}
    catch{ /* A manually edited registration stays intact. The broker still denies it. */ }
   }
  }
  return state;
 }
 await prepareNode(connection,getPaths);
 const selected=getPaths(),{id}=await owner(connection,'prepare',{});
 const description=describeConnection(selected,id);
 const {server_id,command,args}=description;
 const paths=layout(selected.installationRoot,selected.dataRoot);
 // Other local MCP clients can use this entry without receiving the grant token.
 writePrivate(path.join(paths.privateRoot,'mcp-client.json'),{mcpServers:{[server_id]:{command,args}}});
 const codex=fs.existsSync(path.dirname(codexConfig));
 const added=codex&&updateCodexConfig(codexConfig,description,'add').changed;
 try{return {...await owner(connection,'access',{enabled:true}),codex};}
 catch(error){
  if(added)updateCodexConfig(codexConfig,description,'remove');
  throw error;
 }
}
