const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url');
const {ROOT,toolchain}=require('./toolchain.cjs');
async function buildFrontend(){
 const tools=toolchain(),posix=value=>value.replaceAll('\\','/'),directory=path.join(ROOT,'build/mcp-typecheck');fs.mkdirSync(directory,{recursive:true});
 const config={extends:posix(path.join(ROOT,'tsconfig.json')),compilerOptions:{typeRoots:[posix(path.join(tools.root,'node_modules/@types'))],paths:{
  react:[posix(path.join(tools.root,'node_modules/@types/react/index.d.ts'))],
  'react/jsx-runtime':[posix(path.join(tools.root,'node_modules/@types/react/jsx-runtime.d.ts'))],
  'react/jsx-dev-runtime':[posix(path.join(tools.root,'node_modules/@types/react/jsx-dev-runtime.d.ts'))],
  'react-dom/client':[posix(path.join(tools.root,'node_modules/@types/react-dom/client.d.ts'))],
  'lucide-react':[posix(path.join(tools.root,'node_modules/lucide-react/dist/lucide-react.d.ts'))],
  vite:[posix(tools.require.resolve('vite/package.json').replace(/package\.json$/,'dist/node/index.d.ts'))],
  '@vitejs/plugin-react':[posix(tools.require.resolve('@vitejs/plugin-react').replace(/index\.(js|cjs)$/,'index.d.ts'))]
 }},include:[posix(path.join(ROOT,'frontend/**/*')),posix(path.join(ROOT,'vite.config.ts'))]};
 const file=path.join(directory,'frontend.json');fs.writeFileSync(file,JSON.stringify(config,null,2));
 const check=cp.spawnSync(process.execPath,[tools.require.resolve('typescript/bin/tsc'),'-p',file],{cwd:ROOT,stdio:'inherit',windowsHide:true});assert.equal(check.status,0,'Frontend type checking failed');
 const vite=await import(pathToFileURL(tools.require.resolve('vite')).href),plugin=await import(pathToFileURL(tools.require.resolve('@vitejs/plugin-react')).href);
 await vite.build({root:ROOT,configFile:false,plugins:[plugin.default()],base:'./',resolve:{alias:{react:path.join(tools.root,'node_modules/react'),'react-dom':path.join(tools.root,'node_modules/react-dom'),'lucide-react':path.join(tools.root,'node_modules/lucide-react')}},build:{outDir:path.join(ROOT,'dist'),emptyOutDir:true},logLevel:'warn'});
 return {frontend_typecheck_passed:true,frontend_build_passed:true,development_toolchain:tools.developmentFallback};
}
module.exports={buildFrontend};
if(require.main===module)buildFrontend().then(value=>console.log(JSON.stringify(value))).catch(error=>{console.error(error.stack);process.exitCode=1});
