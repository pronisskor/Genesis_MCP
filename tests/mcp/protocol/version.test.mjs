import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {appVersion} from '../../../mcp/service/version.mjs';

const root=fileURLToPath(new URL('../../../',import.meta.url));
test('source MCP advertises the current source package version',()=>{
 assert.equal(appVersion({installationRoot:root,packaged:false}),JSON.parse(fs.readFileSync(path.join(root,'package.json'),'utf8')).version);
});
test('packaged MCP uses only its own release descriptor',()=>{
 const parent=path.join(root,'build/mcp-capability-audit');fs.mkdirSync(parent,{recursive:true});const app=fs.mkdtempSync(path.join(parent,'version-'));
 try{
  fs.mkdirSync(path.join(app,'resources'));fs.writeFileSync(path.join(app,'resources/update-release.json'),JSON.stringify({product:'com.genesis.mcp',version:'9.8.7'}));
  fs.writeFileSync(path.join(app,'package.json'),JSON.stringify({version:'0.0.1'}));
  assert.equal(appVersion({installationRoot:app,resourcesRoot:path.join(app,'resources'),packaged:true}),'9.8.7');
  fs.writeFileSync(path.join(app,'resources/update-release.json'),JSON.stringify({product:'other',version:'9.8.7'}));
  assert.throws(()=>appVersion({installationRoot:app,packaged:true}));
 }finally{assert.equal(path.dirname(app),path.resolve(parent));fs.rmSync(app,{recursive:true,force:true})}
});
