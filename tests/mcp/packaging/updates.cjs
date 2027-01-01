const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),http=require('node:http'),assert=require('node:assert/strict'),{createRequire}=require('node:module'),{pathToFileURL}=require('node:url');
const delay=ms=>new Promise(r=>setTimeout(r,ms));async function until(read,ms=120000){const end=Date.now()+ms;let last;while(Date.now()<end){try{const v=await read();if(v)return v}catch(e){if(e.message.startsWith('UPDATE_FAILED:'))throw e;last=e}await delay(150)}throw Error('Update fixture timed out: '+(last?.message||''))}
module.exports=async function({ROOT,out,release,candidateRelease,publicChannel=false,fixtureInstalledVersion,appWorkingDirectory=false,expectCleanup=!publicChannel}){
 let candidate,descriptor;const hits=[];const server=http.createServer((req,res)=>{hits.push(req.url);if(req.url==='/feed'){res.setHeader('Content-Type','application/json');res.end(JSON.stringify(descriptor));return;}if(req.url==='/program.zip'&&candidate){res.setHeader('Content-Length',fs.statSync(candidate.zip).size);fs.createReadStream(candidate.zip).pipe(res);return;}res.writeHead(404);res.end()});await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const feed='http://127.0.0.1:'+server.address().port+'/feed';
 const fixture=path.join(out,'자동 업데이트 설치'),result=cp.spawnSync(release.setup,['--install-root',fixture,'--extract-only','--quiet'],{windowsHide:true,timeout:120000});assert.equal(result.status,0);
 const target=path.join(fixture,'app'),data=path.join(out,'업데이트 자료'),identity=path.join(target,'resources/update-release.json'),oldIdentity=JSON.parse(fs.readFileSync(identity));fs.mkdirSync(data,{recursive:true});
 const installedVersion=fixtureInstalledVersion||oldIdentity.version;
 if(!publicChannel)fs.writeFileSync(identity,JSON.stringify({...oldIdentity,version:installedVersion,validation_only:true,validation_feed:feed}));
 const support=path.join(target,'resources/backend/genesis/runtime/resources/minigene-h3-support.zip');
 const supportSource=path.join(ROOT,'build/mcp-components/minigene-h3-support.zip');
 fs.copyFileSync(supportSource,support);
 const voice=path.join(target,'resources/voxcpm2-runtime.json'),voiceRoot=path.join(data,'tts');
 fs.writeFileSync(voice,JSON.stringify({root:voiceRoot}));
 const legacyBackup=path.join(fixture,'.gm-old-00000001'),legacyStage=path.join(fixture,'.gm-update-00000001');
 const linkedBackup=path.join(fixture,'.gm-old-00000002'),linkedStage=path.join(fixture,'.gm-update-00000002');
 const interruptedStage=path.join(fixture,'.gm-update-00000003','app');
 const engine=path.join(fixture,'h3-workflow-engine','retained-fixture');
 if(expectCleanup){
  const manifest={schema_version:1,product:'com.genesis.mcp',repository:'pronisskor/Genesis_MCP',version:installedVersion};
  for(const [backup,stage] of [[legacyBackup,legacyStage],[linkedBackup,linkedStage]]){
   fs.mkdirSync(path.join(backup,'resources'),{recursive:true});
   fs.writeFileSync(path.join(backup,'resources/update-release.json'),JSON.stringify({...oldIdentity,version:'0.0.0'}));
   fs.mkdirSync(stage);fs.writeFileSync(path.join(stage,'PROGRAM.json'),JSON.stringify(manifest));
  }
  fs.symlinkSync(data,path.join(linkedBackup,'data-link'),'junction');
  fs.mkdirSync(interruptedStage,{recursive:true});
  fs.writeFileSync(path.join(path.dirname(interruptedStage),'PROGRAM.json'),JSON.stringify(manifest));
  fs.mkdirSync(path.dirname(engine));fs.writeFileSync(engine,'preserved');
 }
 const nextVersion=candidateRelease?.version||installedVersion.replace(/\d+$/,patch=>String(Number(patch)+1));
 const{pack,sha}=require('../../../scripts/mcp/distribution/package.cjs');candidate=candidateRelease||await pack({version:nextVersion,directory:path.join(out,'candidate'),compile:false,validationFeed:feed});descriptor={schema_version:1,product:'com.genesis.mcp',repository:'pronisskor/Genesis_MCP',track:'mcp',version:nextVersion,payload:{url:'http://127.0.0.1:'+server.address().port+'/program.zip',bytes:fs.statSync(candidate.zip).size,sha256:candidate.program_sha256}};
 const cache=path.join(data,'updates'),request=createRequire(fs.realpathSync(path.join(ROOT,'mcp/toolchains/hyperframes/node_modules/hyperframes/package.json'))),puppeteer=request('puppeteer-core'),exe=path.join(target,'Genesis.exe');let child,browser,mcp,restarted;
 const env={...process.env,GENESIS_MCP_DATA_ROOT:data,LOCALAPPDATA:path.join(out,'update-profile'),PATH:process.env.SystemRoot+'\\System32;'+process.env.SystemRoot};delete env.ELECTRON_RUN_AS_NODE;delete env.GENESIS_UPDATES_DISABLED;
 const options={windowsHide:true,stdio:'ignore',env,...(appWorkingDirectory?{cwd:target}:{})};
 async function open(){const net=require('node:net').createServer();await new Promise(r=>net.listen(0,'127.0.0.1',r));const port=net.address().port;await new Promise(r=>net.close(r));child=cp.spawn(exe,['--remote-debugging-port='+port,'--disable-gpu'],options);await until(async()=>{const r=await fetch('http://127.0.0.1:'+port+'/json/version');return r.ok});browser=await puppeteer.connect({browserURL:'http://127.0.0.1:'+port});const page=await until(async()=>{const pages=await browser.pages();return pages.find(p=>p.url().endsWith('/setup.html')||p.url().endsWith('/index.html'))});await page.waitForFunction(()=>!!document.querySelector('.app-shell')||document.body.innerText.includes('필요한 기능만'));return page}
 async function close(){if(browser){const pages=await browser.pages();await pages[0].evaluate(()=>window.close()).catch(()=>{});browser.disconnect();browser=null;}await until(()=>child.exitCode!==null,20000);}
 try{
  await open();
  const pending=await until(()=>{
   const status=path.join(cache,'status.json'),file=path.join(cache,'pending.json');
   if(fs.existsSync(file))return JSON.parse(fs.readFileSync(file,'utf8'));
   if(fs.existsSync(status)){const row=JSON.parse(fs.readFileSync(status,'utf8'));if(['failed','not_published'].includes(row.state))throw Error('UPDATE_FAILED: '+row.detail);}
   return false;
  },240000);
  assert.equal(pending.archive_sha256,candidate.program_sha256);
  if(publicChannel){assert.equal(pending.validation_only,false);assert.match(pending.payload.url,/^https:\/\/github\.com\/pronisskor\/Genesis_MCP\/releases\/download\//);assert.equal(hits.length,0);}
  else assert(hits.includes('/feed')&&hits.includes('/program.zip'),'Startup did not fetch real update fixture');
  const config=JSON.parse(fs.readFileSync(path.join(data,'service/configuration.json'))),client=await import(pathToFileURL(path.join(target,'resources/mcp/service/client.mjs')).href);
  fs.writeFileSync(path.join(data,'retained-project-fixture.json'),JSON.stringify({project:'must survive program update'}));const before=require('../../../scripts/mcp/distribution/package.cjs').sha(exe);await close();
  const owner=await client.acquireService(config);
  try{
   const post=async(route,input)=>{const r=await fetch(owner.baseUrl+'/_gui/mcp/'+route,{method:'POST',headers:{'Content-Type':'application/json','X-Genesis-Token':owner.token},body:JSON.stringify(input)});return r.json()};
   await post('access',{enabled:true});
   const grant=await post('grants',{name:'Update test',rights:['read'],projects:[],features:[]});
   mcp=await client.acquireService(config,{role:'mcp',grantId:grant.id,grantToken:grant.grant_token});
  }finally{await owner.release()}
  await open();assert.equal(JSON.parse(fs.readFileSync(identity)).version,installedVersion);assert.equal(sha(exe),before,'Update replaced program while MCP lease alive');await mcp.release();mcp=null;await close();
  // Fresh GUI performs pending handoff; no process is forcibly terminated.
  child=cp.spawn(exe,['--disable-gpu'],options);await until(()=>child.exitCode!==null,30000);assert.equal(child.exitCode,0);
  const journal=path.join(cache,'transaction.json');const applied=await until(()=>{if(!fs.existsSync(journal))return false;const row=JSON.parse(fs.readFileSync(journal,'utf8').replace(/^\uFEFF/,''));if(['failed','aborted_busy','rolled_back'].includes(row.state))throw Error('UPDATE_FAILED: '+row.state+' '+(row.error||''));return row.state==='applied'&&row.restarted_pid?row:false},180000);restarted=applied.restarted_pid;
  assert.equal(JSON.parse(fs.readFileSync(identity)).version,nextVersion);assert.equal(sha(exe),candidate.files['app/Genesis.exe']);assert.equal(fs.readFileSync(path.join(data,'retained-project-fixture.json'),'utf8'),JSON.stringify({project:'must survive program update'}));assert(!fs.existsSync(path.join(data,'service/maintenance.json')));assert(!fs.existsSync(path.join(cache,'pending.json')));
  assert.doesNotThrow(()=>process.kill(restarted,0));await until(()=>fs.existsSync(path.join(data,'service/connection.json')),30000);
  await until(()=>fs.existsSync(support)&&fs.existsSync(voice),30000);
  assert.equal(sha(support),sha(supportSource));assert.equal(JSON.parse(fs.readFileSync(voice)).root,voiceRoot);
  if(expectCleanup){
   const currentFolders=['.gm-old-','.gm-update-'].map(prefix=>path.join(fixture,prefix+applied.id.slice(0,8)));
   await until(()=>[...currentFolders,legacyStage,legacyBackup].every(folder=>!fs.existsSync(folder)),30000);
   assert(fs.existsSync(linkedStage));assert(fs.lstatSync(path.join(linkedBackup,'data-link')).isSymbolicLink());
   assert(fs.existsSync(interruptedStage));assert.equal(fs.readFileSync(engine,'utf8'),'preserved');
   assert.equal(sha(support),sha(supportSource));assert.equal(JSON.parse(fs.readFileSync(voice)).root,voiceRoot);
   assert(fs.existsSync(path.join(data,'retained-project-fixture.json')));
  }
  return{actual_startup_download:true,actual_apply_and_restart:true,from:installedVersion,to:nextVersion,app_working_directory:appWorkingDirectory,mcp_lease_deferred_file_replacement:true,gui_released_before_apply:true,program_only_update:true,project_data_preserved:true,optional_components_preserved:true,maintenance_reconciled:true,completed_update_cleanup_verified:expectCleanup,restarted_pid:restarted,public_channel_verified:publicChannel,fixture_root:fixture,requests:hits.filter((v,i,a)=>a.indexOf(v)===i)};
 }finally{await mcp?.release().catch(()=>{});await browser?.disconnect();if(child&&child.exitCode===null)child.kill();if(restarted){try{process.kill(restarted)}catch{}}await new Promise(r=>server.close(r));}
};
