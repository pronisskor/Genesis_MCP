const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process');
const ROOT=path.resolve(__dirname,'../..'),profile=path.join(ROOT,'build/mcp-tooling/hf-profile');
for(const p of ['config','roaming','local'])fs.mkdirSync(path.join(profile,p),{recursive:true});
const env={...process.env,HOME:profile,USERPROFILE:profile,APPDATA:path.join(profile,'roaming'),LOCALAPPDATA:path.join(profile,'local'),HYPERFRAMES_CONFIG_DIR:path.join(profile,'config'),HYPERFRAMES_NO_ORPHAN_CLEANUP:'1',HYPERFRAMES_NO_TELEMETRY:'1',DO_NOT_TRACK:'1',HYPERFRAMES_PREVIEW_HOST:'127.0.0.1'};
const r=cp.spawnSync(path.join(ROOT,'build/mcp-tooling/node-v24.24.0-win-x64/node.exe'),[path.join(ROOT,'mcp/toolchains/hyperframes/node_modules/hyperframes/bin/hyperframes.mjs'),...process.argv.slice(2)],{cwd:ROOT,env,stdio:'inherit',windowsHide:true});
if(r.error)throw r.error;process.exitCode=r.status??1;
