const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),assert=require('node:assert/strict'),crypto=require('node:crypto'),{pathToFileURL}=require('node:url');
const ROOT=path.resolve(__dirname,'../../..'),sha=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex'),read=file=>JSON.parse(fs.readFileSync(file,'utf8'));
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function main(){
 const mode=process.argv[2]||'status',selection=path.resolve(process.argv[3]||path.join(ROOT,'build/mcp-capability-audit/paths.json')),assets=read(selection);
 const out=path.join(ROOT,'build/mcp-capability-audit/actual-'+mode+'-'+Date.now());fs.mkdirSync(out,{recursive:true});
 const data=path.join(out,'data');fs.mkdirSync(path.join(data,'setup'),{recursive:true});fs.mkdirSync(path.join(data,'mcp'),{recursive:true});
 fs.writeFileSync(path.join(data,'setup/feature-links.json'),JSON.stringify({schema_version:1,product:'com.genesis.mcp',paths:assets.bindings}));
 fs.writeFileSync(path.join(data,'mcp/hyperframes-toolchain.json'),JSON.stringify(assets.hyperframes));
 const runtime=assets.runtime,python=path.join(runtime,'python.exe'),identity=path.join(runtime,'generation-runtime.json');
 const context={mode:'common',python_executable:python,runtime_root:runtime,identity_path:identity,identity_sha256:sha(identity)};
 const configuration={installationRoot:ROOT,dataRoot:data,code:path.join(ROOT,'backend'),python,generationRuntime:context,modelRoot:assets.bindings.video_models,packaged:false,releaseTrack:'minimax-h3-16gb',addonRoot:assets.h3_support,serviceNode:assets.node};
 const load=file=>import(pathToFileURL(path.join(ROOT,file)).href),{ServiceBroker}=await load('mcp/service/broker.mjs'),{BackendHost}=await load('mcp/service/backend.mjs'),{acquireService}=await load('mcp/service/client.mjs'),{writePrivate,layout}=await load('mcp/service/layout.mjs');
 configuration.installationId=layout(ROOT,data).id;
 const log=path.join(out,'backend.log'),backend=new BackendHost(configuration,{spawnProcess:(exe,args,options)=>{
  const child=cp.spawn(exe,['-B','-u','-X','utf8',path.join(__dirname,'backend.py'),...args.slice(4)],{...options,env:{...options.env,GENESIS_CAPABILITY_PATHS:selection}});
  for(const stream of [child.stdout,child.stderr])stream.on('data',d=>fs.appendFileSync(log,String(d).replaceAll(options.env.GENESIS_SESSION_TOKEN,'[session]')));return child;
 }}),broker=new ServiceBroker(configuration,{backend,idleMilliseconds:60000});
 let client,gui,grant;const report={mode,actual_sdk:true,actual_create_app:true,actual_calculation:true,explicit_test_asset_paths:true,actions:[],jobs:[]};
 const save=()=>fs.writeFileSync(path.join(out,'result.json'),JSON.stringify(report,null,2));
 const until=async(fn,timeout=60000)=>{const end=Date.now()+timeout;for(;;){const result=await fn();if(result)return result;assert(Date.now()<end,'Timed out: '+out);await delay(150)}};
 try{
  await broker.start();writePrivate(broker.paths.configuration,configuration);gui=await acquireService(configuration,{role:'gui'});await until(()=>!!backend.connection);
  const {Client}=await load('node_modules/@modelcontextprotocol/client/dist/index.mjs'),{StdioClientTransport}=await load('node_modules/@modelcontextprotocol/client/dist/stdio.mjs');
  const fixture=path.join(out,'fixtures');fs.mkdirSync(fixture);broker.grants.setEnabled(true);grant=broker.grants.create({name:'Actual capability verification',project_scope:'all',projects:[],allow_create:true,rights:['read','write','generate','cancel','edit','install'],features:['video','image','voice','music','upscale','cut','editing'],setup_features:[],import_roots:[{id:'fixture',path:fixture}]});
  client=new Client({name:'actual-capability-audit',version:'1'},{logger:{debug(){},warn(){}}});await client.connect(new StdioClientTransport({command:assets.node.executable,args:[path.join(ROOT,'mcp/stdio.mjs'),'--config',broker.paths.configuration,'--grant-id',grant.id],env:{...process.env,GENESIS_MCP_GRANT_TOKEN:grant.grant_token},cwd:ROOT,stderr:'pipe'}));
  const call=async(tool,args)=>{const response=(await client.callTool({name:tool,arguments:args})).structuredContent;report.actions.push({tool,action:args.action,ok:response.ok,error:response.error?.code});save();assert(response.ok,JSON.stringify({tool,response}));return response.data};
  report.server=client.getServerVersion();report.status=await call('genesis_status',{});save();
  console.log('FEATURES',JSON.stringify(report.status.features));
  const project=await call('genesis_projects',{action:'create',request_key:'audit-project',name:'MCP 기능 검증 '+mode}),projectId=project.project_id;report.project_id=projectId;
  const run=async(kind,request,timeout=1200000)=>{
   const job=await call('genesis_submit',{project_id:projectId,request_key:'actual-'+kind,kind,request});const record={kind,job_id:job.job_id};report.jobs.push(record);save();let state,last;
   await until(async()=>{state=await call('genesis_job',{action:'get',project_id:projectId,kind,job_id:job.job_id});const label=state.state+' '+state.phase+' '+Math.floor(100*(state.progress||0));if(label!==last){console.log(kind,label);last=label}record.state=state;save();return ['completed','failed','cancelled','interrupted'].includes(state.state)},timeout);
   assert.equal(state.state,'completed','Actual '+kind+' failed; inspect owned logs in '+out);return {job,state};
  };
  const renderFixture=(name,color)=>{const file=path.join(fixture,name+'.mp4');cp.execFileSync(assets.hyperframes.ffmpeg,['-v','error','-f','lavfi','-i','color=c='+color+':s=320x180:r=24:d=1','-f','lavfi','-i','sine=frequency=440:duration=1','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-shortest','-y',file],{windowsHide:true});return file};
  if(mode==='voice')await run('voice',{mode:'speech',text:'안녕하세요. 음성 연결을 확인합니다.',gender:'male',age:'50s',mood:'calm',voice_type:'natural'});
  if(mode==='video'){
   cp.execFileSync(assets.hyperframes.ffmpeg,['-v','error','-f','lavfi','-i','testsrc2=size=512x288:rate=1','-frames:v','1','-y',path.join(fixture,'BG_test.png')],{windowsHide:true});
   const asset=await call('genesis_assets',{action:'import',project_id:projectId,request_key:'h3-reference',kind:'image',purpose:'h3_reference',root_id:'fixture',relative_path:'BG_test.png'});
   await run('video',{model_id:'minimax-h3',prompt:'A still studio test composition based on <Picture 1>. The colored shapes remain in position. The camera stays fixed. No speech.',reference_image_paths:[asset.asset_id],duration_seconds:3,fps:24,seed:188,sampler:'lcm',upscale_factor:2,h3_first_pass_steps:6,h3_refine_steps:1,h3_randomize_seed:false,resolution:{preset:'540p',ratio:'16:9',ratio_basis:'video',source_size_auto:false,source_size_explicit:false}},2400000);
  }
  if(mode==='music')await run('music',{caption:'An original gentle acoustic instrumental, warm piano, simple steady rhythm, no vocals.',instrumental:true,duration_seconds:10,language:'unknown',bpm:100,seed:31,keyscale:'C major',timesignature:'4'});
  if(mode==='editing'){
   const ids=[];for(const [name,color]of [['red','red'],['blue','blue']]){renderFixture(name,color);const row=await call('genesis_assets',{action:'import',project_id:projectId,request_key:'import-'+name,kind:'video',purpose:'editing',root_id:'fixture',relative_path:name+'.mp4'});ids.push(row.asset_id)}
   const edit=await call('genesis_edit',{action:'create',project_id:projectId,request_key:'create-edit',asset_ids:ids,name:'두 장면 순서 확인'});
   await call('genesis_edit',{action:'get',project_id:projectId,edit_id:edit.edit_id});
   const plan=edit.plan;plan.revision=2;plan.viewport={width:320,height:180};plan.captions=[{id:'caption',start:0,end:1.8,text:'MCP 편집 검증'}];
   await call('genesis_edit',{action:'update',project_id:projectId,request_key:'update-edit',edit_id:edit.edit_id,expected_revision:1,plan});
   await call('genesis_edit',{action:'preview',project_id:projectId,edit_id:edit.edit_id,revision:2});
   await call('genesis_edit',{action:'validate',project_id:projectId,edit_id:edit.edit_id,revision:2});
   const accepted=await call('genesis_edit',{action:'render',project_id:projectId,request_key:'render-edit',edit_id:edit.edit_id,revision:2});
   let state;await until(async()=>{state=await call('genesis_job',{action:'get',project_id:projectId,kind:'editing',job_id:accepted.job_id});return ['completed','failed','cancelled'].includes(state.state)},240000);
   report.jobs.push({kind:'editing',job_id:accepted.job_id,state});save();assert.equal(state.state,'completed');
  }
  if(mode!=='status'){report.results=await call('genesis_results',{action:'list',project_id:projectId,kind:mode==='editing'?'editing':mode});assert(report.results.total>0);report.saved_project=path.join(data,'projects',projectId,'project.json')}
  report.passed=true;save();console.log(JSON.stringify({passed:true,evidence:out}));
 }catch(error){report.passed=false;report.failure=error.message;save();throw error}
 finally{await client?.close().catch(()=>{});if(grant)broker.grants.revoke(grant.id);await gui?.release().catch(()=>{});await broker.close()}
}
main().catch(error=>{console.error(error.stack);process.exitCode=1});
