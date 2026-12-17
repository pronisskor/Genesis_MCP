const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),assert=require('node:assert/strict');
const {ROOT,toolchain}=require('./toolchain.cjs');
async function buildDesktop({check=true,prepare=true}={}){
 const tools=toolchain(),esbuild=tools.require('esbuild'),out=path.join(ROOT,'build/desktop');
 fs.mkdirSync(out,{recursive:true});
 const inputs=fs.readdirSync(path.join(ROOT,'desktop')).filter(name=>name.endsWith('.ts')&&!name.endsWith('.test.ts')&&!name.endsWith('.d.ts')).map(name=>path.join(ROOT,'desktop',name));
 await esbuild.build({entryPoints:inputs,outdir:out,platform:'node',format:'esm',target:'node22',bundle:false,logLevel:'silent'});
 fs.copyFileSync(path.join(ROOT,'desktop/entry.cjs'),path.join(out,'entry.cjs'));
 await esbuild.build({entryPoints:[path.join(ROOT,'desktop/preload.ts')],outfile:path.join(out,'preload.cjs'),platform:'node',format:'cjs',target:'node22',bundle:true,external:['electron'],logLevel:'silent'});
 if(prepare)await esbuild.build({entryPoints:[path.join(ROOT,'desktop/minigene-support.ts')],outfile:path.join(ROOT,'mcp/service/preparation.mjs'),platform:'node',format:'esm',target:'node22',bundle:true,logLevel:'silent'});
 if(check){
  const directory=path.join(ROOT,'build/mcp-typecheck');fs.mkdirSync(directory,{recursive:true});
  const posix=value=>value.replaceAll('\\','/');
  const config={compilerOptions:{target:'ES2022',module:'NodeNext',moduleResolution:'NodeNext',strict:true,esModuleInterop:true,skipLibCheck:true,noEmit:true,types:['node'],typeRoots:[posix(path.join(tools.root,'node_modules/@types'))],paths:{electron:[posix(tools.require.resolve('electron/electron.d.ts'))]}},include:[posix(path.join(ROOT,'desktop/**/*.ts'))],exclude:[posix(path.join(ROOT,'desktop/**/*.test.ts'))]};
  const file=path.join(directory,'desktop.json');fs.writeFileSync(file,JSON.stringify(config,null,2));
  const run=cp.spawnSync(process.execPath,[tools.require.resolve('typescript/bin/tsc'),'-p',file],{cwd:ROOT,stdio:'inherit',windowsHide:true});assert.equal(run.status,0,'Desktop type checking failed');
 }
 return {out,development_toolchain:tools.developmentFallback};
}
if(require.main===module)buildDesktop().then(result=>console.log(JSON.stringify({passed:true,...result}))).catch(error=>{console.error(error.message);process.exitCode=1;});
module.exports={buildDesktop};

