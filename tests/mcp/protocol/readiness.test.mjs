import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {ServiceBroker} from '../../../mcp/service/broker.mjs';
import {publicError} from '../../../mcp/security.mjs';

const root=fileURLToPath(new URL('../../../',import.meta.url));
test('cold-start, failed startup and missing Python are distinct actionable states',async()=>{
 const parent=path.join(root,'build/mcp-capability-audit');fs.mkdirSync(parent,{recursive:true});const data=fs.mkdtempSync(path.join(parent,'readiness-'));
 const backend={connection:null,starting:null,configured:()=>true};
 try{
  const broker=new ServiceBroker({installationRoot:root,dataRoot:data,packaged:false},{backend});
  await assert.rejects(broker.dispatch('genesis_projects',{action:'list'},{}),{code:'BACKEND_STARTING'});
  assert.equal(publicError({code:'BACKEND_STARTING'}).error.retryable,true);
  broker.backendStartFailed=true;
  await assert.rejects(broker.dispatch('genesis_projects',{action:'list'},{}),{code:'BACKEND_START_FAILED'});
  broker.backendStartFailed=false;backend.configured=()=>false;
  await assert.rejects(broker.dispatch('genesis_projects',{action:'list'},{}),{code:'NEEDS_SETUP'});
  const status=await broker.dispatch('genesis_status',{},null);
  assert.equal(status.setup_required,true);
  assert.equal(status.features.image.ready,false);
  assert.equal(status.features.image.setup.available,true);
  assert(status.features.image.setup.download_bytes>0);
  assert.equal(status.features.upscale.setup.available,false);
  assert.equal(status.features.cut.setup.available,false);
  assert.equal(status.features.editing.setup.feature,'hyperframes');
 }finally{assert.equal(path.dirname(data),path.resolve(parent));fs.rmSync(data,{recursive:true,force:true})}
});
