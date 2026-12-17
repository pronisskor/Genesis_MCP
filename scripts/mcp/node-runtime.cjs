const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),{spawnSync}=require('node:child_process');
const {ROOT}=require('./toolchain.cjs'),spec=require('../../mcp/service/node-runtime.json');
const root=path.join(ROOT,'build/mcp-tooling'),directory=path.join(root,spec.archive_root),executable=path.join(directory,'node.exe');
const hash=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
function selected(){
 if(!fs.existsSync(executable)||hash(executable)!==spec.executable_sha256)throw Error('Prepare the pinned private Node with node scripts/mcp/node-runtime.cjs --prepare.');
 return {executable,sha256:spec.executable_sha256,version:spec.version};
}
async function prepare(){
 fs.mkdirSync(root,{recursive:true});
 try{return selected();}catch{}
 const archive=path.join(root,spec.archive_root+'.zip');
 if(!fs.existsSync(archive)||hash(archive)!==spec.sha256){
  const response=await fetch(spec.url);if(!response.ok)throw Error('Official Node download failed.');
  const temporary=archive+'.partial',stream=fs.createWriteStream(temporary,{flags:'w'});
  await require('node:stream/promises').pipeline(require('node:stream').Readable.fromWeb(response.body),stream);
  if(hash(temporary)!==spec.sha256){fs.unlinkSync(temporary);throw Error('Official Node SHA256 mismatch.');}
  fs.renameSync(temporary,archive);
 }
 const extraction=spawnSync('powershell.exe',['-NoProfile','-NonInteractive','-Command','Expand-Archive -LiteralPath $env:GENESIS_MCP_NODE_ARCHIVE -DestinationPath $env:GENESIS_MCP_NODE_OUTPUT -Force'],{windowsHide:true,encoding:'utf8',env:{...process.env,GENESIS_MCP_NODE_ARCHIVE:archive,GENESIS_MCP_NODE_OUTPUT:root}});
 if(extraction.status!==0)throw Error('Private Node extraction failed.');
 return selected();
}
module.exports={selected,prepare};
if(require.main===module){if(!process.argv.includes('--prepare'))throw Error('Explicit --prepare is required.');prepare().then(value=>console.log(JSON.stringify({version:value.version,sha256:value.sha256,system_node_changed:false}))).catch(error=>{process.stderr.write(error.message+'\n');process.exitCode=1;});}
