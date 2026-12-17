// Local operator preparation. No source environment or model is written.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url');
const ROOT=path.resolve(__dirname,'../../..'),out=path.join(ROOT,'build/mcp-feature-links/working'),data=path.join(out,'data'),app=path.join(out,'product/app'),runtime=path.join(data,'runtime');
const original=path.resolve(ROOT,'../Genesis_newPY'),prior=path.join(ROOT,'build/local-run/startup-fix-1797432695193');
const record=path.join(ROOT,'docs/mcp/feature-links/working.json');
async function main(){
 const io=await import(pathToFileURL(path.join(ROOT,'scripts/mcp/distribution/io.mjs'))),catalog=require('../distribution/catalog.json');
 const copy=async(a,b)=>{io.unlinked(a);io.unlinked(b);if(!fs.existsSync(b)){await fs.promises.mkdir(path.dirname(b),{recursive:true});await fs.promises.cp(a,b,{recursive:true,dereference:false,filter:p=>!p.split(path.sep).some(x=>['__pycache__','.git'].includes(x))&&!p.endsWith('.pyc')});}};
 fs.mkdirSync(data,{recursive:true});
 io.json(record,{schema_version:1,out,data,app,runtime,original_user_installation:prior,public_deployment:false});
 await copy(path.join(prior,'data/runtime'),runtime);console.log('OWNED_RUNTIME_COPIED');
 await copy(path.join(prior,'app'),app);
 const toolsSource=path.join(ROOT,'build/mcp-tests/packaging-formal-1797424481440/사용자 자료');
 await copy(path.join(toolsSource,'tools'),path.join(data,'tools'));console.log('OWNED_TOOLS_COPIED');
 const overlay=async(id,destination,archiveName)=>{
  const row=catalog.components.find(r=>r.id===id),archive=path.join(ROOT,'build/mcp-components',archiveName),stage=path.join(out,'components',id);
  assert.equal(await io.digest(archive),row.sha256);await copyArchive();
  async function copyArchive(){if(!fs.existsSync(stage))await io.extract(archive,stage,{maximumBytes:row.expanded_bytes,maximumFiles:row.files});
   const m=io.read(path.join(stage,'COMPONENT.json'));assert(m?.files);for(const[name,spec]of Object.entries(m.files)){const source=io.owned(stage,name);assert.equal(fs.statSync(source).size,spec.bytes);assert.equal(await io.digest(source),spec.sha256);const target=io.owned(destination,name);fs.mkdirSync(path.dirname(target),{recursive:true});if(!fs.existsSync(target))fs.copyFileSync(source,target);else assert.equal(await io.digest(target),spec.sha256);}}
 };
 await overlay('engine-dependencies-h3',path.join(runtime,'engine-dependencies/h3'),'engine-dependencies-h3.zip');
 await overlay('h3-workflow-code',path.join(out,'product/h3-workflow-engine'),'h3-workflow-code.zip');
 const support=path.join(ROOT,'build/mcp-components/minigene-h3-support.zip');assert.equal(await io.digest(support),catalog.components.find(r=>r.id==='h3-support').sha256);
 // Source snapshots are replaced only in the owned inactive staging app.
 await fs.promises.cp(path.join(ROOT,'backend'),path.join(app,'resources/backend'),{recursive:true,filter:p=>!p.includes('__pycache__')&&!p.endsWith('.pyc')});
 fs.copyFileSync(support,path.join(app,'resources/backend/genesis/runtime/resources/minigene-h3-support.zip'));
 await fs.promises.cp(path.join(ROOT,'backend'),path.join(data,'backend'),{recursive:true,filter:p=>!p.includes('__pycache__')&&!p.endsWith('.pyc')});
 console.log('OWNED_H3_CODE_READY');
 const base=path.resolve(ROOT,'../../Genesis/workspace/variants/generation-only-20261209/design-preview/user/runtime-online/cp313-torch210-cu128-v1-8d7e82ffc21d/Lib/site-packages');
 for(const name of ['nvvfx','nvidia_vfx-0.2.0.0.dist-info'])await copy(path.join(base,name),path.join(runtime,'Lib/site-packages',name));
 const cuda=path.join(data,'tools/cut-cuda');fs.mkdirSync(cuda,{recursive:true});
 const local=[];
 for(const name of fs.readdirSync(path.join(base,'torch/lib'))){if(!/^(cublas|cudart|cudnn|nvrtc|nvJitLink|zlibwapi).*\.dll$/i.test(name))continue;const source=path.join(base,'torch/lib',name),target=path.join(cuda,name);if(!fs.existsSync(target))fs.copyFileSync(source,target);assert.equal(await io.digest(source),await io.digest(target));local.push({source,target,sha256:await io.digest(target),bytes:fs.statSync(target).size,license:'NVIDIA CUDA/cuDNN redistributable terms bundled with source Torch'});}
 for(const folder of fs.readdirSync(base).filter(x=>/^torch-.*\.dist-info$/.test(x))){const licenses=path.join(base,folder,'licenses');if(fs.existsSync(licenses))await copy(licenses,path.join(ROOT,'notices/mcp-feature-links/cuda',folder));}
 await copy(path.join(base,'nvidia_vfx-0.2.0.0.dist-info/licenses'),path.join(ROOT,'notices/mcp-feature-links/nvidia-vfx'));
 io.json(path.join(ROOT,'docs/mcp/feature-links/local-dlls.json'),local);
 const ffmpegFolder=path.join(runtime,'Lib/site-packages/imageio_ffmpeg/binaries'),cutFfmpeg=fs.readdirSync(ffmpegFolder).filter(name=>/^ffmpeg.*\.exe$/i.test(name));assert.equal(cutFfmpeg.length,1);
 const paths={video_models:path.join(original,'local-assets/models-h3'),image_models:path.resolve(ROOT,'../../Genesis/workspace/variants/generation-only-20261209/data/models'),voice_root:path.join(original,'local-assets/voxcpm2'),music_models:path.join(original,'local-assets/ace-step-1.5/models'),music_sdk:path.join(out,'product/h3-workflow-engine/build/ComfyUI'),cut_models:path.join(data,'models-cut'),cut_cuda:cuda,ffmpeg:path.join(ffmpegFolder,cutFfmpeg[0])};
 io.json(path.join(data,'setup/feature-links.json'),{schema_version:1,product:'com.genesis.mcp',paths});
 const node=path.join(data,'tools/node/node.exe');io.json(path.join(data,'setup/node.json'),{executable:node,version:'24.24.0',sha256:await io.digest(node)});
 io.json(path.join(data,'mcp/hyperframes-toolchain.json'),{version:'0.10.46',node,cli:path.join(data,'tools/hyperframes/node_modules/hyperframes/bin/hyperframes.mjs'),browser:path.join(data,'tools/chromium/chrome-headless-shell-win64/chrome-headless-shell.exe'),ffmpeg:path.join(data,'tools/ffmpeg/ffmpeg.exe'),ffprobe:path.join(data,'tools/ffmpeg/ffprobe.exe')});
 const checked=[];const cache=io.read(path.join(ROOT,'docs/mcp/feature-links/local-models.json'),[]);
 for(const feature of ['video','image','voice','music']){for(const row of catalog.models[feature]){const root=feature==='voice'?path.join(paths.voice_root,'model'):paths[feature+'_models'],file=io.unlinked(path.join(root,row.target)),stat=fs.statSync(file);assert.equal(stat.size,row.bytes);const known=cache.find(x=>x.path===file&&x.bytes===stat.size&&x.mtime===stat.mtimeMs&&x.sha256===row.sha256);if(!known)assert.equal(await io.digest(file),row.sha256);checked.push({...row,feature,path:file,mtime:stat.mtimeMs,read_only_reference:true});console.log('MODEL_VERIFIED',feature,row.target);io.json(path.join(ROOT,'docs/mcp/feature-links/local-models.json'),checked);}}
 console.log('CORE_PREPARATION_COMPLETE',out);
}
main().catch(e=>{console.error(e.stack);process.exitCode=1});
