const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),assert=require('node:assert/strict');
const {ROOT}=require('./toolchain.cjs');
const folder=path.join(ROOT,'scripts/mcp/inspector-toolchain');
fs.mkdirSync(folder,{recursive:true});
fs.writeFileSync(path.join(folder,'package.json'),JSON.stringify({private:true,dependencies:{'@modelcontextprotocol/inspector':'2.19.0'}},null,2));
const run=cp.spawnSync(require('./node-runtime.cjs').selected().executable,[path.join(ROOT,'build/mcp-tooling/pnpm-10.30.3/package/bin/pnpm.cjs'),'install','--ignore-scripts','--store-dir',path.join(ROOT,'build/pnpm-store')],{cwd:folder,stdio:'inherit',windowsHide:true});
assert.equal(run.status,0,'Pinned Inspector installation failed');
