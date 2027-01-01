const fs=require('node:fs'),path=require('node:path'),{pathToFileURL}=require('node:url');
const ROOT=path.resolve(__dirname,'../../..');
async function main(){
 const out=fs.mkdtempSync(path.join(ROOT,'build/mcp-access-'));
 const load=file=>import(pathToFileURL(path.join(ROOT,file)).href);
 const {ServiceBroker}=await load('mcp/service/broker.mjs'),{acquireService}=await load('mcp/service/client.mjs'),{writePrivate}=await load('mcp/service/layout.mjs');
 const selected={installationRoot:ROOT,dataRoot:path.join(out,'data'),code:path.join(ROOT,'backend'),serviceNode:require('../../../scripts/mcp/node-runtime.cjs').selected()};
 const broker=new ServiceBroker(selected,{idleMilliseconds:60000});await broker.start();writePrivate(broker.paths.configuration,selected);
 const gui=await acquireService(selected,{role:'gui'});
 try{
  const result=await require('../registration/ui.cjs')({gui,ROOT,out,selected});
  console.log(JSON.stringify({...result,out}));
 }finally{await gui.release();await broker.close();}
}
main().catch(error=>{console.error(error.stack);process.exitCode=1});
