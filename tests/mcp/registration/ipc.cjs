// CPU event fixture invokes the production IPC handler; not a native-window test.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=async function({ROOT,out,selected,gui,grantId}){
 const {toolchain}=require('../../../scripts/mcp/toolchain.cjs'),esbuild=toolchain().require('esbuild');
 const stub=path.join(out,'electron-event-fixture.mjs'),compiled=path.join(out,'ipc-handler.cjs');
 fs.writeFileSync(stub,"export const ipcMain={handle(name,handler){globalThis.__genesisMcpFixtureHandler=handler}};");
 await esbuild.build({entryPoints:[path.join(ROOT,'desktop/mcp-setup.ts')],outfile:compiled,bundle:true,platform:'node',format:'cjs',alias:{electron:stub},logLevel:'silent'});
 const mainFrame={},webContents={mainFrame},window={webContents};
 require(compiled).registerMcpSetup(window,()=>selected,gui,{codexConfig:path.join(out,'IPC fixture/config.toml')});
 const handler=globalThis.__genesisMcpFixtureHandler;delete globalThis.__genesisMcpFixtureHandler;
 await assert.rejects(()=>handler({sender:{},senderFrame:mainFrame},{action:'status'}));
 await assert.rejects(()=>handler({sender:webContents,senderFrame:{}},{action:'status'}));
 const event={sender:webContents,senderFrame:mainFrame};
 await assert.rejects(()=>handler(event,{action:'execute',command:'blocked'}));
 await assert.rejects(()=>handler(event,{action:'status',file:'C:/Windows/win.ini'}));
 assert.equal((await handler(event,{action:'status'})).node_ready,true);
 const description=await handler(event,{action:'describe',id:grantId});assert(description.toml.includes('[mcp_servers.genesis_mcp_'));
 assert((await handler(event,{action:'register',id:grantId})).registered);assert.equal((await handler(event,{action:'unregister',id:grantId})).registered,false);
 await assert.rejects(()=>handler(event,{action:'enable',id:grantId}));
 assert.equal((await handler(event,{action:'enable'})).enabled,true);
 assert.equal((await handler(event,{action:'disable'})).enabled,false);
 return {production_ipc_handler_cpu_guard:true,foreign_frame_denied:true,arbitrary_action_path_denied:true};
};
