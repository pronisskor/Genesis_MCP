const assert = require('node:assert/strict');
const cp = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs');
const {createRequire} = require('node:module');
const http = require('node:http');
const net = require('node:net');
const {once} = require('node:events');
const path = require('node:path');
const {setTimeout:delay} = require('node:timers/promises');
const {ROOT} = require('../../../scripts/mcp/toolchain.cjs');

async function until(check, message, timeout=45000) {
  const end=Date.now()+timeout;
  while(Date.now()<end){const result=await check();if(result)return result;await delay(150);}
  throw Error(message);
}

const hash=filename=>crypto.createHash('sha256').update(fs.readFileSync(filename)).digest('hex');
function seedDownloads(manifest,source,data,skip) {
  if(!source)return;
  const cache=path.join(data,'setup/downloads');
  fs.mkdirSync(cache,{recursive:true});
  for(const row of manifest.components){
    if(row.id===skip)continue;
    const target=path.join(cache,row.sha256+'.download'),original=path.join(source,path.basename(target));
    assert.equal(hash(original),row.sha256);
    fs.copyFileSync(original,target);
    const stat=fs.statSync(target);
    assert.equal(stat.size,row.bytes);
    fs.writeFileSync(target+'.json',JSON.stringify({sha256:row.sha256,bytes:row.bytes,mtime:stat.mtimeMs}));
  }
}

async function setupRequest(page, feature, action) {
  return page.evaluate(async ({feature,action})=>{
    const connection=await window.genesis.connection();
    const response=await fetch(connection.baseUrl+'/_gui/mcp/setup',{
      method:'POST',headers:{'Content-Type':'application/json','X-Genesis-Token':connection.token},
      body:JSON.stringify({feature,action}),signal:AbortSignal.timeout(12000),
    });
    if(!response.ok)throw Error('Feature request returned '+response.status);
    return response.json();
  },{feature,action});
}

