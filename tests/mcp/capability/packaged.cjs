const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto'),{pathToFileURL}=require('node:url');
const ROOT=path.resolve(__dirname,'../../..'),read=file=>JSON.parse(fs.readFileSync(file,'utf8')),sha=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
async function main(){
 const output=path.resolve(process.argv[2]||'build/mcp-public-0117'),build=read(path.join(output,'BUILD.json')),app=build.program,resources=path.join(app,'resources');
 assert(output.startsWith(path.join(ROOT,'build')+path.sep));
 const local=read(path.join(ROOT,'build/mcp-capability-audit/paths.json')),data=fs.mkdtempSync(path.join(ROOT,'build/mcp-capability-audit/packaged-'));
 fs.mkdirSync(path.join(data,'tools/node'),{recursive:true});const node={...local.node,executable:path.join(data,'tools/node/node.exe')};fs.copyFileSync(local.node.executable,node.executable);assert.equal(sha(node.executable),node.sha256);
 const runtime=local.runtime,identity=path.join(runtime,'generation-runtime.json');
 const configuration={installationRoot:app,resourcesRoot:resources,dataRoot:data,code:path.join(resources,'backend'),python:path.join(runtime,'python.exe'),generationRuntime:{mode:'common',python_executable:path.join(runtime,'python.exe'),runtime_root:runtime,identity_path:identity,identity_sha256:sha(identity)},packaged:true,serviceNode:node};
 const load=(base,file)=>import(pathToFileURL(path.join(base,file)).href),{ServiceBroker}=await load(resources,'mcp/service/broker.mjs'),{acquireService}=await load(resources,'mcp/service/client.mjs'),{writePrivate}=await load(resources,'mcp/service/layout.mjs'),registration=await load(resources,'mcp/registration/connection.mjs');
 const {Client}=await load(ROOT,'node_modules/@modelcontextprotocol/client/dist/index.mjs'),{StdioClientTransport}=await load(ROOT,'node_modules/@modelcontextprotocol/client/dist/stdio.mjs');
 let broker,gui,client;const result={version:build.version,packaged_code:true,actual_sdk:true,actual_backend:true,models_loaded:false};
 const until=async fn=>{const deadline=Date.now()+30000;while(!await fn()){assert(Date.now()<deadline,'Packaged app backend timeout');await new Promise(r=>setTimeout(r,75))}};
 try{
  broker=new ServiceBroker(configuration,{idleMilliseconds:60000});await broker.start();writePrivate(broker.paths.configuration,configuration);gui=await acquireService(configuration,{role:'gui'});await until(async()=>(await gui.status()).backend_ready);
  const grant=broker.grants.create({name:'Packaged MCP verification',projects:[],project_scope:'all',allow_create:true,rights:['read','write','generate','cancel','edit'],features:['video','image','voice','music','upscale','cut','editing']});
  await registration.storeConnection(configuration,grant.id,grant.grant_token);const connection=registration.describeConnection(configuration,grant.id);
  client=new Client({name:'packaged-mcp-verification',version:'1'},{logger:{debug(){},warn(){}}});await client.connect(new StdioClientTransport({command:connection.command,args:connection.args,stderr:'pipe',cwd:data}));
  assert.equal(client.getServerVersion().version,build.version);assert.equal((await client.listTools()).tools.length,11);
  const raw=async(name,args)=>(await client.callTool({name,arguments:args})).structuredContent;
  const call=async(name,args)=>{const value=await raw(name,args);assert(value.ok,JSON.stringify({name,value}));return value.data};
  let status=await call('genesis_status',{});assert.equal(status.version,build.version);assert.equal(status.backend_ready,true);assert.equal(status.features.cut.setup.available,false);assert.equal(status.features.upscale.setup.available,false);
  const a=await call('genesis_projects',{action:'create',request_key:'packaged-project-a',name:'Packaged MCP A'}),b=await call('genesis_projects',{action:'create',request_key:'packaged-project-b',name:'Packaged MCP B'});
  assert.equal((await call('genesis_projects',{action:'list'})).total,2);assert.equal((await call('genesis_projects',{action:'get',project_id:b.project_id})).project_id,b.project_id);
  const materials=path.join(data,'materials');fs.mkdirSync(materials);const original=path.join(materials,'reference.png');fs.writeFileSync(original,Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=','base64'));const originalSha=sha(original);
  const ownerResponse=await fetch(gui.baseUrl+'/_gui/mcp/import-root',{method:'POST',headers:{'X-Genesis-Token':gui.token,'Content-Type':'application/json'},body:JSON.stringify({id:grant.id,path:materials})});assert.equal(ownerResponse.status,200);
  const permissions=(await call('genesis_status',{})).permissions;assert.equal(permissions.allow_create,true);assert.equal(permissions.asset_roots.length,1);assert(!JSON.stringify(permissions).includes(materials));
  const imported=await call('genesis_assets',{action:'import',project_id:a.project_id,request_key:'reference-import',kind:'image',root_id:permissions.asset_roots[0].root_id,relative_path:'reference.png',h3_reference_tag:'CHAR'});assert.equal(imported.name,'CHAR_reference.png');assert.equal(sha(original),originalSha);
  assert.equal((await call('genesis_assets',{action:'list',project_id:a.project_id})).items[0].name,'CHAR_reference.png');
  await call('genesis_draft',{action:'update',project_id:a.project_id,request_key:'draft',kind:'image',request:{prompt:'Owned MCP draft',width:256,height:256}});
  assert.equal((await call('genesis_draft',{action:'get',project_id:a.project_id,kind:'image'})).request.prompt,'Owned MCP draft');
  for(const feature of ['common-runtime','mcp-node','video','image','voice','music','hyperframes','upscale','cut','asr']){
   await call('genesis_setup',{action:'manifest',feature});await call('genesis_setup',{action:'status',feature});
  }
  const denied=await raw('genesis_setup',{action:'install',feature:'image',request_key:'not-owner-approved'});assert.equal(denied.error.code,'PERMISSION_DENIED');
  const missing=await raw('genesis_submit',{project_id:a.project_id,request_key:'missing-model',kind:'image',request:{prompt:'No model installed',width:256,height:256}});assert.equal(missing.error.code,'NEEDS_SETUP');
  assert.equal((await call('genesis_results',{action:'list',project_id:a.project_id})).total,0);
  await gui.release();gui=null;await broker.close();broker=new ServiceBroker(configuration,{idleMilliseconds:60000});await broker.start();await until(()=>!!broker.backend.connection);
  status=await call('genesis_status',{});assert.equal(status.backend_ready,true);assert.equal((await call('genesis_projects',{action:'list'})).total,2);
  broker.grants.revoke(grant.id);assert.equal((await raw('genesis_status',{})).error.code,'PERMISSION_DENIED');
  Object.assign(result,{passed:true,tools:11,existing_registration_launcher:true,same_client_after_restart:true,stored_projects_retained:2,all_project_scope:true,setup_manifest_and_status_features:10,unapproved_install_denied:true,missing_model_before_admission:true,revocation_enforced:true,existing_connection_material_folder_added:true,folder_discovery_used_for_import:true,h3_character_tag_saved:true,original_reference_unchanged:true});
  fs.writeFileSync(path.join(output,'PACKAGED_MCP_VERIFIED.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{await client?.close().catch(()=>{});await gui?.release().catch(()=>{});await broker?.close();assert.equal(path.dirname(data),path.resolve(ROOT,'build/mcp-capability-audit'));fs.rmSync(data,{recursive:true,force:true})}
}
main().catch(error=>{console.error(error.stack);process.exitCode=1});
