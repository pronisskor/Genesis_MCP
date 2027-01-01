import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {ServiceBroker} from '../../../mcp/service/broker.mjs';
import {acquireService} from '../../../mcp/service/client.mjs';
import {writePrivate} from '../../../mcp/service/layout.mjs';
import {changeAccess} from '../../../mcp/registration/access.mjs';
import {connectionFile,loadConnection} from '../../../mcp/registration/connection.mjs';
import {FEATURES,RIGHTS,setupFeature} from '../../../mcp/contracts.mjs';
import nodeRuntime from '../../../scripts/mcp/node-runtime.cjs';

const root=fileURLToPath(new URL('../../../',import.meta.url));
test('one owner switch gates every session, including pre-upgrade connections',async t=>{
 const out=path.join(root,'build/mcp-tests');
 fs.mkdirSync(out,{recursive:true});
 const dataRoot=fs.mkdtempSync(path.join(out,'access-'));
 const configuration={installationRoot:root,dataRoot,code:path.join(root,'backend')};
 const codex=path.join(dataRoot,'config.toml');
 const original='[mcp_servers.untouched]\ncommand = "other"\n';
 fs.writeFileSync(codex,original);
 let broker,gui;
 async function start(){
  broker=new ServiceBroker(configuration,{idleMilliseconds:60000});
  await broker.start();
  writePrivate(broker.paths.configuration,configuration);
  gui=await acquireService(configuration);
 }
 t.after(async()=>{await gui?.release();await broker?.close();});
 await start();
 const change=enabled=>changeAccess(gui,()=>configuration,codex,enabled);
 const legacy=broker.grants.create({name:'Prior',projects:['p1'],rights:['read'],features:['video'],import_roots:[{id:'prior',path:out}]});
 const credentials={role:'mcp',grantId:legacy.id,grantToken:legacy.grant_token};
 const denied={code:'PERMISSION_DENIED'};
 assert.equal(broker.grants.enabled,false);
 await assert.rejects(acquireService(configuration,credentials),denied);
 const setup=[];
 broker.setupProvider={dispatch:async args=>{
  setup.push([args.feature,args.action]);
  if(args.action==='install')configuration.serviceNode=nodeRuntime.selected();
  return {ready:!!configuration.serviceNode,state:configuration.serviceNode?'ready':'not_installed'};
 }};
 assert.equal((await change(true)).enabled,true);
 assert.deepEqual(setup,[['mcp-node','status'],['mcp-node','install']]);
 const managed=broker.grants.list().find(item=>item.name==='Codex');
 const keyFile=connectionFile(configuration,managed.id);
 const {row}=loadConnection(keyFile);
 const config=fs.readFileSync(codex,'utf8');
 assert(config.startsWith(original)&&config.includes('# BEGIN GENESIS_MCP'));
 assert(!config.includes(row.grant_token));
 assert(!fs.readFileSync(path.join(broker.paths.privateRoot,'mcp-client.json'),'utf8').includes(row.grant_token));
 await change(true);
 assert.equal(fs.readFileSync(codex,'utf8'),config);
 assert.equal(broker.grants.list().length,2);
 await gui.release();await broker.close();await start();
 assert.equal(broker.grants.enabled,true);
 await assert.rejects(acquireService(configuration,{...credentials,grantToken:'incorrect'}),denied);
 await assert.rejects(acquireService(configuration,{role:'mcp'}),denied);
 const clients=await Promise.all([acquireService(configuration,credentials),
  acquireService(configuration,{role:'mcp',grantId:managed.id,grantToken:row.grant_token})]);
 const call=(client,route,body)=>fetch(client.baseUrl+route,{method:'POST',headers:{'X-Genesis-Token':client.token,'Content-Type':'application/json'},body:JSON.stringify(body)});
 const status=client=>call(client,'/_mcp/call',{tool:'genesis_status',arguments:{}});
 try{
  for(const client of clients){
   const result=await (await status(client)).json();
   assert.equal(result.ok,true);
   const permissions=result.data.permissions;
   assert.equal(permissions.project_scope,'all');
   assert.equal(permissions.allow_create,true);
   assert.deepEqual(permissions.features,FEATURES);
   assert.deepEqual(permissions.rights,RIGHTS);
   assert.deepEqual(permissions.setup_features,setupFeature.options);
   assert(permissions.asset_roots.some(item=>item.root_id==='materials'));
   if(client===clients[0])assert(permissions.asset_roots.some(item=>item.root_id==='prior'));
   assert.equal((await call(client,'/_gui/mcp/access',{enabled:false})).status,403);
  }
  assert.equal((await call(gui,'/_gui/mcp/access',{enabled:'false'})).status,422);
  assert.equal((await change(false)).enabled,false);
  for(const client of clients)assert.equal((await status(client)).status,401);
  assert.equal(fs.readFileSync(codex,'utf8').trim(),original.trim());
 }finally{for(const client of clients)await client.release();}
 await gui.release();await broker.close();await start();
 await assert.rejects(acquireService(configuration,credentials),denied);
 broker.grants.revoke(legacy.id);
 await change(true);
 await assert.rejects(acquireService(configuration,credentials),denied);
 assert.equal(loadConnection(keyFile).row.grant_token,row.grant_token);
 assert.equal(broker.grants.list().length,2);
});
