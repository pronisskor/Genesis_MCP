const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto'),{spawn,spawnSync}=require('node:child_process'),{pathToFileURL}=require('node:url');
const {ROOT}=require('../../../scripts/mcp/toolchain.cjs'),delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(read){const deadline=Date.now()+30000;for(;;){const answer=await read();if(answer)return answer;if(Date.now()>deadline)throw Error('Protocol fixture observation timed out');await delay(50);}}
async function main(){
 const importRoot=file=>import(pathToFileURL(path.join(ROOT,file)).href);
 const {Client}=await importRoot('node_modules/@modelcontextprotocol/client/dist/index.mjs'),{StdioClientTransport}=await importRoot('node_modules/@modelcontextprotocol/client/dist/stdio.mjs');
 const {ServiceBroker}=await importRoot('mcp/service/broker.mjs'),{BackendHost}=await importRoot('mcp/service/backend.mjs'),{acquireService}=await importRoot('mcp/service/client.mjs'),{layout,writePrivate}=await importRoot('mcp/service/layout.mjs');
 const {parseCall,tools}=await importRoot('mcp/contracts.mjs'),{publicData}=await importRoot('mcp/security.mjs');
 const maintenance=await importRoot('mcp/service/maintenance.mjs');
 const out=path.join(ROOT,'build/mcp-tests/protocol-'+Date.now()+'-한글 space');fs.mkdirSync(out,{recursive:true});
 const runtime=path.resolve(ROOT,'../Genesis_newPY/build/installed-v020-final/app/resources/runtime'),python=path.join(runtime,'python.exe'),identity=path.join(runtime,'generation-runtime.json');
 const context={mode:'common',python_executable:python,runtime_root:runtime,identity_path:identity,identity_sha256:crypto.createHash('sha256').update(fs.readFileSync(identity)).digest('hex')};
 const configuration={installationRoot:ROOT,dataRoot:path.join(out,'owned-data'),code:path.join(ROOT,'backend'),python,generationRuntime:context,serviceNode:require('../../../scripts/mcp/node-runtime.cjs').selected(),packaged:false};
 const paths=layout(ROOT,configuration.dataRoot);configuration.installationId=paths.id;
 const backend=new BackendHost(configuration,{spawnProcess:(executable,args,options)=>spawn(executable,['-B','-u','-X','utf8',path.join(__dirname,'private_backend.py'),...args.slice(4)],options)});
 const broker=new ServiceBroker(configuration,{backend,idleMilliseconds:60000}),clients=[];
 await broker.start();writePrivate(paths.configuration,configuration);
 const gui=await acquireService(configuration,{role:'gui'});
 const guiCall=async(route,body)=>{const response=await fetch(gui.baseUrl+route,{method:body?'POST':'GET',headers:{'X-Genesis-Token':gui.token,'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});return {status:response.status,value:await response.json()};};
 async function connect(grant,mode,selected=configuration){
  const client=new Client({name:'owner-name-does-not-authorize',version:'1.0.0'},{versionNegotiation:{mode},logger:{debug(){},warn(){}}});
  const transport=new StdioClientTransport({command:configuration.serviceNode.executable,args:[path.join(ROOT,'mcp/stdio.mjs'),'--config',layout(ROOT,selected.dataRoot).configuration,'--grant-id',grant.id],env:{...Object.fromEntries(Object.entries(process.env).filter(([,value])=>typeof value==='string')),GENESIS_MCP_GRANT_TOKEN:grant.grant_token},cwd:ROOT,stderr:'pipe'});
  let stderr='';transport.stderr?.on('data',data=>{stderr+=data});await client.connect(transport);clients.push(client);
  return {client,transport,stderr:()=>stderr};
 }
 try{
  await until(()=>!!backend.connection);
  const project=(await guiCall('/projects',{name:'MCP protocol A'})).value,other=(await guiCall('/projects',{name:'MCP protocol B'})).value;
  assert.equal((await guiCall('/_gui/mcp/access')).value.enabled,false);
  assert.equal((await guiCall('/_gui/mcp/access',{enabled:true})).value.enabled,true);
  const grant=(await guiCall('/_gui/mcp/grants',{name:'fixture only',projects:[project.id],rights:['read','write','generate','cancel'],features:['image'],setup_features:[],import_roots:[]})).value;
  assert(grant.grant_token);assert(!(JSON.stringify((await guiCall('/_gui/mcp/grants')).value)).includes(grant.grant_token));
  const modern=await connect(grant,{pin:'2026-07-28'}),legacy=await connect(grant,'legacy');
  const listed=await modern.client.listTools();assert.equal(listed.tools.length,11);assert.deepEqual(listed.tools.map(tool=>tool.name).sort(),Object.keys(tools).sort());assert(listed.tools.every(tool=>tool.outputSchema));
  const call=async(connection,name,args)=>(await connection.client.callTool({name,arguments:args})).structuredContent;
  for(const connection of [modern,legacy]){
   const status=await call(connection,'genesis_status',{});assert.equal(status.data.manager,'CacheAwareJobs');assert(!JSON.stringify(status).includes('private-fixture-token'));assert(!JSON.stringify(status).includes(configuration.dataRoot));
   const allowed=await call(connection,'genesis_projects',{action:'get',project_id:other.id});assert.equal(allowed.ok,true);
   const denied=await call(connection,'genesis_projects',{action:'get',project_id:'app-agent-workspace'});assert.equal(denied.error.code,'PERMISSION_DENIED');
   const invalid=await connection.client.callTool({name:'genesis_results',arguments:{action:'list',project_id:project.id,limit:25}});assert.equal(invalid.isError,true);
   const injection=await connection.client.callTool({name:'genesis_projects',arguments:{action:'get',project_id:other.id,authorization:{owner:true}}});assert.equal(injection.isError,true);
  }
  for(const relative_path of ['../secret.png','D:\\secret.png','/secret.png','sub/../../secret.png'])assert.throws(()=>parseCall('genesis_assets',{action:'import',project_id:project.id,request_key:'path',kind:'image',root_id:'chosen',relative_path}));
  assert.equal(publicData({token:'private',path:'C:\\private\\secret.png'}).path,'[앱 내부 위치]');
  const args={project_id:project.id,request_key:'durable-one',kind:'image',request:{prompt:'CPU protocol fixture',width:256,height:256}};
  const first=await call(modern,'genesis_submit',args);assert.equal(first.ok,true);assert(first.data.accepted);
  await modern.client.close();
  const reconnected=await connect(grant,{pin:'2026-07-28'});
  const retries=await Promise.all(Array.from({length:8},()=>call(reconnected,'genesis_submit',args)));assert(retries.every(row=>row.data.job_id===first.data.job_id));
  const conflict=await call(legacy,'genesis_submit',{...args,request:{...args.request,prompt:'changed'}});assert.equal(conflict.error.code,'REQUEST_CONFLICT');
  const metrics=await guiCall('/fixture/metrics');assert.equal(metrics.value.manager,'CacheAwareJobs');assert.equal(metrics.value.gpu_worker_threads,1);
  await until(async()=>{const result=await call(legacy,'genesis_job',{action:'get',project_id:project.id,kind:'image',job_id:first.data.job_id});return result.data.state==='running';});
  // EOF and a cancelled MCP response do not call the app's explicit cancel endpoint.
  const controller=new AbortController();const waiting=reconnected.client.callTool({name:'genesis_job',arguments:{action:'get',project_id:project.id,kind:'image',job_id:first.data.job_id}},{signal:controller.signal});controller.abort('fixture stop waiting');await waiting.catch(()=>{});
  const alive=await call(legacy,'genesis_job',{action:'get',project_id:project.id,kind:'image',job_id:first.data.job_id});assert.equal(alive.data.state,'running');
  fs.writeFileSync(path.join(configuration.dataRoot,'release-fixture-job'),'release');
  await until(async()=>{const result=await call(legacy,'genesis_job',{action:'get',project_id:project.id,kind:'image',job_id:first.data.job_id});return result.data.state==='completed';});
  const saved=JSON.parse(fs.readFileSync(path.join(configuration.dataRoot,'projects',project.id,'project.json')));assert.equal(saved.results.length,1);
  fs.unlinkSync(path.join(configuration.dataRoot,'release-fixture-job'));
  const second=await call(legacy,'genesis_submit',{...args,request_key:'explicit-cancel'});assert(second.data.job_id);
  await until(async()=>{const result=await call(legacy,'genesis_job',{action:'get',project_id:project.id,kind:'image',job_id:second.data.job_id});return result.data.state==='running';});
  await call(legacy,'genesis_job',{action:'cancel',project_id:project.id,kind:'image',job_id:second.data.job_id,request_key:'cancel-second'});
  await until(async()=>{const result=await call(legacy,'genesis_job',{action:'get',project_id:project.id,kind:'image',job_id:second.data.job_id});return result.data.state==='cancelled';});
  await guiCall('/_gui/mcp/revoke',{id:grant.id});
  const revoked=await call(legacy,'genesis_projects',{action:'get',project_id:project.id});assert.equal(revoked.error.code,'PERMISSION_DENIED');
  assert(!modern.stderr().includes(grant.grant_token));assert(!legacy.stderr().includes(configuration.dataRoot));
  const emptyConfiguration={installationRoot:ROOT,dataRoot:path.join(out,'without-python'),code:path.join(ROOT,'backend')};
  const emptyBroker=new ServiceBroker(emptyConfiguration,{idleMilliseconds:60000});await emptyBroker.start();writePrivate(layout(ROOT,emptyConfiguration.dataRoot).configuration,emptyConfiguration);
  try{
   emptyBroker.grants.setEnabled(true);const emptyGrant=emptyBroker.grants.create({name:'no-runtime fixture',projects:[project.id],rights:['read','generate'],features:['image']});
   const empty=await connect(emptyGrant,{pin:'2026-07-28'},emptyConfiguration);
   assert.equal((await empty.client.listTools()).tools.length,11);
   assert.equal((await call(empty,'genesis_status',{})).data.setup_required,true);
   assert.equal((await call(empty,'genesis_submit',args)).error.code,'NEEDS_SETUP');await empty.client.close();
   const transaction={owner_pid:process.pid,transaction_id:crypto.randomBytes(16).toString('hex')};
   maintenance.beginMaintenance(emptyBroker.paths,transaction);
   await assert.rejects(acquireService(emptyConfiguration,{role:'mcp'}),error=>error.code==='SERVICE_DRAINING');
   assert.throws(()=>maintenance.finishMaintenance(emptyBroker.paths,{...transaction,transaction_id:'f'.repeat(32)}));
   maintenance.finishMaintenance(emptyBroker.paths,transaction);maintenance.assertAvailable(emptyBroker.paths);
  }finally{await emptyBroker.close();}
  const report={passed:true,sdk:'2.5.0',schemas:'zod@4.6.7',official_stdio_client:true,modern_protocol:'2026-07-28',legacy_client_mode:'legacy',tools:11,actual_manager:'CacheAwareJobs',same_job_after_eof_and_retries:true,actual_cpu_fixture_results:1,explicit_cancel_enforced:true,without_python_tools_and_status:true,permission_revoke_enforced:true,unknown_fields_and_path_escape_rejected:true,actual_gpu_inference:false};
  fs.writeFileSync(path.join(out,'protocol-result.json'),JSON.stringify(report,null,2));
  const pythonTest=spawnSync(python,['-B','-X','utf8','-c',"import sys,unittest;sys.path.insert(0,sys.argv[1]);sys.path.insert(0,sys.argv[2]);r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('test_mcp_authorization'));sys.exit(not r.wasSuccessful())",path.join(ROOT,'backend'),path.join(ROOT,'backend/tests')],{cwd:ROOT,stdio:'inherit',windowsHide:true,env:{...process.env,TEMP:out,TMP:out,PYTHONDONTWRITEBYTECODE:'1',GENESIS_GENERATION_RUNTIME_CONTEXT:JSON.stringify(context),GENESIS_RELEASE_TRACK:'minimax-h3-16gb'}});assert.equal(pythonTest.status,0,'Actual application authorization and response-loss recovery');
  console.log(JSON.stringify({...report,evidence:path.relative(ROOT,out).replaceAll('\\','/')}));
 }finally{await Promise.allSettled(clients.map(client=>client.close()));await gui.release().catch(()=>{});fs.writeFileSync(path.join(configuration.dataRoot,'release-fixture-job'),'cleanup');await broker.close();}
}
main().catch(error=>{console.error(error.stack||error.message);process.exitCode=1;});
