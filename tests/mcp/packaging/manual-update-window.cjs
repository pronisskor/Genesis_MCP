const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=async function({ROOT,out}){
 const tools=require('../../../scripts/mcp/toolchain.cjs').toolchain(),folder=path.join(out,'manual-window'),service=path.join(folder,'mcp/service');fs.mkdirSync(service,{recursive:true});fs.mkdirSync(path.join(folder,'updates'),{recursive:true});
 fs.writeFileSync(path.join(folder,'updates/pending.json'),JSON.stringify({version:'0.1.16',archive:'legacy-cache'}));
 fs.writeFileSync(path.join(service,'client.mjs'),"export async function acquireService(){throw Error('The existing GUI connection must be reused')}");
 const electron=path.join(folder,'electron.mjs'),context=path.join(folder,'context.mjs');
 fs.writeFileSync(electron,"export const app={getVersion:()=> '0.1.15',isPackaged:true,quit(){globalThis.__manualUpdateQuits=(globalThis.__manualUpdateQuits||0)+1}};export const ipcMain={handle(name,fn){globalThis.__manualUpdateHandlers.set(name,fn)}};");
 fs.writeFileSync(context,'export const mcpPaths=()=>('+JSON.stringify({installationRoot:folder,root:folder,dataRoot:folder,packaged:false})+');');
 const compiled=path.join(folder,'updater.cjs');
 await tools.require('esbuild').build({entryPoints:[path.join(ROOT,'desktop/github-updater.ts')],outfile:compiled,bundle:true,platform:'node',format:'cjs',alias:{electron},plugins:[{name:'context-fixture',setup(build){build.onResolve({filter:/mcp-context[.]js/},()=>({path:context}))}}],logLevel:'silent'});
 globalThis.__manualUpdateHandlers=new Map();globalThis.__manualUpdateQuits=0;
 const original=global.fetch,actions=[];global.fetch=async(_url,args)=>{const action=JSON.parse(args.body).action;actions.push(action);return new Response(JSON.stringify(action==='apply'?{action:'exit',version:'0.1.16'}:{currentVersion:'0.1.15',state:'available',availableVersion:'0.1.16',canCheck:true}))};
 const updater=require(compiled),ctx={target:folder},connection={baseUrl:'http://127.0.0.1:1',token:'synthetic-test-only'},window={webContents:{mainFrame:{}}};
 try{
  let shown=false;assert.equal(await updater.applyBeforeStartup(ctx,async()=>{shown=true}),'continue');assert.equal(shown,false);assert.deepEqual(actions,[]);
  updater.checkAfterLoaded(ctx,connection);await new Promise(r=>setTimeout(r,1600));assert.deepEqual(actions,['finish-startup'],'Startup may clean completed updates, but must not check, download or apply');
  updater.registerUpdateSettings(window,ctx,connection);const event={sender:window.webContents,senderFrame:window.webContents.mainFrame},handlers=globalThis.__manualUpdateHandlers;
  await handlers.get('genesis:check-updates')(event);assert.equal(actions.at(-1),'check');assert(!actions.includes('apply'));
  await Promise.all([handlers.get('genesis:apply-update')(event),handlers.get('genesis:apply-update')(event)]);assert.equal(actions.filter(x=>x==='apply').length,1);
  await new Promise(r=>setTimeout(r,70));assert.equal(globalThis.__manualUpdateQuits,1);
  assert.throws(()=>handlers.get('genesis:apply-update')({sender:window.webContents,senderFrame:{}}),/앱에서/);
  return {cached_update_does_not_run_on_startup:true,startup_cleanup_only:true,existing_gui_lease_reused:true,explicit_click_handoff:true,duplicate_click_deduplicated:true,foreign_frame_rejected:true};
 }finally{await updater.releaseUpdateConnections();global.fetch=original;delete globalThis.__manualUpdateHandlers;delete globalThis.__manualUpdateQuits}
};
