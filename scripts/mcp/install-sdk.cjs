// Development dependencies only; never part of an end-user first launch.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),cp=require('node:child_process');
const {ROOT}=require('./toolchain.cjs');
async function main(){
 const folder=path.join(ROOT,'build/mcp-tooling/pnpm-10.30.3');fs.mkdirSync(folder,{recursive:true});
 const response=await fetch('https://registry.npmjs.org/pnpm/10.30.3');if(!response.ok)throw Error('Official pnpm metadata unavailable');const metadata=await response.json();
 const data=Buffer.from(await(await fetch(metadata.dist.tarball)).arrayBuffer());
 if('sha512-'+crypto.createHash('sha512').update(data).digest('base64')!==metadata.dist.integrity)throw Error('pnpm integrity mismatch');
 const archive=path.join(folder,'package.tgz');fs.writeFileSync(archive,data);
 cp.execFileSync('tar.exe',['-xzf',archive,'-C',folder],{windowsHide:true,stdio:'pipe'});
 const run=cp.spawnSync(process.execPath,[path.join(folder,'package/bin/pnpm.cjs'),'install','--ignore-scripts','--store-dir',path.join(ROOT,'build/pnpm-store')],{cwd:ROOT,stdio:'inherit',windowsHide:true});
 if(run.error)throw run.error;process.exitCode=run.status??1;
}
main().catch(()=>{console.error('Pinned development dependency installation failed.');process.exitCode=1;});
