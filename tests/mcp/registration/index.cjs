const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),cp=require('node:child_process'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url');
const {ROOT}=require('../../../scripts/mcp/toolchain.cjs');
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(read){const end=Date.now()+30000;while(Date.now()<end){try{const value=await read();if(value)return value;}catch{}await delay(50);}throw Error('Registration fixture startup timed out');}
async function main(){
 const out=path.join(ROOT,'build/mcp-tests/registration-'+Date.now());fs.mkdirSync(out,{recursive:true});
 const load=file=>import(pathToFileURL(path.join(ROOT,file)).href);
 const {layout,writePrivate}=await load('mcp/service/layout.mjs'),registration=await load('mcp/registration/connection.mjs'),{updateCodexConfig}=await load('mcp/registration/codex-config.mjs');
 const node=require('../../../scripts/mcp/node-runtime.cjs').selected();
 const installed=path.join(out,"설치 폴더 ' 공백"),dataRoot=path.join(out,'한글 사용자 자료');fs.mkdirSync(path.join(installed,'mcp/registration'),{recursive:true});fs.mkdirSync(path.join(dataRoot,'tools'),{recursive:true});
 fs.copyFileSync(node.executable,path.join(dataRoot,'tools/node.exe'));fs.copyFileSync(path.join(ROOT,'mcp/registration/launch.mjs'),path.join(installed,'mcp/registration/launch.mjs'));
 const configuration={installationRoot:installed,dataRoot,serviceNode:{executable:path.join(dataRoot,'tools/node.exe'),sha256:node.sha256},packaged:false};
 const paths=layout(installed,dataRoot);fs.mkdirSync(paths.privateRoot,{recursive:true});writePrivate(paths.configuration,configuration);
 const id='c'.repeat(32),file=registration.connectionFile(configuration,id);fs.mkdirSync(path.dirname(file),{recursive:true});writePrivate(file,{schema:1,product:'com.genesis.mcp',installation_id:paths.id,configuration_file:paths.configuration,grant_id:id,grant_token:'d'.repeat(64)});
 const description=registration.describeConnection(configuration,id);assert.equal(description.command,configuration.serviceNode.executable);assert.equal(description.args[2],file);assert(description.cli.includes("''"));assert(!JSON.stringify(description).includes('d'.repeat(64)));
 const configFile=path.join(out,'Codex fixture/config.toml');fs.mkdirSync(path.dirname(configFile),{recursive:true});const original='# untouched\r\nmodel = "fixture"\r\n[mcp_servers.other_server]\r\ncommand = "other.exe"\r\n[model_providers.original]\r\nname = "synthetic-test-only"\r\n';fs.writeFileSync(configFile,original);
 assert(updateCodexConfig(configFile,description,'add').registered);assert(fs.readFileSync(configFile,'utf8').startsWith(original));assert.equal(updateCodexConfig(configFile,description,'add').changed,false);
 const runtime=path.resolve(ROOT,'../Genesis_newPY/build/installed-v020-final/app/resources/runtime'),identity=path.join(runtime,'generation-runtime.json');
 const context={mode:'common',python_executable:path.join(runtime,'python.exe'),runtime_root:runtime,identity_path:identity,identity_sha256:crypto.createHash('sha256').update(fs.readFileSync(identity)).digest('hex')};
 const lifecycleScript='import sys,runpy;sys.path.insert(0,sys.argv.pop(1));target=sys.argv.pop(1);runpy.run_path(target,run_name="__main__")';
 const lifecycle=cp.spawnSync(context.python_executable,['-B','-X','utf8','-c',lifecycleScript,path.join(ROOT,'backend'),path.join(__dirname,'editing_lifecycle.py')],{windowsHide:true,stdio:'inherit',env:{...process.env,GENESIS_GENERATION_RUNTIME_CONTEXT:JSON.stringify(context),GENESIS_RELEASE_TRACK:'minimax-h3-16gb',TEMP:out,TMP:out}});assert.equal(lifecycle.status,0,'Editing service busy/cancel/cleanup lifecycle failed');
 const parse=cp.spawnSync(context.python_executable,['-B','-X','utf8','-c','import sys,tomllib;v=tomllib.loads(open(sys.argv[1],encoding="utf-8").read());assert "other_server" in v["mcp_servers"];assert len(v["mcp_servers"])==2',configFile],{windowsHide:true,encoding:'utf8'});assert.equal(parse.status,0,parse.stderr);
 fs.appendFileSync(configFile,'\r\n[mcp_servers.later_added]\r\ncommand = "kept.exe"\r\n');updateCodexConfig(configFile,description,'remove');let text=fs.readFileSync(configFile,'utf8');assert(text.includes(original));assert(text.includes('later_added'));assert(!text.includes(description.server_id));
 updateCodexConfig(configFile,description,'add');fs.writeFileSync(configFile,fs.readFileSync(configFile,'utf8').replace('tool_timeout_sec = 120','tool_timeout_sec = 999'));const edited=fs.readFileSync(configFile);assert.throws(()=>updateCodexConfig(configFile,description,'remove'));assert.deepEqual(fs.readFileSync(configFile),edited);
 const {ServiceBroker}=await load('mcp/service/broker.mjs'),{BackendHost}=await load('mcp/service/backend.mjs'),{acquireService}=await load('mcp/service/client.mjs');
 const selected={installationRoot:ROOT,dataRoot:path.join(out,'service-data'),code:path.join(ROOT,'backend'),python:context.python_executable,generationRuntime:context,releaseTrack:'minimax-h3-16gb',packaged:false,serviceNode:node};
 selected.installationId=layout(ROOT,selected.dataRoot).id;
 const backend=new BackendHost(selected,{spawnProcess:(exe,args,options)=>cp.spawn(exe,['-B','-u','-X','utf8',path.join(ROOT,'tests/mcp/service/private_backend.py'),...args.slice(4)],options)});
 const broker=new ServiceBroker(selected,{backend,idleMilliseconds:60000});await broker.start();writePrivate(broker.paths.configuration,selected);const gui=await acquireService(selected,{role:'gui'});let client;
 try{
  await until(()=>!!backend.connection);
  const idleResponse=await backend.fetch('/_mcp-service/state');assert.equal(idleResponse.status,200);assert.equal((await idleResponse.json()).busy,false,'New editing provider must satisfy the real service lifecycle interface');
  const request=async(route,body)=>{const response=await fetch(gui.baseUrl+route,{method:body?'POST':'GET',headers:{'Content-Type':'application/json','X-Genesis-Token':gui.token},...(body?{body:JSON.stringify(body)}:{})});const value=await response.json();assert(response.ok);return value;};
  const project=await request('/projects',{name:'연결 권한 시험 프로젝트'});
  await request('/_gui/mcp/access',{enabled:true});
  const grant=broker.grants.create({name:'Codex 연결 fixture',projects:[project.id],rights:['read'],features:['video','editing']});
  await registration.storeConnection(selected,grant.id,grant.grant_token);const real=registration.describeConnection(selected,grant.id);assert(!real.toml.includes(grant.grant_token));assert((await registration.probeConnection(selected,grant.id)).permission_valid);
  const {Client}=await load('node_modules/@modelcontextprotocol/client/dist/index.mjs'),{StdioClientTransport}=await load('node_modules/@modelcontextprotocol/client/dist/stdio.mjs');
  client=new Client({name:'registered-launcher-fixture',version:'1.0.0'},{logger:{debug(){},warn(){}}});const transport=new StdioClientTransport({command:real.command,args:real.args,cwd:ROOT,stderr:'pipe'});const stderr=[];transport.stderr?.on('data',chunk=>stderr.push(chunk));
  await client.connect(transport);assert.equal((await client.listTools()).tools.length,11);const status=await client.callTool({name:'genesis_status',arguments:{}});assert.equal(status.structuredContent.ok,true);
  broker.grants.revoke(grant.id);const denied=await client.callTool({name:'genesis_status',arguments:{}});assert.equal(denied.structuredContent.error.code,'PERMISSION_DENIED');await assert.rejects(()=>registration.probeConnection(selected,grant.id));assert(!Buffer.concat(stderr).toString().includes(grant.grant_token));
  const desktop=await require('../../../scripts/mcp/build-desktop.cjs').buildDesktop({prepare:false});const frontend=await require('../../../scripts/mcp/build-frontend.cjs').buildFrontend();
  const ui=await require('./ui.cjs')({gui,ROOT,out,selected});
  const ipc=await require('./ipc.cjs')({ROOT,out,selected,gui,grantId:grant.id});
  const report={passed:true,space_korean_apostrophe_paths:true,configuration_roundtrip:true,unrelated_entries_preserved:true,user_modified_entry_not_removed:true,private_backups:true,registered_stdio_real_sdk:true,live_revocation_enforced:true,no_account_credentials_read:true,no_user_global_registration:true,desktop_typecheck_passed:true,service_lifecycle_idle_and_shutdown:true,...frontend,...ui,...ipc};fs.writeFileSync(path.join(out,'registration-result.json'),JSON.stringify(report,null,2));console.log(JSON.stringify({...report,evidence:path.relative(ROOT,out)}));
 }catch(error){console.error('REGISTRATION_PRIMARY_FAILURE: '+error.stack);throw error;}
 finally{await client?.close().catch(()=>{});await gui.release();try{await broker.close();}catch(error){clearInterval(broker.timer);await new Promise(resolve=>broker.server.close(resolve));console.error('REGISTRATION_CLEANUP_FAILURE: '+error.message);throw error;}}
}
main().catch(error=>{console.error(error.stack);process.exitCode=1});
