// Actual previous binary -> candidate/public update, including existing MCP keys.
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),http=require('node:http'),assert=require('node:assert/strict'),crypto=require('node:crypto'),{pathToFileURL}=require('node:url');
const ROOT=path.resolve(__dirname,'../../..'),output=path.resolve(process.argv[2]),previousOutput=path.resolve(process.argv[3]),localFeed=process.argv.includes('--local-feed');
for(const folder of [output,previousOutput])assert(folder.startsWith(path.join(ROOT,'build')+path.sep));
const read=file=>fs.existsSync(file)&&JSON.parse(fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'')),sha=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const current=read(path.join(output,'BUILD.json')),previous=read(path.join(previousOutput,'BUILD.json')),selection=read(path.join(ROOT,'build/mcp-capability-audit/paths.json'));
const folder=fs.mkdtempSync(path.join(ROOT,'build/public-update-')),product=path.join(folder,'program'),data=path.join(folder,'data'),exe=path.join(product,'app/Genesis.exe'),identity=path.join(product,'app/resources/update-release.json');
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));let child,restarted,client,feed;
async function until(label,fn,timeout=120000){const end=Date.now()+timeout;for(;;){const value=await fn();if(value)return value;assert(Date.now()<end,label);await delay(150)}}
async function evaluate(page,expression){const ws=new WebSocket(page.webSocketDebuggerUrl);try{return await new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error('Renderer request timeout')),15000);ws.addEventListener('open',()=>ws.send(JSON.stringify({id:1,method:'Runtime.evaluate',params:{expression,returnByValue:true,awaitPromise:true}})),{once:true});ws.addEventListener('message',event=>{const value=JSON.parse(event.data);if(value.id!==1)return;clearTimeout(timer);if(value.error||value.result.exceptionDetails)reject(Error('Renderer request failed: '+(value.error?.message||value.result.exceptionDetails?.exception?.description?.split('\n')[0]||'unknown')));else resolve(value.result.result.value)});ws.addEventListener('error',()=>{clearTimeout(timer);reject(Error('Renderer disconnected'))},{once:true})})}finally{ws.close()}}
async function main(){try{
 const extracted=cp.spawnSync(previous.setup,['--install-root',product,'--extract-only','--quiet'],{encoding:'utf8',windowsHide:true,timeout:120000});assert.equal(extracted.status,0);assert.equal(read(identity).version,previous.version);assert.equal(read(identity).update_policy,'manual');
 fs.mkdirSync(path.join(data,'setup'),{recursive:true});fs.mkdirSync(path.join(data,'tools/node'),{recursive:true});fs.mkdirSync(path.join(data,'materials'));fs.writeFileSync(path.join(data,'materials/reference.png'),Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=','base64'));
 fs.writeFileSync(path.join(data,'retained.txt'),'Public update data retained');
 fs.writeFileSync(path.join(data,'setup/runtime.json'),JSON.stringify({schema_version:1,generation_runtime_root:selection.runtime,generation_runtime_sha256:sha(path.join(selection.runtime,'generation-runtime.json'))}));
 const node={...selection.node,executable:path.join(data,'tools/node/node.exe')};fs.copyFileSync(selection.node.executable,node.executable);assert.equal(sha(node.executable),node.sha256);fs.writeFileSync(path.join(data,'setup/node.json'),JSON.stringify(node));
 if(localFeed){
  feed=http.createServer((req,res)=>{if(req.url==='/feed'){res.end(JSON.stringify({schema_version:1,product:'com.genesis.mcp',repository:'pronisskor/Genesis_MCP',track:'mcp',version:current.version,payload:{url:'http://127.0.0.1:'+feed.address().port+'/program.zip',bytes:current.program_bytes,sha256:current.program_sha256}}));return}if(req.url==='/program.zip'){res.setHeader('Content-Length',current.program_bytes);fs.createReadStream(current.zip).pipe(res);return}res.writeHead(404).end()});
  await new Promise(resolve=>feed.listen(0,'127.0.0.1',resolve));fs.writeFileSync(identity,JSON.stringify({...read(identity),validation_only:true,validation_feed:'http://127.0.0.1:'+feed.address().port+'/feed'}));
 }
 const socket=http.createServer();await new Promise(resolve=>socket.listen(0,'127.0.0.1',resolve));const port=socket.address().port;await new Promise(resolve=>socket.close(resolve));
 const env={...process.env,GENESIS_MCP_DATA_ROOT:data,LOCALAPPDATA:path.join(folder,'profile')};delete env.ELECTRON_RUN_AS_NODE;delete env.GENESIS_UPDATES_DISABLED;
 child=cp.spawn(exe,['--remote-debugging-port='+port,'--disable-gpu'],{cwd:folder,env,windowsHide:true,stdio:'ignore'});
 const page=await until('actual previous app',async()=>{let rows;try{rows=await(await fetch('http://127.0.0.1:'+port+'/json/list')).json()}catch{return false}const page=rows.find(row=>row.type==='page'&&row.url.endsWith('/index.html'));return page&&await evaluate(page,'!!document.querySelector(".app-shell")')&&page});
 const {findService}=await import(pathToFileURL(path.join(ROOT,'mcp/service/client.mjs')).href);
 await until('previous app service',async()=>{const file=read(path.join(data,'service/configuration.json'));return file&&(await findService(file))?.status.backend_ready});
 assert(!read(path.join(data,'updates/pending.json')));assert(!read(path.join(data,'updates/available.json')));
 const projectId=await evaluate(page,`(async()=>{const c=await window.genesis.connection();const r=await fetch(c.baseUrl+'/projects',{method:'POST',headers:{'X-Genesis-Token':c.token,'Content-Type':'application/json'},body:JSON.stringify({name:'Public update retained project'})});if(!r.ok)throw Error('Create failed HTTP '+r.status);return(await r.json()).id})()`);
 const grantId=await evaluate(page,`(async()=>{const c=await window.genesis.connection();const r=await fetch(c.baseUrl+'/_gui/mcp/grants',{method:'POST',headers:{'X-Genesis-Token':c.token,'Content-Type':'application/json'},body:JSON.stringify({name:'Existing MCP connection',projects:[],project_scope:'all',allow_create:false,rights:['read','write'],features:['video'],import_roots:[{id:'materials',path:${JSON.stringify(path.join(data,'materials'))}}]})});if(!r.ok)throw Error('Grant failed HTTP '+r.status);const row=await r.json();await window.genesis.mcpSetup({action:'store',id:row.id,token:row.grant_token});return row.id})()`);
 const projectFile=path.join(data,'projects',projectId,'project.json'),grantFile=path.join(data,'service/grants.json'),connectionFile=path.join(data,'service/connections',grantId+'.json'),before={project:sha(projectFile),grants:sha(grantFile),connection:sha(connectionFile)};
 await evaluate(page,'document.querySelector(".settings-nav").click();true');await until('settings',()=>evaluate(page,'!!document.querySelector(".app-settings-tabs")'));
 await evaluate(page,'Array.from(document.querySelectorAll(".app-settings-tabs button")).find(b=>b.textContent.includes("앱 정보")).click();true');await until('Check enabled',()=>evaluate(page,'!!document.querySelector("#app-check-updates")&&!document.querySelector("#app-check-updates").disabled'));
 await evaluate(page,'document.querySelector("#app-check-updates").click();true');await until('available update',()=>evaluate(page,`document.querySelector('#app-update-status')?.textContent.includes(${JSON.stringify(current.version)})&&!document.querySelector('#app-apply-update')?.disabled`));
 assert(!read(path.join(data,'updates/pending.json')));assert.equal(read(path.join(data,'updates/available.json')).version,current.version);
 await evaluate(page,'document.querySelector("#app-apply-update").click();true');
 const applied=await until('apply and restart',()=>{const row=read(path.join(data,'updates/transaction.json'));assert(!['failed','rolled_back','aborted_busy'].includes(row?.state),'Update transaction failed');return row?.state==='applied'&&row.restarted_pid&&row},240000);restarted=applied.restarted_pid;
 assert.equal(read(identity).version,current.version);assert.equal(read(identity).update_policy,'manual');assert(!read(identity).validation_only);assert.equal(fs.readFileSync(path.join(data,'retained.txt'),'utf8'),'Public update data retained');
 assert.deepEqual({project:sha(projectFile),grants:sha(grantFile),connection:sha(connectionFile)},before);
 await until('updated app service',async()=>{const file=read(path.join(data,'service/configuration.json'));return file&&(await findService(file))?.status.backend_ready});
 const {acquireService}=await import(pathToFileURL(path.join(ROOT,'mcp/service/client.mjs')).href);
 const gui=await acquireService(read(path.join(data,'service/configuration.json')));
 try{
  const endpoint=gui.baseUrl+'/_gui/mcp/access',headers={'X-Genesis-Token':gui.token,'Content-Type':'application/json'};
  assert.equal((await(await fetch(endpoint,{headers})).json()).enabled,false);
  assert.equal((await(await fetch(endpoint,{method:'POST',headers,body:JSON.stringify({enabled:true})})).json()).enabled,true);
 }finally{await gui.release()}
 const load=file=>import(pathToFileURL(path.join(ROOT,file)).href),{Client}=await load('node_modules/@modelcontextprotocol/client/dist/index.mjs'),{StdioClientTransport}=await load('node_modules/@modelcontextprotocol/client/dist/stdio.mjs');
 client=new Client({name:'public-update-existing-connection',version:'1'},{logger:{debug(){},warn(){}}});await client.connect(new StdioClientTransport({command:node.executable,args:[path.join(product,'app/resources/mcp/registration/launch.mjs'),'--connection',connectionFile],cwd:folder,stderr:'pipe'}));
 const call=async(name,args)=>{const row=(await client.callTool({name,arguments:args})).structuredContent;assert(row.ok,JSON.stringify({tool:name,error:row.error}));return row.data};
 assert.equal((await client.listTools()).tools.length,11);assert.equal(client.getServerVersion().version,current.version);const status=await call('genesis_status',{});assert.equal(status.version,current.version);assert.equal(status.permissions.asset_roots[0].root_id,'materials');
 assert((await call('genesis_projects',{action:'list'})).items.some(row=>row.project_id===projectId));
 const imported=await call('genesis_assets',{action:'import',project_id:projectId,request_key:'after-update-import',kind:'image',root_id:status.permissions.asset_roots[0].root_id,relative_path:'reference.png',h3_reference_tag:'BG'});assert.equal(imported.name,'BG_reference.png');
 const proof={passed:true,actual_previous_installer:previous.version,actual_previous_code:true,public_feed:!localFeed,public_payload:!localFeed,manual_check_and_update_buttons:true,metadata_only_until_update_click:true,updated_to:current.version,applied_and_restarted:true,actual_project_preserved:true,grant_file_unchanged:true,connection_key_file_unchanged:true,upgrade_default_off:true,existing_registration_reconnected:true,tools:11,folder_permission_preserved:true,tagged_import_after_update:true,models_loaded:false};fs.writeFileSync(path.join(output,localFeed?'MCP_UPDATE_LOCAL_VERIFIED.json':'PUBLIC_UPDATE_VERIFIED.json'),JSON.stringify(proof,null,2));console.log(JSON.stringify(proof));
 }finally{
  await client?.close().catch(()=>{});
  try{const configuration=read(path.join(data,'service/configuration.json'));if(configuration){const service=await import(pathToFileURL(path.join(ROOT,'mcp/service/client.mjs')).href);if(await service.findService(configuration)){const lease=await service.acquireService(configuration,{role:'gui'});await lease.shutdown()}}}catch{}
  if(child?.exitCode===null)child.kill();if(restarted)try{process.kill(restarted)}catch{}if(feed)await new Promise(resolve=>feed.close(resolve));await delay(1000);
  assert.equal(path.dirname(folder),path.resolve(ROOT,'build'));assert.match(path.basename(folder),/^public-update-[A-Za-z0-9]+$/);try{fs.rmSync(folder,{recursive:true,force:true,maxRetries:10,retryDelay:300})}catch{console.log('CLEANUP_PENDING',folder)}
 }
}
main().catch(error=>{console.error(error.stack);process.exitCode=1});