async function firstRun({release,out,cache,runtimeOnly=false,cancelOnly=false,runtimeTimeout=360000}) {
  fs.mkdirSync(out);
  const installation=path.join(out,'선택한 설치 폴더');
  fs.mkdirSync(installation);
  const installed=cp.spawnSync(release.setup,['--install-root',installation,'--extract-only','--quiet'],{windowsHide:true,encoding:'utf8',timeout:120000});
  assert.equal(installed.status,0,installed.stderr);
  const data=path.join(installation,'data'),app=path.join(installation,'app');
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(installation,'mcp-installation.json'),'utf8')),{schema_version:1,data_root:'data'});
  assert(!fs.existsSync(data));
  assert(!Object.keys(release.files).some(name=>/(^|\/)(node\.exe|python(?:w)?\.exe|.+\.safetensors|.+\.gguf)$/i.test(name)));
  const req=createRequire(fs.realpathSync(path.join(ROOT,'mcp/toolchains/hyperframes/node_modules/hyperframes/package.json')));
  const env={...process.env,LOCALAPPDATA:path.join(out,'separate-profile')};
  for(const name of ['GENESIS_MCP_DATA_ROOT','GENESIS_DATA_ROOT','GENESIS_MCP_VIDEO_ADDON_ROOT','GENESIS_UPDATES_DISABLED','ELECTRON_RUN_AS_NODE'])delete env[name];
  const exe=path.join(app,'Genesis.exe');
  let port,launched;
  let browser,page,fixture,fixtureRequests=0,slowAsset;
  async function launch(){
    const server=net.createServer();
    server.listen(0,'127.0.0.1');await once(server,'listening');
    port=server.address().port;
    await new Promise(resolve=>server.close(resolve));
    launched=cp.spawn(exe,[`--remote-debugging-port=${port}`,'--disable-gpu','--disable-background-timer-throttling'],{cwd:installation,env,windowsHide:true,stdio:'ignore'});
  }
  async function connectWindow(){
    const endpoint=`http://127.0.0.1:${port}`;
    await until(()=>fetch(endpoint+'/json/version').then(response=>response.ok,()=>false),'Genesis debug port did not become available');
    browser=await req('puppeteer-core').connect({browserURL:endpoint,protocolTimeout:15000});
    const page=await until(async()=>(await browser.pages()).find(value=>value.url().endsWith('/index.html')),'Genesis home never opened');
    await page.waitForSelector('.app-shell');
    return page;
  }
  async function close(page){
    await page.evaluate(()=>{setTimeout(()=>window.close(),0)});
    browser?.disconnect();browser=undefined;
    await until(()=>launched.exitCode!==null,'Genesis did not quit');
  }
  try{
    if(cancelOnly){
      const file=path.join(app,'resources/setup/catalog.json'),catalog=JSON.parse(fs.readFileSync(file,'utf8'));
      slowAsset=catalog.components.find(row=>row.id==='python-3.13.18-cp313-win-amd64');
      const bytes=fs.readFileSync(path.join(cache,slowAsset.sha256+'.download'));
      assert.equal(bytes.length,slowAsset.bytes);
      fixture=http.createServer((request,response)=>{
        fixtureRequests++;
        response.writeHead(200,{'Content-Length':bytes.length});
        let at=0;
        const timer=setInterval(()=>{response.write(bytes.subarray(at,at+=16384));if(at>=bytes.length){clearInterval(timer);response.end();}},100);
        response.on('close',()=>clearInterval(timer));
      });
      fixture.listen(0,'127.0.0.1');await once(fixture,'listening');
      catalog.validation_only=true;slowAsset.url=`http://127.0.0.1:${fixture.address().port}/python.zip`;
      fs.writeFileSync(file,JSON.stringify(catalog));
    }
    await launch();
    page=await connectWindow();
    assert(await page.$('.home-page'));
    assert.equal(await page.$('.feature-preparation'),null);
    assert.equal(await page.$('.app-error, .workflow-error, .request-notice'),null);
    assert(fs.existsSync(path.join(data,'service/connection.json')));
    for(const directory of ['runtime','tools','models','setup/downloads'])assert(!fs.existsSync(path.join(data,directory)),directory);
    const requests=[];
    page.on('request',request=>{
      if(!request.url().endsWith('/_gui/mcp/setup'))return;
      const body=request.postData();
      if(body){const value=JSON.parse(body);requests.push({feature:value.feature,action:value.action});}
    });
    async function choose(selector,label){
      await page.evaluate(({selector,label})=>{
        const button=[...document.querySelectorAll(selector)].find(item=>item.textContent.trim()===label);
        if(!button||button.disabled)throw Error('Unavailable button '+label);
        button.click();
      },{selector,label});
    }
    for(const [label,feature] of [['비디오 생성','video'],['이미지 생성','image'],['음성 생성','voice'],['노래 생성','music']]){
      requests.length=0;
      await choose('.generation-tabs button',label);
      await until(()=>page.$('.feature-preparation button'),'Selected feature button did not appear: '+feature);
      await until(()=>requests.some(row=>row.feature===feature&&row.action==='manifest'),'Selected feature was not shown');
      assert(requests.every(row=>row.feature===feature&&['manifest','status'].includes(row.action)));
    }
    assert(!fs.existsSync(path.join(data,'setup/downloads')));
    assert(!fs.existsSync(path.join(data,'runtime')));
    await page.screenshot({path:path.join(out,'program-first.png')});
    console.log('PROGRAM_ONLY_AND_TAB_SELECTION_VERIFIED');

    if(!runtimeOnly&&!cancelOnly){
    await page.click('.settings-nav');
    await choose('.app-settings-tabs button','MCP 연결');
    await until(()=>page.$('.mcp-setup-panel .feature-preparation button'),'MCP preparation button did not appear');
    assert(!(await page.$eval('.mcp-setup-panel',element=>element.textContent)).includes('Codex 설정에 등록'));
    seedDownloads(await setupRequest(page,'mcp-node','manifest'),cache,data);
    await page.click('.mcp-setup-panel .feature-preparation button');
    await until(()=>page.evaluate(()=>document.querySelector('.mcp-setup-status')?.textContent.includes('MCP 실행 도구 있음')),'MCP tool install did not complete',240000);
    assert(fs.existsSync(path.join(data,'tools/node/node.exe')));
    assert(!fs.existsSync(path.join(data,'runtime')));
    await page.click('button[aria-label="설정 닫기"]');
    }

    await choose('.sidebar button','새 프로젝트');
    await until(()=>page.$('.feature-preparation button'),'Python preparation button did not appear');
    const base=await setupRequest(page,'common-runtime','manifest');
    assert.equal(base.download_bytes,68876426);
    assert(!base.components.some(row=>row.id==='common-code-cp313'));
    assert((await setupRequest(page,'video','manifest')).components.some(row=>row.id==='common-code-cp313'));
    seedDownloads(base,cache,data,slowAsset?.id);
    const clicked=Date.now();
    await page.click('.feature-preparation button');
    if(cancelOnly){
      await until(()=>page.$('.feature-transfer'),'Download details did not appear');
      const partial=path.join(data,'setup/downloads',slowAsset.sha256+'.download.partial');
      await until(()=>fs.existsSync(partial)&&fs.statSync(partial).size>0,'Transfer did not start');
      await choose('.feature-preparation button','설치 취소');
      await until(async()=>(await setupRequest(page,'common-runtime','status')).state==='cancelled','Clicked download was not cancelled',12000);
      assert(fs.statSync(partial).size>0);
      assert.equal(fixtureRequests,1);
      assert(!fs.existsSync(path.join(data,'runtime')));
      await close(page);
      const result={download_cancelled_via_button:true,partial_kept:true,request_count:fixtureRequests,base_download_bytes:base.download_bytes};
      fs.writeFileSync(path.join(out,'VERIFIED.json'),JSON.stringify(result,null,2));
      return result;
    }
    await until(async()=>{
      const status=await setupRequest(page,'common-runtime','status');
      if(status.state==='failed')throw Error('Python install failed: '+status.error);
      return status.ready;
    },'Python install did not complete',runtimeTimeout);
    const runtimeSeconds=Math.round((Date.now()-clicked)/1000);
    const python=path.join(data,'runtime/python.exe');
    assert.equal(cp.spawnSync(python,['-I','-B','-V'],{encoding:'utf8',windowsHide:true}).stdout.trim(),'Python 3.13.18');
    assert(!fs.existsSync(path.join(data,'runtime/Lib/site-packages/torch')));
    assert(!fs.existsSync(path.join(data,'models'))||fs.readdirSync(path.join(data,'models')).length===0);
    await page.screenshot({path:path.join(out,'selected-runtime-ready.png')});
    console.log('OPT_IN_PYTHON_VERIFIED',runtimeSeconds+'s');
    await until(async()=>{
      if(await page.$('#project-name'))return true;
      await choose('.sidebar button','새 프로젝트');
      return false;
    },'Project creation never became available');
    await page.type('#project-name','H3 선택 설치 확인');
    await page.click('.small-modal button[type="submit"]');
    await until(()=>page.$('#video-prompt'),'Video project editor did not open');
    await choose('.app-header .generation-tabs button','비디오 생성');
    await until(()=>page.evaluate(()=>document.querySelector('.feature-preparation strong')?.textContent==='MiniMax H3 영상 준비'&&
      [...document.querySelectorAll('.feature-preparation button')].some(button=>button.textContent.trim()==='다운로드 및 설치'&&!button.disabled)),
      'The project video tab did not offer MiniMax H3 installation');
    assert.equal(await page.$('#video-negative, #video-model'),null);
    assert.equal(await page.$eval('.video-model-selector strong',node=>node.textContent),'MiniMax H3');
    const modelCheck=await page.evaluate(async ()=>{
      const connection=await window.genesis.connection();
      async function request(path,method='GET',body){
        const response=await fetch(connection.baseUrl+path,{method,headers:{'Content-Type':'application/json','X-Genesis-Token':connection.token},
          body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(10000)});
        return {status:response.status,body:await response.json()};
      }
      const {body:health}=await request('/health');
      const {body:projects}=await request('/projects');
      const id=projects.find(project=>project.name==='H3 선택 설치 확인').id;
      const legacy={project_id:id,model_id:'ltx-2.3',prompt:'Retired video provider'};
      const blocked=await request('/jobs/video','POST',legacy);
      const queued=await request('/projects/'+id+'/queue/items','POST',{kind:'video',request:legacy});
      return {ready:health.video_ready,models:health.video_models.map(model=>({id:model.id,ready:model.ready})),blocked,queued};
    });
    assert.equal(modelCheck.ready,false);
    assert.deepEqual(modelCheck.models,[{id:'minimax-h3',ready:false}]);
    for(const response of [modelCheck.blocked,modelCheck.queued]){
      assert.equal(response.status,422);
      assert.match(response.body.detail,/Genesis MCP 영상 생성은 MiniMax H3/);
    }
    assert.equal(await page.$('.app-error, .workflow-error, .request-notice'),null);
    assert(!fs.existsSync(path.join(data,'models'))||fs.readdirSync(path.join(data,'models')).length===0);
    await page.screenshot({path:path.join(out,'h3-preparation-in-project.png')});
    console.log('H3_ONLY_PROJECT_TAB_AND_API_VERIFIED');
    await close(page);

    await launch();
    page=await connectWindow();
    console.log('PROGRAM_REOPENED');
    assert.equal(await page.$('.feature-preparation'),null);
    const saved=await setupRequest(page,'common-runtime','status');
    assert.equal(saved.ready,true);
    await close(page);
    const result={native_installer:true,chosen_install_folder:true,home_opened_without_runtime:true,tab_selection_never_installs:true,
      node_installed_only_on_click:!runtimeOnly,python_installed_only_on_click:'3.13.18',runtimeSeconds,base_download_bytes:base.download_bytes,model_downloads:0,readiness_preserved_after_restart:true,
      verified_download_cache_used:!!cache,h3_preparation_in_project:true,legacy_ltx_job_rejected:true,application_released:false};
    fs.writeFileSync(path.join(out,'VERIFIED.json'),JSON.stringify(result,null,2));
    return result;
  }finally{
    if(browser&&launched?.exitCode===null){
      await page?.evaluate(async()=>{
        const connection=await window.genesis.connection();
        await fetch(connection.baseUrl+'/_gui/mcp/setup',{method:'POST',headers:{'Content-Type':'application/json','X-Genesis-Token':connection.token},body:JSON.stringify({feature:'common-runtime',action:'cancel',request_key:'test-cleanup'}),signal:AbortSignal.timeout(3000)});
      }).catch(()=>{});
    }
    browser?.disconnect();if(launched?.exitCode===null)launched.kill();
    if(fixture){fixture.closeAllConnections();await new Promise(resolve=>fixture.close(resolve));}
  }
}

module.exports=firstRun;
if(require.main===module){
  const release=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
  firstRun({release,out:path.resolve(process.argv[3]),cache:process.argv[4]}).then(result=>console.log(JSON.stringify(result))).catch(error=>{console.error(error);process.exitCode=1;});
}
