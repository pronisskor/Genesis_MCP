const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),http=require('node:http'),{createRequire}=require('node:module'),{pathToFileURL}=require('node:url');
const ROOT=path.resolve(__dirname,'../../..'),selection=JSON.parse(fs.readFileSync(path.join(ROOT,'build/mcp-capability-audit/paths.json'),'utf8'));
async function main(){
 const out=fs.mkdtempSync(path.join(ROOT,'build/mcp-capability-audit/material-ui-')),folder=path.join(out,'page');fs.mkdirSync(folder);
 const choices=['폴더 A','폴더 B','폴더 C','폴더 D'].map(name=>{const file=path.join(out,name);fs.mkdirSync(file);return file});
 const load=file=>import(pathToFileURL(path.join(ROOT,file)).href),{ServiceBroker}=await load('mcp/service/broker.mjs'),{acquireService}=await load('mcp/service/client.mjs');
 const configuration={installationRoot:ROOT,dataRoot:path.join(out,'data'),code:path.join(ROOT,'backend'),serviceNode:selection.node},broker=new ServiceBroker(configuration,{idleMilliseconds:60000});await broker.start();const gui=await acquireService(configuration,{role:'gui'});
 const tools=require('../../../scripts/mcp/toolchain.cjs').toolchain(),source=`import React from 'react';import{createRoot}from'react-dom/client';import{connect}from ${JSON.stringify(path.join(ROOT,'frontend/lib/client.ts'))};import{McpSetupPanel}from ${JSON.stringify(path.join(ROOT,'frontend/components/McpSetupPanel.tsx'))};await connect();createRoot(document.getElementById('root')).render(<McpSetupPanel/>);`;
 await tools.require('esbuild').build({stdin:{contents:source,loader:'tsx',resolveDir:ROOT},outfile:path.join(folder,'panel.js'),bundle:true,format:'esm',jsx:'automatic',alias:{react:path.join(tools.root,'node_modules/react'),'react-dom':path.join(tools.root,'node_modules/react-dom')},logLevel:'silent'});
 const html='<!doctype html><html data-theme="dark"><head><meta charset="utf-8"><link rel="stylesheet" href="/panel.css"><style>body{padding:16px;background:#1c202d;color:#dbe1f1;font:14px Segoe UI}button,input,select{font:inherit}*{box-sizing:border-box}</style></head><body><div id="root"></div><script type="module" src="/panel.js"></script></body></html>';
 const server=http.createServer((req,res)=>{const name=new URL(req.url,'http://127.0.0.1').pathname;if(name==='/'){res.setHeader('Content-Type','text/html');res.end(html);return}if(!['/panel.js','/panel.css'].includes(name)){res.writeHead(404).end();return}res.setHeader('Content-Type',name.endsWith('.css')?'text/css':'text/javascript');res.end(fs.readFileSync(path.join(folder,name.slice(1))))});
 let browser;
 try{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const at=createRequire(fs.realpathSync(path.join(path.dirname(selection.hyperframes.cli),'../package.json'))),puppeteer=at('puppeteer-core');
  browser=await puppeteer.launch({executablePath:selection.hyperframes.browser,headless:true,userDataDir:path.join(folder,'profile'),args:['--disable-gpu']});const page=await browser.newPage();await page.setViewport({width:760,height:1000});
  const description={server_id:'genesis_fixture',command:'D:\\Apps\\Genesis\\data\\tools\\node\\node.exe',args:['D:\\Apps\\Genesis\\app\\resources\\mcp\\registration\\launch.mjs','--connection','D:\\Apps\\Genesis\\data\\service\\connections\\fixture.json'],toml:'[mcp_servers.genesis_fixture]\ncommand = "fixture"\n'};
  description.json=JSON.stringify({command:description.command,args:description.args},null,2);
  await page.evaluateOnNewDocument(({connection,choices,description})=>{window.__folders=[...choices];window.genesis={connection:async()=>connection,mcpSetup:async request=>request.action==='status'?{node_ready:true,registration_available:true}:request.action==='describe'?description:{stored:true,node_ready:true},chooseMaterialFolder:async()=>window.__folders.shift(),copyPrompt:async text=>{window.__copiedText=text}};},{connection:{baseUrl:gui.baseUrl,token:gui.token},choices,description});
  await page.goto('http://127.0.0.1:'+server.address().port);await page.waitForSelector('.mcp-root-choices button');await page.select('select','codex');
  assert(await page.$eval('input[name="mcp-project-scope"]',node=>node.checked),'All projects must remain the default');
  const choose=()=>page.click('.mcp-root-choices>button');
  await choose();await page.waitForFunction(()=>document.querySelectorAll('.mcp-root-choices>span').length===1);
  await choose();await page.waitForFunction(()=>document.querySelectorAll('.mcp-root-choices>span').length===2);
  await page.click('.mcp-root-choices>span button');await page.waitForFunction(()=>document.querySelectorAll('.mcp-root-choices>span').length===1);
  await choose();await page.waitForFunction(()=>document.querySelectorAll('.mcp-root-choices>span').length===2);
  await page.click('fieldset>.primary');await page.waitForFunction(()=>document.querySelector('.mcp-grant-list article')||document.querySelector('[role="alert"]'));
  assert.equal(broker.grants.list().filter(row=>!row.revoked).length,1,'Removing one selected folder then selecting another must not create duplicate root IDs');
  const grant=broker.grants.list().find(row=>!row.revoked);assert.equal(grant.import_roots.length,2);assert.equal(new Set(grant.import_roots.map(row=>row.id)).size,2);
  await page.evaluate(()=>Array.from(document.querySelectorAll('.mcp-grant-list article button')).find(button=>button.textContent==='자료 폴더 추가').click());
  await page.waitForFunction(()=>document.querySelector('.mcp-setup-notice')?.textContent.includes('자료 폴더를 허용'));
  const row=broker.grants.get(grant.id);assert.equal(row.import_roots.length,3);assert.equal(broker.grants.list().filter(value=>!value.revoked).length,1,'Adding a folder must reuse the existing connection');
  assert.equal(row.project_scope,'all');assert.deepEqual(row.rights,['read']);assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
  for(const client of ['codex','claude','antigravity','generic']){
   await page.select('select',client);await page.waitForFunction(expected=>document.querySelector('select')?.value===expected&&Array.from(document.querySelectorAll('.mcp-grant-list article button')).some(button=>button.textContent==='연결값 복사'&&!button.disabled),{},client);
   await page.evaluate(()=>{window.__copiedText=null;Array.from(document.querySelectorAll('.mcp-grant-list article button')).find(button=>button.textContent==='연결값 복사').click()});
   try{await page.waitForFunction(()=>typeof window.__copiedText==='string'||!!document.querySelector('[role="alert"]'));}catch(error){fs.writeFileSync(path.join(out,'copy-failure.json'),JSON.stringify({client,...await page.evaluate(()=>({selected:document.querySelector('select')?.value,buttons:Array.from(document.querySelectorAll('.mcp-grant-list article button')).map(button=>({text:button.textContent,disabled:button.disabled})),alert:document.querySelector('[role="alert"]')?.textContent}))},null,2));throw error}
   const copied=await page.evaluate(()=>window.__copiedText);assert.equal(typeof copied,'string');
   if(client==='codex')assert(copied.includes('[mcp_servers.genesis_fixture]'));
   else{const value=JSON.parse(client==='generic'?copied:copied.split('\n\n')[1]),settings=client==='generic'?value:value.mcpServers.genesis_fixture;assert.equal(settings.command,description.command);assert.deepEqual(settings.args,description.args)}
  }
  await page.screenshot({path:path.join(out,'material-folders-dark.png'),fullPage:true});const result={passed:true,actual_react_panel:true,real_owner_api:true,folder_dialog_fixture:true,remove_then_add_unique_ids:true,existing_connection_folder_added:true,existing_rights_preserved:true,all_projects_default:true,dark_narrow_layout:true,client_connection_copy:['codex','claude','antigravity','generic'],native_clients_launched:false};fs.writeFileSync(path.join(ROOT,'build/mcp-capability-audit/MATERIAL_UI_VERIFIED.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{await browser?.close();await new Promise(resolve=>server.close(resolve));await gui.release();await broker.close();const profile=path.join(folder,'profile');assert.equal(path.dirname(profile),folder);if(fs.existsSync(profile))fs.rmSync(profile,{recursive:true,force:true,maxRetries:5,retryDelay:200})}
}
main().catch(error=>{console.error(error.stack);process.exitCode=1});
