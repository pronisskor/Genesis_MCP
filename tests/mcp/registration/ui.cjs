const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict');
const {createRequire}=require('node:module'),{pathToFileURL}=require('node:url');
module.exports=async function({gui,ROOT,out,selected}){
 const {toolchain}=require('../../../scripts/mcp/toolchain.cjs'),tools=toolchain();
 const folder=path.join(out,'browser');fs.mkdirSync(folder,{recursive:true});
 const source=`
   import React from 'react';
   import {createRoot} from 'react-dom/client';
   import {connect} from './frontend/lib/client';
   import {AppSettings} from './frontend/components/AppSettings';
   import './frontend/styles.css';
   import './frontend/dark-mode.css';
   await connect();
   createRoot(document.getElementById('root')).render(<AppSettings health={{status:'needs_setup'}}
     prefs={{language:'ko',theme:'dark',zoom:100,notifications:{completed:true,failed:true,sound:false}}}
     onChange={async()=>{}} onClose={()=>{}}/>);`;
 await tools.require('esbuild').build({stdin:{contents:source,loader:'tsx',resolveDir:ROOT},outfile:path.join(folder,'panel.js'),bundle:true,format:'esm',jsx:'automatic',loader:{'.png':'dataurl','.woff2':'dataurl'},logLevel:'silent'});
 const html='<!doctype html><html data-theme="dark"><head><meta charset="utf-8"><link rel="stylesheet" href="/panel.css"></head><body><div id="root"></div><script type="module" src="/panel.js"></script></body></html>';
 const server=http.createServer((req,res)=>{
  if(req.url==='/'){res.setHeader('Content-Type','text/html');res.end(html);return;}
  if(!['/panel.css','/panel.js'].includes(req.url)){res.writeHead(404).end();return;}
  res.setHeader('Content-Type',req.url.endsWith('.css')?'text/css':'text/javascript');res.end(fs.readFileSync(path.join(folder,req.url.slice(1))));
 });
 const {changeAccess}=await import(pathToFileURL(path.join(ROOT,'mcp/registration/access.mjs')).href);
 const config=path.join(folder,'config.toml'),original='[mcp_servers.other]\ncommand = "kept.exe"\n';
 fs.writeFileSync(config,original);
 const change=enabled=>changeAccess(gui,()=>selected,config,enabled);
 await change(false);
 const assets=path.join(ROOT,'build/mcp-capability-audit/paths.json');
 const hf=fs.existsSync(assets)?JSON.parse(fs.readFileSync(assets)).hyperframes:null;
 const pkg=hf?path.join(path.dirname(hf.cli),'../package.json'):path.join(ROOT,'mcp/toolchains/hyperframes/node_modules/hyperframes/package.json');
 const puppeteer=createRequire(fs.realpathSync(pkg))('puppeteer-core');
 const browserPath=hf?.browser||path.join(ROOT,'build/mcp-tooling/hf-profile/.cache/hyperframes/chrome/chrome-headless-shell/win64-158.0.8127.107/chrome-headless-shell-win64/chrome-headless-shell.exe');
 let browser;
 try{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  browser=await puppeteer.launch({executablePath:browserPath,headless:true,userDataDir:path.join(folder,'profile'),args:['--disable-gpu']});
  const page=await browser.newPage();await page.setViewport({width:900,height:980});page.setDefaultTimeout(10000);
  page.on('pageerror',error=>console.error(error.message));
  await page.exposeFunction('accessRequest',async({action})=>{assert(['enable','disable'].includes(action));return change(action==='enable')});
  await page.evaluateOnNewDocument(connection=>{window.genesis={connection:async()=>connection,about:async()=>({}),mcpSetup:window.accessRequest};},{baseUrl:gui.baseUrl,token:gui.token});
  await page.goto('http://127.0.0.1:'+server.address().port);
  const waitFor=checked=>page.waitForFunction(value=>{const input=document.querySelector('#mcp-access');return input&&!input.disabled&&input.checked===value}, {}, checked);
  await waitFor(false);
  assert.deepEqual(await page.$$eval('.app-settings-tabs button',nodes=>nodes.map(n=>n.textContent)),['일반','앱 정보']);
  assert.equal(await page.$$eval('.mcp-access input,.mcp-access button,.mcp-access select',nodes=>nodes.length),1);
  await page.click('#mcp-access');await waitFor(true);
  const saved=fs.readFileSync(config,'utf8');assert(saved.startsWith(original)&&saved.includes('# BEGIN GENESIS_MCP'));
  await page.reload();await waitFor(true);
  await page.evaluate(()=>Promise.all(document.getAnimations().map(animation=>animation.finished)));
  await page.screenshot({path:path.join(out,'mcp-general-settings.png')});
  await page.setViewport({width:760,height:790});
  assert(await page.evaluate(()=>document.querySelector('.app-settings-content').scrollWidth<=document.querySelector('.app-settings-content').clientWidth));
  await page.click('#mcp-access');await waitFor(false);
  assert.equal(fs.readFileSync(config,'utf8').trim(),original.trim());
  return {single_mcp_switch:true,no_mcp_tab:true,auto_registration:true,disabled_after_removal:true,narrow_layout:true};
 }finally{await browser?.close();if(server.listening)await new Promise(resolve=>server.close(resolve));}
};
