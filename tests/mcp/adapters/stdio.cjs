const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),{spawn}=require('node:child_process'),{pathToFileURL}=require('node:url');
module.exports=async function stdioTest(configuration,out){
 const {ROOT}=require('../../../scripts/mcp/toolchain.cjs'),load=file=>import(pathToFileURL(path.join(ROOT,file)).href);
 const {Client}=await load('node_modules/@modelcontextprotocol/client/dist/index.mjs'),{StdioClientTransport}=await load('node_modules/@modelcontextprotocol/client/dist/stdio.mjs');
 const {ServiceBroker}=await load('mcp/service/broker.mjs'),{BackendHost}=await load('mcp/service/backend.mjs'),{acquireService}=await load('mcp/service/client.mjs'),{layout,writePrivate}=await load('mcp/service/layout.mjs');
 const selected={...configuration,installationRoot:ROOT,dataRoot:path.join(out,'stdio-data'),code:path.join(ROOT,'backend'),python:configuration.generationRuntime.python_executable,packaged:false,serviceNode:require('../../../scripts/mcp/node-runtime.cjs').selected()};
 selected.installationId=layout(ROOT,selected.dataRoot).id;
 const backend=new BackendHost(selected,{spawnProcess:(executable,args,options)=>spawn(executable,['-B','-u','-X','utf8',path.join(__dirname,'private_backend.py'),...args.slice(4)],options)});
 const broker=new ServiceBroker(selected,{backend,idleMilliseconds:60000});await broker.start();writePrivate(broker.paths.configuration,selected);
 const gui=await acquireService(selected,{role:'gui'});let client;
 const until=async read=>{const deadline=Date.now()+30000;while(!await read()){if(Date.now()>deadline)throw Error('Adapter stdio observation timed out');await new Promise(resolve=>setTimeout(resolve,50));}};
 try{
  await until(()=>!!backend.connection);
  const chosen=path.join(out,'선택 자료');fs.mkdirSync(chosen);fs.writeFileSync(path.join(chosen,'pixel.png'),Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=','base64'));
  const grant=broker.grants.create({name:'SDK adapter fixture',projects:[],rights:['read','write','generate','cancel'],features:['image'],allow_create:true,import_roots:[{id:'chosen',path:chosen}]});
  client=new Client({name:'adapter-test',version:'1.0.0'},{versionNegotiation:{mode:{pin:'2026-07-28'}},logger:{debug(){},warn(){}}});
  const transport=new StdioClientTransport({command:selected.serviceNode.executable,args:[path.join(ROOT,'mcp/stdio.mjs'),'--config',broker.paths.configuration,'--grant-id',grant.id],env:{...Object.fromEntries(Object.entries(process.env).filter(([name,value])=>typeof value==='string'&&/^(SystemRoot|SystemDrive|USERPROFILE|APPDATA|LOCALAPPDATA|USERNAME|USERDOMAIN|PATH|TEMP|TMP|COMSPEC)$/i.test(name))),GENESIS_MCP_GRANT_TOKEN:grant.grant_token},cwd:ROOT,stderr:'pipe'});
  await client.connect(transport);
  const call=(name,args)=>client.callTool({name,arguments:args});
  const created=(await call('genesis_projects',{action:'create',request_key:'new-project',name:'SDK 실제 어댑터'})).structuredContent;assert.equal(created.ok,true);const project=created.data.project_id;
  const imported=(await call('genesis_assets',{action:'import',project_id:project,request_key:'import',kind:'image',root_id:'chosen',relative_path:'pixel.png'})).structuredContent;assert.equal(imported.data.asset_id,'input:0');
  const image=await call('genesis_assets',{action:'get',project_id:project,asset_id:'input:0'});assert(image.content.some(block=>block.type==='image'));assert.equal(image.structuredContent.data.preview_delivered,true);assert(!JSON.stringify(image).includes(grant.grant_token));
  const args={project_id:project,request_key:'real-adapter',kind:'image',request:{prompt:'CPU fixture through real MCP adapter',width:256,height:256}};
  const admitted=(await call('genesis_submit',args)).structuredContent;assert(admitted.data.accepted);
  fs.writeFileSync(path.join(selected.dataRoot,'release-fixture-job'),'release');
  await until(async()=>(await call('genesis_job',{action:'get',project_id:project,kind:'image',job_id:admitted.data.job_id})).structuredContent.data.state==='completed');
  const retried=(await call('genesis_submit',args)).structuredContent;assert.equal(retried.data.job_id,admitted.data.job_id);assert.equal(retried.data.state,'completed');
  const results=(await call('genesis_results',{action:'list',project_id:project})).structuredContent;assert.equal(results.data.total,1);
  const thumb=await call('genesis_results',{action:'thumbnail',project_id:project,result_id:results.data.items[0].result_id});assert(thumb.content.some(block=>block.type==='image'));
  return {official_stdio_production_adapters:true,image_pixels_delivered:true,project_creation_scope_persisted:true,published_cpu_results:1};
 }finally{await client?.close().catch(()=>{});await gui.release().catch(()=>{});fs.writeFileSync(path.join(selected.dataRoot,'release-fixture-job'),'cleanup');await broker.close();}
};
