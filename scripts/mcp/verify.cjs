const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict'),cp=require('node:child_process');
const ROOT=path.resolve(__dirname,'../..'),PARENT=path.dirname(ROOT),mode=process.argv[2];
const hash=p=>crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
if(mode==='baseline'){
 const record=JSON.parse(fs.readFileSync(path.join(ROOT,'docs/mcp/baseline.json'))),source=path.join(PARENT,record.source);
 assert.equal(record.version,'0.2.8');assert.equal(record.source_head,cp.execFileSync('git',['-C',source,'rev-parse','HEAD'],{encoding:'utf8'}).trim());
 for(const [name,expected]of Object.entries(record.source_files))assert.equal(hash(path.join(source,name)),expected,'Source changed: '+name);
 for(const [name,expected]of Object.entries(record.target_files)){const f=path.join(ROOT,name);assert(!fs.lstatSync(f).isSymbolicLink(),name);assert.equal(hash(f),expected,'Copy mismatch: '+name);}
 for(const name of ['.git','node_modules','models','workspace','local-assets','.env'])assert(!fs.existsSync(path.join(ROOT,name)),'Excluded copy: '+name);
 for(const name of ['projectCache','deferredPlayback','queueIdentity','playbackDuration','progressPanel','displayZoom'])assert(record.features[name],name);
 assert.equal(record.copied_runtime,false);assert.equal(record.copied_models,false);assert(fs.existsSync(path.join(ROOT,'vendor/program-sdk/dist/index.html')));
 console.log(JSON.stringify({passed:true,mode,source_files:Object.keys(record.source_files).length,program_files:Object.keys(record.target_files).length,backend_differences:record.backend_differences.length,original_unchanged:true,no_runtime_or_models_copied:true}));
}else{
 const folder=mode==='hyperframes'?'editing':mode;
 const candidates=[path.join(ROOT,'tests/mcp',folder,'index.cjs'),path.join(ROOT,'scripts/mcp/tests',mode+'.cjs')];
 const suite=candidates.find(file=>fs.existsSync(file));assert(suite,'Verification suite has not been implemented: '+mode);
 const run=cp.spawnSync(process.execPath,[suite,...process.argv.slice(3)],{cwd:ROOT,stdio:'inherit',windowsHide:true,env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});if(run.error)throw run.error;process.exitCode=run.status??1;
}

