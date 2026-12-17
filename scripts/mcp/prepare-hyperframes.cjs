// Explicit, project-owned tool installation. Never touches sibling HyperFrames.
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process');
const ROOT=path.resolve(__dirname,'../..'),dir=path.join(ROOT,'mcp/toolchains/hyperframes');
const node=path.join(ROOT,'build/mcp-tooling/node-v24.24.0-win-x64/node.exe');
const pnpm=path.join(ROOT,'build/mcp-tooling/pnpm-10.30.3/package/bin/pnpm.cjs');
const result=cp.spawnSync(node,[pnpm,'install','--ignore-scripts','--store-dir',path.join(ROOT,'build/pnpm-store')],{cwd:dir,stdio:'inherit',windowsHide:true});
if(result.error)throw result.error;process.exitCode=result.status??1;
