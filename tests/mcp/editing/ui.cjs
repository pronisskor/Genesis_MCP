const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),http=require('node:http'),assert=require('node:assert/strict'),{createRequire}=require('node:module');
module.exports=async function ui(context,tools,out){
 const {ROOT}=require('../../../scripts/mcp/toolchain.cjs'),dir=path.join(out,'ui');fs.mkdirSync(dir,{recursive:true});
 const backend=cp.spawn(context.python_executable,['-B','-X','utf8',path.join(__dirname,'ui_backend.py'),dir],{windowsHide:true,stdio:['ignore','pipe','pipe'],env:{...process.env,GENESIS_GENERATION_RUNTIME_CONTEXT:JSON.stringify(context),GENESIS_HF_TEST_TOOLS:JSON.stringify(tools),GENESIS_RELEASE_TRACK:'minimax-h3-16gb',TEMP:dir,TMP:dir}});
 const logs=[];backend.stdout.on('data',d=>logs.push(d));backend.stderr.on('data',d=>logs.push(d));
 const until=async read=>{const deadline=Date.now()+30000;while(Date.now()<deadline){try{const result=await read();if(result)return result;}catch{}await new Promise(r=>setTimeout(r,100));}throw Error('Editing UI observation timed out');};
 const server=http.createServer((req,res)=>{const name=new URL(req.url,'http://127.0.0.1').pathname;const file=path.resolve(ROOT,'dist','.'+(name==='/'?'/index.html':name));if(!file.startsWith(path.join(ROOT,'dist')+path.sep)){res.writeHead(403);res.end();return;}fs.readFile(file,(error,data)=>{if(error){res.writeHead(404);res.end();return;}res.setHeader('Content-Type',file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':file.endsWith('.svg')?'image/svg+xml':'text/html');res.end(data);});});
 let browser,page;
 try{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const c=await until(()=>fs.existsSync(path.join(dir,'ui-connection.json'))&&JSON.parse(fs.readFileSync(path.join(dir,'ui-connection.json'))));
  const req=createRequire(fs.realpathSync(path.join(ROOT,'mcp/toolchains/hyperframes/node_modules/hyperframes/package.json'))),puppeteer=req('puppeteer-core');
  browser=await puppeteer.launch({executablePath:tools.browser,headless:true,userDataDir:path.join(dir,'browser'),args:['--disable-gpu']});
  page=await browser.newPage();await page.setViewport({width:1600,height:1000});
  await page.goto(`http://127.0.0.1:${server.address().port}/?backend=${encodeURIComponent(c.baseUrl)}&session=${c.token}`);
  await page.waitForFunction(()=>[...document.querySelectorAll('.sidebar button')].some(b=>b.textContent.includes('편집 화면 시험 A')));
  await page.evaluate(()=>[...document.querySelectorAll('.sidebar button')].find(b=>b.textContent.includes('편집 화면 시험 A')).click());
  await page.waitForSelector('[data-mcp-edit-tab]');await page.click('[data-mcp-edit-tab]');await page.waitForSelector('.mcp-edit-preview strong');
  await page.type('.mcp-edit-properties textarea','첫 장면을 짧게 정리해 주세요.');
  await page.evaluate(()=>[...document.querySelectorAll('.mcp-edit-actions button')].find(b=>b.textContent==='새 버전 저장').click());
  await page.waitForFunction(()=>document.querySelector('.mcp-edit-state strong')?.textContent.includes('v2'));
  const savedResponse=await fetch(`${c.baseUrl}/mcp-editing/${c.a}/edits/${c.edit}`,{headers:{'X-Genesis-Token':c.token}}),saved=await savedResponse.json();assert.equal(saved.plan.intent,'첫 장면을 짧게 정리해 주세요.');
  await page.evaluate(()=>[...document.querySelectorAll('.mcp-edit-actions button')].find(b=>b.textContent==='미리보기').click());
  const frame=await until(()=>page.frames().find(f=>f.url().includes('/preview/')));await frame.waitForSelector('#preview-controls');
  assert.equal(await frame.evaluate(()=>typeof require),'undefined');assert.equal(await frame.evaluate(()=>typeof process),'undefined');
  assert.equal(await frame.evaluate(()=>window.origin),'null');
  assert.equal(await frame.evaluate(async()=>{try{await fetch('https://example.com');return 'allowed'}catch{return 'blocked'}}),'blocked');
  await frame.evaluate(()=>document.querySelector('#preview-controls button').click());
  await until(()=>frame.evaluate(()=>[...document.querySelectorAll('video')].some(v=>v.readyState>=2&&v.currentTime>0)));
  await page.screenshot({path:path.join(out,'editing-ui.png')});
  await page.evaluate(()=>[...document.querySelectorAll('.mcp-edit-actions button')].find(b=>b.textContent==='영상으로 출력').click());
  await until(()=>page.$('.mcp-edit-progress'));
  const before=Date.now();await page.evaluate(()=>[...document.querySelectorAll('.sidebar button')].find(b=>b.textContent.includes('전환 확인 B')).click());
  await page.waitForFunction(()=>document.querySelector('.breadcrumb strong')?.textContent==='전환 확인 B');
  const elapsed=Date.now()-before;assert(elapsed<2000,'Project navigation blocked on editing render');
  await page.screenshot({path:path.join(out,'project-switch-during-editing.png')});
  const request=async(route,body)=>{const r=await fetch(c.baseUrl+route,{method:body?'POST':'GET',headers:{'X-Genesis-Token':c.token,'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});return r.json();};
  const status=await request('/mcp-editing/'+c.a),job=status.jobs.find(j=>!['completed','cancelled','failed'].includes(j.state));if(job)await request(`/mcp-editing/${c.a}/jobs/${job.job_id}/cancel`,{});
  return {real_browser_ui:true,preview_media_played:true,iframe_opaque_origin:true,node_unavailable:true,external_fetch_blocked:true,project_switch_during_render_ms:elapsed};
 }catch(error){if(page){await page.screenshot({path:path.join(out,'ui-failure.png')}).catch(()=>{});fs.writeFileSync(path.join(out,'ui-failure-text.txt'),await page.evaluate(()=>document.body.innerText).catch(()=>''));}throw error;}finally{
  await browser?.close();await new Promise(resolve=>server.close(resolve));
  if(backend.exitCode===null)cp.spawnSync('taskkill.exe',['/PID',String(backend.pid),'/T','/F'],{windowsHide:true,stdio:'ignore'});
  fs.writeFileSync(path.join(out,'ui-backend.log'),Buffer.concat(logs));
 }
};
