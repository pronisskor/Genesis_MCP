const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const {pathToFileURL}=require('node:url');
module.exports=async function({ROOT,out}){
 const load=file=>import(pathToFileURL(path.join(ROOT,file)).href),{ServiceBroker}=await load('mcp/service/broker.mjs'),{layout,writePrivate}=await load('mcp/service/layout.mjs');
 const {Client}=await load('node_modules/@modelcontextprotocol/client/dist/index.mjs'),{StdioClientTransport}=await load('node_modules/@modelcontextprotocol/client/dist/stdio.mjs');
 fs.mkdirSync(out,{recursive:true});const data=fs.mkdtempSync(path.join(out,'reconnect-'));
 const configuration={installationRoot:ROOT,dataRoot:data,packaged:false,code:path.join(ROOT,'backend'),serviceNode:{executable:process.execPath,sha256:crypto.createHash('sha256').update(fs.readFileSync(process.execPath)).digest('hex')}};
 const backend=()=>({connection:null,pid:null,configured:()=>false,alive:()=>false,start:async()=>null,stop:async()=>{},cancelAll:async()=>{}});
 let broker,client;
 try{
  broker=new ServiceBroker(configuration,{backend:backend(),idleMilliseconds:60000});await broker.start();writePrivate(layout(ROOT,data).configuration,configuration);
  broker.grants.setEnabled(true);const grant=broker.grants.create({name:'Connection recovery fixture',projects:[],project_scope:'all',rights:['read'],features:['video']});
  client=new Client({name:'persistent-reconnect-test',version:'1'},{logger:{debug(){},warn(){}}});
  await client.connect(new StdioClientTransport({command:process.execPath,args:[path.join(ROOT,'mcp/stdio.mjs'),'--config',broker.paths.configuration,'--grant-id',grant.id],env:{...process.env,GENESIS_MCP_GRANT_TOKEN:grant.grant_token},cwd:ROOT,stderr:'pipe'}));
  const version=JSON.parse(fs.readFileSync(path.join(ROOT,'package.json'),'utf8')).version;assert.equal(client.getServerVersion().version,version);
  const call=async()=>{const response=await client.callTool({name:'genesis_status',arguments:{}});return response.structuredContent};
  assert.equal((await call()).ok,true,'Initial registered SDK session must work');
  await broker.close();broker=new ServiceBroker(configuration,{backend:backend(),idleMilliseconds:60000});await broker.start();
  const restarted=await call();assert.equal(restarted.ok,true,'The same MCP client must reconnect after its app service restarts: '+JSON.stringify(restarted));assert.equal(restarted.data.version,version);
  for(const [id,session] of broker.sessions)if(session.role==='mcp')broker.sessions.delete(id);
  const expired=await call();assert.equal(expired.ok,true,'An expired MCP session must be renewed without restarting the agent: '+JSON.stringify(expired));
  broker.grants.revoke(grant.id);const revoked=await call();assert.equal(revoked.ok,false);assert.equal(revoked.error.code,'PERMISSION_DENIED','Connection recovery must never restore revoked permissions');
  return {same_sdk_transport_after_broker_restart:true,expired_session_renewed:true,revoked_permission_preserved:true,actual_sdk_stdio:true,models_loaded:false};
 }finally{await client?.close().catch(()=>{});await broker?.close().catch(()=>{});assert.equal(path.dirname(data),path.resolve(out));fs.rmSync(data,{recursive:true,force:true})}
};
if(require.main===module){const ROOT=path.resolve(__dirname,'../../..'),out=path.join(ROOT,'build/mcp-capability-audit');module.exports({ROOT,out}).then(result=>{fs.writeFileSync(path.join(out,'RECONNECT_VERIFIED.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result))}).catch(error=>{console.error(error.stack);process.exitCode=1})}
