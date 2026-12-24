const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const {pathToFileURL}=require('node:url');
const {ROOT,toolchain}=require('../toolchain.cjs'),{closure}=require('./npm-closure.cjs'),{buildDesktop}=require('../build-desktop.cjs'),{buildFrontend}=require('../build-frontend.cjs');
const shared=require('../../github-auto-update/build.cjs'),{stamp}=require('../../newpy/build.cjs');
const sha=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
function copy(source,target,filter=()=>true){fs.mkdirSync(path.dirname(target),{recursive:true});fs.cpSync(source,target,{recursive:true,dereference:false,filter:(file)=>{assert(!fs.lstatSync(file).isSymbolicLink(),'Linked build input');return filter(file)}})}
function inventory(folder,prefix=''){const result={};for(const row of fs.readdirSync(folder,{withFileTypes:true})){const name=prefix+row.name,file=path.join(folder,row.name);if(row.isDirectory())Object.assign(result,inventory(file,name+'/'));else result[name]=sha(file);}return result;}
const productVersion=JSON.parse(fs.readFileSync(path.join(ROOT,'package.json'),'utf8')).version;
async function pack({version=productVersion,directory=path.join(ROOT,'build/mcp-release',Date.now()+''),compile=true,validationFeed,electronBase}={}){
 if(fs.existsSync(directory))throw Error('Immutable packaging output exists');fs.mkdirSync(directory,{recursive:true});const tools=toolchain();if(compile){await buildDesktop({prepare:false});await buildFrontend();}
 const source=path.join(directory,'asar-source'),product=path.join(directory,'program'),app=path.join(product,'app'),resources=path.join(app,'resources');fs.mkdirSync(resources,{recursive:true});
 const approvedBase=path.resolve(ROOT,'../Genesis_newPY/build/result-identity-release/20261215.1797342957974/distribution/app');
 const base=electronBase??(fs.existsSync(approvedBase)?approvedBase:path.dirname(tools.require('electron')));assert.equal(tools.require('electron/package.json').version,'41.0.2');
 for(const name of fs.readdirSync(base)){if(['resources','startup.json','installation.json','h3-models.json'].includes(name))continue;copy(path.join(base,name),path.join(app,name==='electron.exe'?'Genesis.exe':name));}
 for(const folder of ['dist','build/desktop'])copy(path.join(ROOT,folder),path.join(source,folder));
 fs.writeFileSync(path.join(source,'package.json'),JSON.stringify({name:'genesis-mcp',version,type:'module',main:'build/desktop/entry.cjs'}));
 const builtAt=new Date();const day=builtAt.toISOString().slice(0,10).replaceAll('-','');
 const build={version,builtAt:builtAt.toISOString(),buildId:day+'.'+builtAt.getTime(),product:'com.genesis.mcp',electron:'41.0.2',releaseTrack:'minimax-h3-16gb',repository:'pronisskor/Genesis_MCP'};fs.writeFileSync(path.join(source,'dist/build-info.json'),JSON.stringify(build));
 await shared.asar.createPackage(source,path.join(resources,'app.asar'));await stamp(path.join(app,'Genesis.exe'),path.join(resources,'app.asar'),version);
 copy(path.join(ROOT,'backend'),path.join(resources,'backend'),file=>!file.split(path.sep).some(p=>['__pycache__','.pytest_cache','tests'].includes(p))&&!/\.(?:pyc|pyo|safetensors|gguf|pth|pt|onnx)$/i.test(file)&&!file.endsWith('minigene-h3-support.zip'));
 copy(path.join(ROOT,'mcp'),path.join(resources,'mcp'),file=>!file.slice(path.join(ROOT,'mcp').length).split(path.sep).includes('toolchains'));
 copy(path.join(ROOT,'notices'),path.join(resources,'notices'));
 await tools.require('esbuild').build({entryPoints:[path.join(ROOT,'desktop/minigene-support.ts')],outfile:path.join(resources,'mcp/service/preparation.mjs'),platform:'node',format:'esm',target:'node22',bundle:true,logLevel:'silent'});
 closure(ROOT,['@modelcontextprotocol/server','zod'],resources);
 const setup=path.join(resources,'setup');fs.mkdirSync(setup);copy(path.join(ROOT,'scripts/mcp/distribution'),setup,file=>/\.(?:mjs|json|ps1)$/.test(file)||fs.statSync(file).isDirectory());
 fs.writeFileSync(path.join(setup,'setup-provider.mjs'),"export {dispatch,busy,stopInstallation} from './installer.mjs';export {onStart,update,restoreInstalledComponents,cleanupCompletedUpdates} from './updater.mjs';\n");
 const provider=await import(pathToFileURL(path.join(setup,'setup-provider.mjs')).href);
 for(const method of ['dispatch','busy','stopInstallation','onStart','update','restoreInstalledComponents','cleanupCompletedUpdates'])assert.equal(typeof provider[method],'function');
 fs.writeFileSync(path.join(resources,'update-release.json'),JSON.stringify({...build,track:'mcp',releaseTrack:'minimax-h3-16gb',updates_enabled:true,update_policy:'manual',automatic_updates:false,...(validationFeed?{validation_only:true,validation_feed:validationFeed}:{})}));
 fs.writeFileSync(path.join(app,'startup.json'),JSON.stringify({schema_version:1}));
 // No old Python, Torch, model weights, private connections, or preserved SDK UI.
 const rows=inventory(product);for(const name of Object.keys(rows)){if(name.startsWith('app/resources/notices/'))continue;assert(!/(?:^|\/)(?:python(?:w)?\.exe|node\.exe|torch|models|vendor|connections)(?:\/|$)|^app\/resources\/runtime\//i.test(name),'Unexpected bundled runtime: '+name);}
 const manifest={schema_version:1,product:'com.genesis.mcp',version,repository:'pronisskor/Genesis_MCP',files:rows,updates_enabled:true,update_policy:'manual',automatic_updates:false};fs.writeFileSync(path.join(product,'PROGRAM.json'),JSON.stringify(manifest,null,2));
 const zip=path.join(directory,`Genesis-MCP-${version}-program.zip`),powershell=path.join(process.env.SystemRoot,'System32/WindowsPowerShell/v1.0/powershell.exe');
 const zipped=cp.spawnSync(powershell,['-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',path.join(__dirname,'zip-program.ps1'),'-Source',product,'-Destination',zip],{windowsHide:true,encoding:'utf8'});if(zipped.status!==0)throw Error(zipped.stderr);
 const hashFile=path.join(directory,'program.sha256');fs.writeFileSync(hashFile,sha(zip));const setupExe=path.join(directory,`Genesis-MCP-${version}-Setup.exe`),framework=path.join(process.env.WINDIR,'Microsoft.NET/Framework64/v4.0.30319');
 const compiled=cp.spawnSync(path.join(framework,'csc.exe'),['/nologo','/target:winexe','/platform:x64','/optimize+','/out:'+setupExe,'/r:System.IO.Compression.dll','/r:System.IO.Compression.FileSystem.dll','/r:System.Web.Extensions.dll','/r:System.Windows.Forms.dll','/resource:'+zip+',program.zip','/resource:'+hashFile+',program.sha256',path.join(__dirname,'Setup.cs')],{windowsHide:true,encoding:'utf8'});if(compiled.status!==0)throw Error(compiled.stdout+compiled.stderr);
 const result={schema_version:1,...build,program:app,product,zip,setup:setupExe,program_sha256:sha(zip),setup_sha256:sha(setupExe),program_bytes:fs.statSync(zip).size,setup_bytes:fs.statSync(setupExe).size,files:rows,public_deployment:false,python_bundled:false,models_bundled:false,updates_enabled:true,update_policy:'manual',automatic_updates:false,source_sdk_reused:false,asar_integrity_verified:true};fs.writeFileSync(path.join(directory,'BUILD.json'),JSON.stringify(result,null,2));return result;
}
module.exports={pack,inventory,sha};if(require.main===module)pack().then(row=>console.log(JSON.stringify({program:row.program,setup:row.setup,bytes:row.setup_bytes,sha256:row.setup_sha256}))).catch(e=>{console.error(e);process.exitCode=1});
