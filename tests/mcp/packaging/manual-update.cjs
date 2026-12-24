const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const {pathToFileURL}=require('node:url');
module.exports=async function({ROOT,out}){
 const folder=path.join(out,'manual-update'),resources=path.join(folder,'resources'),data=path.join(folder,'data');fs.mkdirSync(resources,{recursive:true});
 const payload=Buffer.from('Synthetic update payload: no program is launched'),hash=crypto.createHash('sha256').update(payload).digest('hex');let descriptor,hits=[],drained=0,busy=false;
 const server=http.createServer((req,res)=>{hits.push(req.url);if(req.url==='/feed'){res.end(JSON.stringify(descriptor));return}if(req.url==='/program.zip'){res.setHeader('Content-Length',payload.length);res.end(payload);return}res.writeHead(404).end()});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const base='http://127.0.0.1:'+server.address().port;
 const identity={version:'0.1.15',repository:'pronisskor/Genesis_MCP',validation_only:true,validation_feed:base+'/feed'};
 fs.writeFileSync(path.join(resources,'update-release.json'),JSON.stringify(identity));
 descriptor={schema_version:1,product:'com.genesis.mcp',repository:identity.repository,track:'mcp',version:'0.1.16',payload:{url:base+'/program.zip',bytes:payload.length,sha256:hash}};
 const ctx={configuration:{packaged:true,resourcesRoot:resources},paths:{dataRoot:data},busy:async()=>busy,drainForUpdate:async()=>{drained++;throw Error('STOP_BEFORE_FILE_REPLACEMENT')}};
 const updater=await import(pathToFileURL(path.join(ROOT,'scripts/mcp/distribution/updater.mjs')).href);
 try{
  await updater.onStart(ctx);assert.deepEqual(hits,[],'Startup must not check or download');
  const available=await updater.checkUpdates(ctx);assert.equal(available.state,'available');assert.equal(available.automatic,false);assert.equal(available.availableVersion,'0.1.16');
  assert.deepEqual(hits,['/feed']);assert(!fs.existsSync(path.join(data,'updates/pending.json')));
  busy=true;await assert.rejects(updater.update({action:'apply'},ctx),/SERVICE_DRAINING/);assert(!hits.includes('/program.zip'));busy=false;
  await assert.rejects(updater.update({action:'apply'},ctx),/STOP_BEFORE_FILE_REPLACEMENT/);
  assert.equal(drained,1);assert.equal(hits.filter(p=>p==='/program.zip').length,1);
  const pending=JSON.parse(fs.readFileSync(path.join(data,'updates/pending.json'),'utf8'));assert.equal(pending.archive_sha256,hash);assert.deepEqual(fs.readFileSync(pending.archive),payload);
  assert.equal(updater.updateStatus(ctx).state,'downloaded');
  const before=hits.length;await updater.onStart(ctx);assert.equal(hits.length,before,'A cached download must not be applied at startup');
  return {startup_has_no_update_network:true,check_is_metadata_only:true,download_requires_apply:true,busy_generation_blocks_download:true,cached_update_waits_for_click:true};
 }finally{await new Promise(r=>server.close(r))}
};
