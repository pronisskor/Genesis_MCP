// Focused browser diagnostic; the formal hyperframes gate still runs its entire suite.
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),crypto=require('node:crypto'),{ROOT}=require('./toolchain.cjs');
const runtime=path.resolve(ROOT,'../Genesis_newPY/build/installed-v020-final/app/resources/runtime'),identity=path.join(runtime,'generation-runtime.json');
const context={mode:'common',python_executable:path.join(runtime,'python.exe'),runtime_root:runtime,identity_path:identity,identity_sha256:crypto.createHash('sha256').update(fs.readFileSync(identity)).digest('hex')};
const command=name=>cp.execFileSync('powershell.exe',['-NoProfile','-Command',`(Get-Command ${name}).Source`],{encoding:'utf8',windowsHide:true}).trim();
const tools={version:'0.10.46',node:path.join(ROOT,'build/mcp-tooling/node-v24.24.0-win-x64/node.exe'),cli:path.join(ROOT,'mcp/toolchains/hyperframes/node_modules/hyperframes/bin/hyperframes.mjs'),browser:path.join(ROOT,'build/mcp-tooling/hf-profile/.cache/hyperframes/chrome/chrome-headless-shell/win64-158.0.8127.107/chrome-headless-shell-win64/chrome-headless-shell.exe'),ffmpeg:command('ffmpeg'),ffprobe:command('ffprobe')};
const out=path.join(ROOT,'build/mcp-tests/editing-ui-'+Date.now());fs.mkdirSync(out,{recursive:true});
require('../../tests/mcp/editing/ui.cjs')(context,tools,out).then(value=>console.log(JSON.stringify({...value,evidence:out}))).catch(error=>{console.error(error.stack);process.exitCode=1});
