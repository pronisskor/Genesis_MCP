const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),crypto=require('node:crypto'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url');
const {ROOT}=require('../../../scripts/mcp/toolchain.cjs'),delay=n=>new Promise(r=>setTimeout(r,n));
async function until(fn,timeout=45000){const end=Date.now()+timeout;while(Date.now()<end){try{const r=await fn();if(r)return r;}catch{}await delay(100);}throw Error('E2E observation timeout');}
async function main(){
 const out=path.join(ROOT,'build/mcp-tests/e2e-'+Date.now());fs.mkdirSync(out,{recursive:true});const load=p=>import(pathToFileURL(path.join(ROOT,p)).href);
 const {acquireService}=await load('mcp/service/client.mjs'),{layout,processAlive}=await load('mcp/service/layout.mjs'),registration=await load('mcp/registration/connection.mjs');
 const runtime=path.resolve(ROOT,'../Genesis_newPY/build/installed-v020-final/app/resources/runtime'),identity=path.join(runtime,'generation-runtime.json');
 const context={mode:'common',python_executable:path.join(runtime,'python.exe'),runtime_root:runtime,identity_path:identity,identity_sha256:crypto.createHash('sha256').update(fs.readFileSync(identity)).digest('hex')};
 const configuration={installationRoot:ROOT,dataRoot:path.join(out,'owned-data'),code:path.join(ROOT,'backend'),python:context.python_executable,generationRuntime:context,releaseTrack:'minimax-h3-16gb',packaged:false,serviceNode:require('../../../scripts/mcp/node-runtime.cjs').selected(),fixtureLaunchCounter:path.join(out,'launches.txt')};
 const children=[],leases=[],clients=[];const launch=file=>{const child=cp.spawn(configuration.serviceNode.executable,[path.join(__dirname,'fixture.mjs'),'--config',file],{windowsHide:true,detached:true,stdio:'ignore'});child.unref();children.push(child);return child;};
 const options={role:'gui',launch,heartbeatMilliseconds:300};let gui,backendPid;
 const request=async(route,body,method)=>{const r=await fetch(gui.baseUrl+route,{method:method||(body?'POST':'GET'),headers:{'X-Genesis-Token':gui.token,'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});const v=await r.json();assert(r.ok,JSON.stringify(v));return v;};
 try{
  gui=await acquireService(configuration,options);leases.push(gui);await until(async()=>(await gui.status()).backend_ready);backendPid=(await gui.status()).backend_pid;
  const project=await request('/projects',{name:'외부 클라이언트 통합 시험'});
  await request('/_gui/mcp/access',{enabled:true});const grant=await request('/_gui/mcp/grants',{name:'외부 시험 연결',projects:[project.id],rights:['read','write','generate','cancel'],features:['image','video']});
  await registration.storeConnection(configuration,grant.id,grant.grant_token);const description=registration.describeConnection(configuration,grant.id);
  const {Client}=await load('node_modules/@modelcontextprotocol/client/dist/index.mjs'),{StdioClientTransport}=await load('node_modules/@modelcontextprotocol/client/dist/stdio.mjs');
  const connect=async()=>{const c=new Client({name:'e2e-actual-sdk',version:'1'},{logger:{debug(){},warn(){}}});await c.connect(new StdioClientTransport({command:description.command,args:description.args,cwd:ROOT,stderr:'pipe'}));clients.push(c);return c;};
  let first=await connect(),second=await connect();assert.equal((await first.listTools()).tools.length,11);
  const call=async(c,name,args)=>{const v=(await c.callTool({name,arguments:args})).structuredContent;assert(v.ok,JSON.stringify(v));return v.data;};
  const args={project_id:project.id,request_key:'lost-response-retry',kind:'image',request:{prompt:'Held CPU calculation on production manager',width:256,height:256}};
  const accepted=await call(first,'genesis_submit',args);await first.close();
  await until(async()=>(await call(second,'genesis_job',{action:'get',project_id:project.id,kind:'image',job_id:accepted.job_id})).state==='running');
  assert.equal((await call(second,'genesis_submit',args)).job_id,accepted.job_id);
  const before=await gui.status();await gui.release();
  const descriptor=JSON.parse(fs.readFileSync(layout(ROOT,configuration.dataRoot).descriptor));const owner=children.find(c=>c.pid===descriptor.pid);assert(owner);owner.kill('SIGKILL');await until(()=>!processAlive(owner.pid));assert(processAlive(before.backend_pid));
  gui=await acquireService(configuration,options);leases.push(gui);await until(async()=>(await gui.status()).backend_ready);assert.equal((await gui.status()).backend_pid,before.backend_pid);assert.equal(fs.readFileSync(configuration.fixtureLaunchCounter,'utf8').trim().split('\n').length,1);
  second=await connect();fs.writeFileSync(path.join(configuration.dataRoot,'release-fixture-job'),'release');
  await until(async()=>(await call(second,'genesis_job',{action:'get',project_id:project.id,kind:'image',job_id:accepted.job_id})).state==='completed');
  assert.equal((await call(second,'genesis_submit',args)).state,'completed');assert.equal((await call(second,'genesis_results',{action:'list',project_id:project.id})).total,1);
  fs.unlinkSync(path.join(configuration.dataRoot,'release-fixture-job'));const cancel=await call(second,'genesis_submit',{...args,request_key:'cancel-held'});
  await call(second,'genesis_job',{action:'cancel',project_id:project.id,request_key:'explicit-cancel',kind:'image',job_id:cancel.job_id});await until(async()=>(await call(second,'genesis_job',{action:'get',project_id:project.id,kind:'image',job_id:cancel.job_id})).state==='cancelled');
  await call(second,'genesis_status',{});
  const external=process.argv.includes('--external-clients')?await require('./external.cjs')({ROOT,out,description,project:project.id}):{external_clients:'not_run',official_sdk_transport:true};
  if(process.argv.includes('--external-clients')){const draft=await call(second,'genesis_draft',{action:'get',project_id:project.id,kind:'image'});assert(JSON.stringify(draft).includes('External Codex acceptance fixture'));}
  const unit=cp.spawnSync(context.python_executable,['-B','-X','utf8','-c',"import sys,unittest;sys.path.insert(0,sys.argv[1]);sys.path.insert(0,sys.argv[2]);r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('test_mcp_lifecycle'));sys.exit(not r.wasSuccessful())",path.join(ROOT,'backend'),path.join(ROOT,'backend/tests')],{cwd:ROOT,windowsHide:true,stdio:'inherit',env:{...process.env,GENESIS_GENERATION_RUNTIME_CONTEXT:JSON.stringify(context),GENESIS_RELEASE_TRACK:'minimax-h3-16gb',TEMP:out,TMP:out}});assert.equal(unit.status,0);
  const navigation=await require('./navigation.cjs')({ROOT,out}),expiry=await require('./expiry.cjs')({ROOT,out});
  const report={passed:true,profile:'cpu',actual_create_app:true,manager:'CacheAwareJobs',same_backend_after_broker_crash:true,gui_eof_does_not_cancel:true,same_request_key_one_result:true,explicit_cancel:true,...external,...navigation,...expiry,actual_gpu_inference:false,target_desktop_ram16_vram8_measured:false};fs.writeFileSync(path.join(out,'e2e-result.json'),JSON.stringify(report,null,2));console.log(JSON.stringify({...report,evidence:path.relative(ROOT,out)}));
 }finally{fs.writeFileSync(path.join(configuration.dataRoot,'release-fixture-job'),'cleanup');await Promise.allSettled(clients.map(c=>c.close()));await Promise.allSettled(leases.map(l=>l.release()));if(backendPid)await until(()=>!processAlive(backendPid),90000);}
}
main().catch(e=>{console.error(e.stack);process.exitCode=1;});
