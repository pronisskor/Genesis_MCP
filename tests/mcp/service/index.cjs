const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto'),{spawn,spawnSync}=require('node:child_process'),{pathToFileURL}=require('node:url');
const {ROOT}=require('../../../scripts/mcp/toolchain.cjs'),{buildDesktop}=require('../../../scripts/mcp/build-desktop.cjs');
const delay=milliseconds=>new Promise(resolve=>setTimeout(resolve,milliseconds));
async function until(read,{timeout=30000,label='lifecycle'}={}){const stop=Date.now()+timeout;let lastError;for(;;){try{const value=await read();if(value)return value;}catch(error){lastError=error;}if(Date.now()>stop)throw Error(label+' observation timed out.'+(lastError?' Last error: '+lastError.message:''));await delay(100);}}
async function main(){
 assert.equal(process.platform,'win32','This stage verifies Windows executable and OS lease behavior.');
 const out=path.join(ROOT,'build/mcp-tests/service-'+Date.now()+'-한글 fixture');fs.mkdirSync(out,{recursive:true});
 const {acquireService}=await import(pathToFileURL(path.join(ROOT,'mcp/service/client.mjs')).href);
 const {processAlive}=await import(pathToFileURL(path.join(ROOT,'mcp/service/layout.mjs')).href);
 const build=await buildDesktop();
 const native=await require('./native-probe.cjs').nativeTransport(out);
 const runtime=path.resolve(ROOT,'../Genesis_newPY/build/installed-v020-final/app/resources/runtime');
 assert(fs.existsSync(path.join(runtime,'python.exe')),'The explicit verified development runtime is required.');
 const identity=path.join(runtime,'generation-runtime.json'),sha=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
 const selectedNode=require('../../../scripts/mcp/node-runtime.cjs').selected();
 const configuration={installationRoot:ROOT,dataRoot:path.join(out,'owned-data'),code:path.join(ROOT,'backend'),python:path.join(runtime,'python.exe'),generationRuntime:{mode:'common',python_executable:path.join(runtime,'python.exe'),runtime_root:runtime,identity_path:identity,identity_sha256:sha(identity)},releaseTrack:'minimax-h3-16gb',packaged:false,serviceNode:selectedNode,fixtureLaunchCounter:path.join(out,'backend-launches.jsonl')};
 const candidates=[],leases=[];
 const launch=file=>{const child=spawn(selectedNode.executable,[path.join(__dirname,'fixture.mjs'),'--config',file],{windowsHide:true,detached:true,stdio:'ignore'});child.unref();candidates.push(child);return child;};
 const options=role=>({role,launch,heartbeatMilliseconds:250});
 const unrelated=spawn(process.execPath,['-e','setInterval(()=>{},1000)'],{windowsHide:true,stdio:'ignore'});
 let lastBroker;
 async function request(lease,route,body,method){const response=await fetch(lease.baseUrl+route,{method:method||(body?'POST':'GET'),headers:{'Content-Type':'application/json','X-Genesis-Token':lease.token},...(body?{body:JSON.stringify(body)}:{})});const value=await response.json();return {response,value};}
 try{
  const initial=await Promise.all([acquireService(configuration,options('gui')),acquireService(configuration,options('mcp')),acquireService(configuration,options('mcp'))]);leases.push(...initial);
  const [gui,mcp1,mcp2]=initial;
  await until(async()=>{const value=await gui.status();return value.backend_ready?value:false;});
  const statusA=await gui.status(),statusB=await mcp1.status(),statusC=await mcp2.status();
  assert.equal(statusA.backend_pid,statusB.backend_pid);assert.equal(statusA.backend_pid,statusC.backend_pid);
  const backendPid=statusA.backend_pid;
  assert.equal(fs.readFileSync(configuration.fixtureLaunchCounter,'utf8').trim().split('\n').length,1,'Only one Python backend can be launched.');
  const denied=await request(mcp1,'/projects');assert.equal(denied.response.status,403);
  const created=await request(gui,'/projects',{name:'MCP CPU lifecycle fixture'});assert.equal(created.response.status,200,JSON.stringify(created.value));
  const project=created.value,body={project_id:project.id,prompt:'CPU fixture only, no inference model',width:256,height:256,num_images:1,seed:6};
  const submitted=await request(gui,'/jobs/image',body);assert.equal(submitted.response.status,200,JSON.stringify(submitted.value));
  const job=submitted.value;
  await until(async()=>{const row=await request(gui,'/jobs/'+job.id);return row.value.state==='running';});
  const metrics=(await request(gui,'/fixture/metrics')).value;
  assert.equal(metrics.manager,'CacheAwareJobs');assert.equal(metrics.gpu_worker_threads,1);
  assert(metrics.same_queue_manager&&metrics.same_voice_manager&&metrics.same_music_manager);
  const deniedShutdown=await request(gui,'/_mcp-service/shutdown',undefined,'POST');assert.equal(deniedShutdown.response.status,409);
  const busyCode="import sys;sys.path.insert(0,"+JSON.stringify(configuration.code)+");from genesis.runtime.server import backend_lifetime_lease,BackendLeaseBusyError\ntry:\n with backend_lifetime_lease("+JSON.stringify(ROOT)+"):print('LEASE_ACQUIRED')\nexcept BackendLeaseBusyError:\n print('LEASE_BUSY');sys.exit(7)";
  const probe=spawnSync(configuration.python,['-B','-c',busyCode],{windowsHide:true,encoding:'utf8'});
  assert.equal(probe.status,7,probe.stdout+probe.stderr);assert(probe.stdout.includes('LEASE_BUSY'));
  const descriptor=JSON.parse(fs.readFileSync(path.join(configuration.dataRoot,'service/connection.json'),'utf8'));
  const originalBroker=candidates.find(child=>child.pid===descriptor.pid);assert(originalBroker,'Only an owned fixture process may be fault-injected.');
  originalBroker.kill('SIGKILL');await until(()=>!processAlive(originalBroker.pid),{label:'owned broker process exit'});
  assert(processAlive(backendPid),'Broker failure must not kill a running backend.');
  const reconnected=await acquireService(configuration,options('gui'));leases.push(reconnected);
  const beforeRecovery=await reconnected.status();fs.writeFileSync(path.join(out,'recovery-start.json'),JSON.stringify({backend_pid:backendPid,backend_alive:processAlive(backendPid),broker_status:beforeRecovery},null,2));
  const recovered=await until(async()=>{const value=await reconnected.status();return value.backend_ready?value:false;},{label:'backend adoption'});
  assert.equal(recovered.backend_pid,backendPid,'Reconnect must adopt the existing Python process.');
  assert.equal(fs.readFileSync(configuration.fixtureLaunchCounter,'utf8').trim().split('\n').length,1);
  fs.writeFileSync(path.join(configuration.dataRoot,'release-fixture-job'),'release');
  await until(async()=>{const row=await request(reconnected,'/jobs/'+job.id);return row.value.state==='completed';});
  fs.unlinkSync(path.join(configuration.dataRoot,'release-fixture-job'));
  const second=await request(reconnected,'/jobs/image',body);assert.equal(second.response.status,200);
  await until(async()=>{const row=await request(reconnected,'/jobs/'+second.value.id);return row.value.state==='running';});
  lastBroker=JSON.parse(fs.readFileSync(path.join(configuration.dataRoot,'service/connection.json'),'utf8')).pid;
  await Promise.allSettled(leases.map(lease=>lease.release()));
  await delay(1200);assert(processAlive(lastBroker)&&processAlive(backendPid),'No-client work must remain alive until publication finishes.');
  assert.equal(unrelated.exitCode,null,'An unrelated process must remain alive.');
  fs.writeFileSync(path.join(configuration.dataRoot,'release-fixture-job'),'release');
  const recordFile=path.join(configuration.dataRoot,'projects',project.id,'project.json');
  const saved=await until(()=>{const row=JSON.parse(fs.readFileSync(recordFile));return row.results.length===2?row:false;});
  assert(saved.results.every(result=>fs.existsSync(result.path)));
  await until(()=>!processAlive(lastBroker)&&!processAlive(backendPid),{timeout:45000});
  const releaseCode="import sys;sys.path.insert(0,"+JSON.stringify(configuration.code)+");from genesis.runtime.server import backend_lifetime_lease\nwith backend_lifetime_lease("+JSON.stringify(ROOT)+"):print('LEASE_ACQUIRED')";
  const released=spawnSync(configuration.python,['-B','-c',releaseCode],{windowsHide:true,encoding:'utf8'});
  assert.equal(released.status,0,released.stdout+released.stderr);assert(released.stdout.includes('LEASE_ACQUIRED'));
  const noPython={installationRoot:ROOT,dataRoot:path.join(out,'no-python-data'),code:path.join(ROOT,'backend')};
  const empty=await acquireService(noPython,options('gui'));leases.push(empty);
  const emptyStatus=await empty.status();assert.equal(emptyStatus.backend_ready,false);assert.equal(emptyStatus.setup_required,true);
  const health=await request(empty,'/health');assert.equal(health.response.status,200);assert.equal(health.value.video_ready,false);
  const initialProjects=await request(empty,'/h3/projects');assert.equal(initialProjects.response.status,200);assert.deepEqual(initialProjects.value.projects,[]);assert.equal(initialProjects.value.setup_required,true);assert(initialProjects.value.workspace.startsWith('genesis-mcp-needs-setup-'));
  const initialEvents=await request(empty,'/jobs/events');assert.equal(initialEvents.response.status,200);assert.equal(initialEvents.value.baseline,true);assert.deepEqual(initialEvents.value.events,[]);
  const refused=await request(empty,'/jobs/image',body);assert.equal(refused.response.status,503);assert.equal(refused.value.error.code,'NEEDS_SETUP');
  await empty.release();
  const nativeRoot=path.resolve(ROOT,native.program),executable=await require('./native-probe.cjs').installServiceEntry(out,nativeRoot);
  const actualNative=await acquireService({installationRoot:nativeRoot,dataRoot:path.join(out,'native-service-data'),packaged:true,serviceLauncher:{mode:'electron',executable}},{role:'gui'});leases.push(actualNative);
  const nativeStatus=await actualNative.status();assert.equal(nativeStatus.service_ready,true);assert.equal(nativeStatus.backend_ready,false);
  const nativeState=JSON.parse(fs.readFileSync(path.join(out,'native-service-data/service/connection.json'),'utf8'));
  await actualNative.release();await until(()=>!processAlive(nativeState.pid),{timeout:45000});
  const report={passed:true,actual_create_app:true,actual_manager:metrics.manager,same_manager_for_queue_voice_music:true,one_generation_executor:true,clients:3,broker_restart_adopted_same_backend:true,lost_connections_preserve_publication:true,saved_cpu_fixture_results:saved.results.length,unrelated_process_untouched:true,installation_update_lease_busy_then_released:true,without_python_status_works:true,missing_runtime_returns_needs_setup:true,actual_packaged_headless_service_entry:true,native_transport:native,development_toolchain:build.development_toolchain,actual_gpu_inference:false,original_runtime_modified:false};
  fs.writeFileSync(path.join(out,'service-result.json'),JSON.stringify(report,null,2)+'\n');
  console.log(JSON.stringify({...report,evidence:path.relative(ROOT,out).replaceAll('\\','/')}));
 }finally{
  await Promise.allSettled(leases.map(lease=>lease.release()));
  if(unrelated.exitCode===null)unrelated.kill();
  const release=path.join(configuration.dataRoot,'release-fixture-job');try{fs.writeFileSync(release,'cleanup');}catch{}
 }
}
main().catch(error=>{console.error(error.stack||error.message);process.exitCode=1;});

