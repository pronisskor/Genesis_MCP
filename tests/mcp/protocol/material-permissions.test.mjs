import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {GrantStore} from '../../../mcp/security.mjs';
import {layout} from '../../../mcp/service/layout.mjs';

const root=fileURLToPath(new URL('../../../',import.meta.url));
test('folder additions persist without changing the connection key or other rights',()=>{
 const parent=path.join(root,'build/mcp-capability-audit');fs.mkdirSync(parent,{recursive:true});const data=fs.mkdtempSync(path.join(parent,'folder-permission-'));
 try{
  const first=path.join(data,'first'),next=path.join(data,'next');fs.mkdirSync(first);fs.mkdirSync(next);
  const paths=layout(root,data),store=new GrantStore(paths),grant=store.create({name:'folder fixture',projects:[],project_scope:'all',rights:['read'],features:['image'],import_roots:[{id:'folder-2',path:first}]});
  const old=store.get(grant.id);const summary=store.allowImportFolder(grant.id,next);
  assert.deepEqual(summary.import_roots.map(row=>row.id),['folder-2','folder-1']);assert.deepEqual(summary.rights,old.rights);assert.deepEqual(summary.features,old.features);assert(!JSON.stringify(summary).includes(next));
  const reloaded=new GrantStore(paths);assert.equal(reloaded.authenticate(grant.id,grant.grant_token),grant.id);assert.equal(reloaded.get(grant.id).import_roots.length,2);
  assert.equal(reloaded.allowImportFolder(grant.id,next).import_roots.length,2);
  assert.throws(()=>reloaded.allowImportFolder(grant.id,'relative-folder'),{code:'INVALID_INPUT'});
  reloaded.revoke(grant.id);assert.throws(()=>reloaded.allowImportFolder(grant.id,next),{code:'PERMISSION_DENIED'});
  const full=reloaded.create({name:'full folder fixture',projects:[],rights:['read'],features:[],import_roots:Array.from({length:20},(_,number)=>({id:'existing-'+number,path:first}))});
  assert.throws(()=>reloaded.allowImportFolder(full.id,next),{code:'LIMIT_EXCEEDED'});assert.equal(reloaded.get(full.id).import_roots.length,20);
  reloaded.setEnabled(true);
  const roots=reloaded.authorize(full.id,'genesis_status',{}).import_roots;
  assert.equal(roots.length,21);assert.equal(roots.at(-1).path,path.join(data,'MCP','materials'));
 }finally{assert.equal(path.dirname(data),path.resolve(parent));fs.rmSync(data,{recursive:true,force:true})}
});
