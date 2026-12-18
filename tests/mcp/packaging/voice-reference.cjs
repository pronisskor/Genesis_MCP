const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');

module.exports=async function verifyReferenceRepair({ROOT,out,runtime,wheelDirectory}){
 const distribution=path.join(ROOT,'scripts/mcp/distribution');
 const {Installer,loadCatalog}=await import(pathToFileURL(path.join(distribution,'installer.mjs')).href);
 const {voiceReferenceWheels,voiceReferenceReady}=await import(pathToFileURL(path.join(distribution,'voice-reference.mjs')).href);
 const catalog=loadCatalog(),dataRoot=path.join(out,'data');
 const referenceModel={id:'voice:test-config',target:'config.json',sha256:'a'.repeat(64),bytes:2,published:true};
 catalog.models.voice=[referenceModel];
 const modelPath=path.join(dataRoot,'tts/model',referenceModel.target);
 fs.mkdirSync(path.dirname(modelPath),{recursive:true});fs.writeFileSync(modelPath,'{}');
 const installer=new Installer({
  paths:{dataRoot},configuration:{python:path.join(runtime,'python.exe'),generationRuntime:{runtime_root:runtime}},
  busy:async()=>false,publish:async operation=>operation(),
  commitRuntime:async()=>assert.fail('A reference-library repair must not replace the shared runtime'),
 },catalog);
 const record=path.join(installer.receipts,'voice.json');
 fs.writeFileSync(record,JSON.stringify({schema:1,feature:'voice',components:installer.dependencies('voice').map(({id,sha256})=>({id,sha256}))}));
 const previousReceipt=fs.readFileSync(record,'utf8');
 assert.equal(installer.status('voice').ready,false);
 assert.equal(installer.manifest('voice').download_bytes,voiceReferenceWheels.reduce((sum,row)=>sum+row.bytes,0));
 assert.deepEqual(installer.manifest('voice').missing,['참조 음성 처리 라이브러리']);

 const obtained=[];
 installer.get=async row=>{obtained.push(row.id);return path.join(wheelDirectory,row.filename);};
 await installer.dispatch({feature:'voice',action:'install',request_key:'test-reference-repair'});
 await installer.running.finished;
 const status=installer.status('voice');
 if(!status.ready){
  const diagnostic=path.join(installer.root,'history',status.job_id+'-diagnostic.json');
  assert.fail(fs.existsSync(diagnostic)?fs.readFileSync(diagnostic,'utf8'):status.error);
 }
 assert.deepEqual(obtained.sort(),voiceReferenceWheels.map(row=>row.id).sort());
 assert.equal(fs.readFileSync(record,'utf8'),previousReceipt);
 assert.equal(fs.readFileSync(modelPath,'utf8'),'{}');
 assert(voiceReferenceReady(dataRoot));
 return {dataRoot, reference_decode_and_resample:true, only_reference_wheels_obtained:true, existing_model_and_runtime_preserved:true};
};
