// Reproduce the verified 0.2.8 program inputs without copying models or personal state.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),cp=require('node:child_process'),assert=require('node:assert/strict');
const ROOT=path.resolve(__dirname,'../..'),PARENT=path.dirname(ROOT),SOURCE=path.join(PARENT,'Genesis_newPY');
const RELEASE=path.join(SOURCE,'build/result-identity-release/20261215.1797342957974');
const hash=p=>crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const relative=p=>path.relative(ROOT,p).replaceAll('\\','/');
const badParts=new Set(['.git','node_modules','models','workspace','data','app-data','electron-profile','__pycache__','.code-edit','.code-edit-plan','local-assets','logs','cache']);
function permitted(name,{sdk=false}={}){
 const parts=name.split('/');if(parts.some(x=>badParts.has(x)))return false;
 if(parts.some(x=>x.startsWith('.env'))||/\.(?:safetensors|gguf|pt|pth|onnx|pyc|pyo|exe|dll|zip|7z)$/i.test(name))return false;
 if(/(?:^|\/)(?:auth|accounts|credentials|secrets|installation|startup)\.json$/i.test(name))return false;
 if(/^backend\/genesis\/image\/qwen_[^/]+\.py$/.test(name)||/^backend\/genesis\/(?:image\/(?:workflows|resources\/qwen21)|prompts\/(?:references|resources)\/qwen21)\//.test(name))return false;
 return sdk?!name.startsWith('support/'):true;
}
const sourceFiles={},targetFiles={},provenance={};
function copy(from,to,label){
 assert(fs.lstatSync(from).isFile()&&!fs.lstatSync(from).isSymbolicLink(),from);
 fs.mkdirSync(path.dirname(to),{recursive:true});fs.copyFileSync(from,to);
 assert.equal(hash(from),hash(to));targetFiles[relative(to)]=hash(to);provenance[relative(to)]=label;
}
const head=cp.execFileSync('git',['-C',SOURCE,'rev-parse','HEAD'],{encoding:'utf8'}).trim();
assert.equal(head,'b1b78e445823b4dbd24c205db715f4e530f85b1f','Source moved since the approved baseline; review the new source first.');
assert.equal(cp.spawnSync('git',['-C',SOURCE,'diff','--quiet']).status,0,'Tracked source changes require reconciliation.');
const tracked=cp.execFileSync('git',['-C',SOURCE,'ls-files','-z'],{encoding:'utf8'}).split('\0').filter(Boolean);
for(const name of tracked){if(!permitted(name))continue;const from=path.join(SOURCE,name);sourceFiles[name]=hash(from);if(name==='PRESERVED_BASELINES.json')continue;copy(from,path.join(ROOT,name),'tracked-source');}
function tree(from,to,label,prefix=''){
 for(const row of fs.readdirSync(from,{withFileTypes:true})){
  const name=prefix+row.name;if(!permitted(name,{sdk:label==='released-program-sdk'}))continue;
  if(row.isDirectory())tree(path.join(from,row.name),path.join(to,row.name),label,name+'/');
  else if(row.isFile())copy(path.join(from,row.name),path.join(to,row.name),label);
 }
}
const sdk=path.join(RELEASE,'app-source');
tree(sdk,path.join(ROOT,'vendor/program-sdk'),'released-program-sdk');
const deployed=path.join(RELEASE,'distribution/app/resources/backend');
const backendDifferences=[];
function overlay(from,prefix=''){
 for(const row of fs.readdirSync(from,{withFileTypes:true})){
  const name=prefix+row.name,rel='backend/'+name;if(!permitted(rel))continue;
  if(row.isDirectory())overlay(path.join(from,row.name),name+'/');
  else if(row.isFile()){
   const to=path.join(ROOT,rel),releasedSha=hash(path.join(from,row.name)),old=fs.existsSync(to)?hash(to):null;
   if(old!==releasedSha)backendDifferences.push({path:rel,tracked_sha256:old,released_sha256:releasedSha});
   copy(path.join(from,row.name),to,'released-backend');
  }
 }
}
overlay(deployed);
const graph=path.join(SOURCE,'graphify-out/graph.json');
if(fs.existsSync(graph))copy(graph,path.join(ROOT,'docs/mcp/analysis/graph.json'),'read-only-source-graph');
const agent=path.join(ROOT,'AGENTS.md');
fs.appendFileSync(agent,'\n\n## Genesis_MCP 독립 복제본 — 2026-12-16 승인 범위\n\n- 사용자가 승인한 plan-20261216-minigene-mcp-02의 로컬 MCP·내장 에이전트 제거·별도 HyperFrames 편집·연결 화면·선택 설치·독립 업데이트 구현은 이 복제본에서 수행한다.\n- 원본 Genesis_newPY와 Genesis_Tela 및 특별 보존 자료를 수정하지 않는다. 기존 H3·Z-Image·LTX·업스케일·기존 컷 엔진 계산과 공통 Python 환경을 보존한다.\n- 새 HyperFrames 편집은 별도 mcp_editing 제공자로 추가한다. Qwen-Image를 복구하지 않는다.\n- 금지된 외부 MCP 목록과 한국어 표 보고 규칙을 유지한다.\n');
targetFiles['AGENTS.md']=hash(agent);
const forkDocs=JSON.parse(fs.readFileSync(path.join(ROOT,'scripts/mcp/fork-docs.json'),'utf8'));
for(const [name,body]of Object.entries(forkDocs)){fs.writeFileSync(path.join(ROOT,name),body);targetFiles[name]=hash(path.join(ROOT,name));provenance[name]='independent-fork-documentation';}
const features={
 projectCache:['frontend/lib/h3-project-navigation.ts','project'],
 deferredPlayback:['frontend/components/DeferredResultVideo.ts',''],
 queueIdentity:['frontend/components/H3ResultIdentity.ts',''],
 playbackDuration:['frontend/components/ResultGallery.tsx','H3PlaybackDuration'],
 progressPanel:['frontend/components/H3GenerationProgress.ts',''],
 displayZoom:['frontend/lib/deferred-result-video.ts','function zoom'],
 sourceVersion:['package.json','0.2.8']
};
const facts={};for(const [name,[file,text]]of Object.entries(features)){assert(fs.existsSync(path.join(ROOT,file)),file);assert(fs.readFileSync(path.join(ROOT,file),'utf8').includes(text),name);facts[name]={path:file,sha256:hash(path.join(ROOT,file))};}
const docs=path.join(ROOT,'docs/mcp');fs.mkdirSync(docs,{recursive:true});
const record={schema:1,source:'Genesis_newPY',source_head:head,source_product_commit:'03c27cd1a73da115789fea367b11df26eb73b508',version:'0.2.8',release_tag:'minimax-h3-16gb-v0.2.8-20261215.1797342957974',release_zip:{bytes:137778659,sha256:'072b635bd7f6843885195253dd61b98be6ae06efb5fcf46b4726a9dae3d4483c',origin:'existing-release-metadata-not-new-download'},source_files:sourceFiles,target_files:targetFiles,provenance,backend_differences:backendDifferences,features:facts,excluded:['.git','node_modules','build/dist source outputs except explicit program SDK','models','Python/library runtime','personal workspace/projects','accounts/credentials','SDK support zip (selected dependency installation)'],copied_runtime:false,copied_models:false,source_links:false};
fs.writeFileSync(path.join(docs,'baseline.json'),JSON.stringify(record,null,2)+'\n');
fs.writeFileSync(path.join(docs,'baseline-reconciliation.md'),'# 0.2.8 복제 기준\n\n저장소 소스와 실제 배포 프로그램 SDK를 분리 보존했다. 실제 배포 백엔드의 차이는 baseline.json의 backend_differences와 provenance로 기록하고 복제본에 반영했다. 보존 SDK는 vendor/program-sdk에 있으며 모델·Python·개인 데이터·지원 라이브러리 ZIP은 포함하지 않는다.\n\n복제 전후 프로그램 파일 해시를 대조한다. 이는 실행 기능 시험이나 새 GPU 성능 측정을 대신하지 않는다. 후속 TASK에서 새 소스를 빌드한 실제 GUI와 MCP 경로를 따로 검증한다.\n');
console.log(JSON.stringify({copied_files:Object.keys(targetFiles).length,tracked_files:Object.keys(sourceFiles).length,backend_differences:backendDifferences.length,source_head:head,runtime_copied:false,models_copied:false}));

