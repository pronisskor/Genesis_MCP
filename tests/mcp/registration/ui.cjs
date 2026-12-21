const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict'),{createRequire}=require('node:module');
module.exports=async function({gui,ROOT,out}){
 const {toolchain}=require('../../../scripts/mcp/toolchain.cjs'),tools=toolchain(),esbuild=tools.require('esbuild'),folder=path.join(out,'browser');fs.mkdirSync(folder,{recursive:true});
 const source=`import React from 'react';import{createRoot}from'react-dom/client';import{connect}from ${JSON.stringify(path.join(ROOT,'frontend/lib/client.ts'))};import{McpSetupPanel}from ${JSON.stringify(path.join(ROOT,'frontend/components/McpSetupPanel.tsx'))};await connect();createRoot(document.getElementById('root')).render(<McpSetupPanel/>);`;
 await esbuild.build({stdin:{contents:source,loader:'tsx',resolveDir:ROOT},outfile:path.join(folder,'panel.js'),bundle:true,format:'esm',jsx:'automatic',alias:{react:path.join(tools.root,'node_modules/react'),'react-dom':path.join(tools.root,'node_modules/react-dom')},logLevel:'silent'});
 const html='<!doctype html><html data-theme="dark"><head><meta charset="utf-8"><link rel="stylesheet" href="/panel.css"><style>body{margin:0;padding:16px;background:#1c202d;color:#dbe1f1;font:14px Segoe UI,Malgun Gothic,sans-serif}button,input{font:inherit}input{background:#171c28;color:inherit;border:1px solid #62708b;padding:8px;border-radius:6px}*{box-sizing:border-box}</style></head><body><div id="root"></div><script type="module" src="/panel.js"></script></body></html>';
 const server=http.createServer((req,res)=>{const name=new URL(req.url,'http://127.0.0.1').pathname;if(name==='/'){res.setHeader('Content-Type','text/html');res.end(html);return;}if(!['/panel.css','/panel.js'].includes(name)){res.writeHead(404);res.end();return;}res.setHeader('Content-Type',name.endsWith('.css')?'text/css':'text/javascript');res.end(fs.readFileSync(path.join(folder,name.slice(1))));});
 let browser;try{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const req=createRequire(fs.realpathSync(path.join(ROOT,'mcp/toolchains/hyperframes/node_modules/hyperframes/package.json'))),puppeteer=req('puppeteer-core');
  const browserPath=path.join(ROOT,'build/mcp-tooling/hf-profile/.cache/hyperframes/chrome/chrome-headless-shell/win64-158.0.8127.107/chrome-headless-shell-win64/chrome-headless-shell.exe');
  browser=await puppeteer.launch({executablePath:browserPath,headless:true,userDataDir:path.join(folder,'profile'),args:['--disable-gpu']});const page=await browser.newPage();await page.setViewport({width:760,height:900});
  await page.evaluateOnNewDocument(connection=>{window.genesis={connection:async()=>connection,mcpSetup:async()=>({node_ready:false,registration_available:true})};},{baseUrl:gui.baseUrl,token:gui.token});
  await page.goto('http://127.0.0.1:'+server.address().port);await page.waitForFunction(()=>document.body.innerText.includes('연결 권한 시험 프로젝트'));
  assert(await page.evaluate(()=>document.body.innerText.includes('MCP 실행 도구 준비 필요')));assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth));
  assert(await page.evaluate(()=>!Array.from(document.querySelectorAll('button')).some(b=>b.textContent==='연결 만들기'&&!b.disabled)));
  const colors=await page.$eval('.mcp-setup-needed',node=>({bg:getComputedStyle(node).backgroundColor,fg:getComputedStyle(node).color}));assert.notEqual(colors.bg,colors.fg);
  await page.screenshot({path:path.join(out,'connection-dark-narrow.png'),fullPage:true});return {dark_narrow_ui:true,missing_runtime_explained:true,create_disabled_until_runtime_ready:true};
 }finally{await browser?.close();await new Promise(resolve=>server.close(resolve));}
};
