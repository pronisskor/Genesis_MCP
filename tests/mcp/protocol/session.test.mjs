import test from 'node:test';
import assert from 'node:assert/strict';
import {McpSession} from '../../../mcp/service/mcp-session.mjs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root=fileURLToPath(new URL('../../../',import.meta.url));
const configuration={installationRoot:root,dataRoot:path.join(root,'build/mcp-capability-audit/session-unit')};
const accepted=()=>new Response(JSON.stringify({ok:true,data:{accepted:true}}),{status:200});
function fixture(fetchImpl){
 let connects=0,releases=0;
 const connect=async()=>({baseUrl:'http://127.0.0.1:1',token:'fixture',validate:async()=>{},release:async()=>{releases++}});
 const session=new McpSession(configuration,{grantId:'fixture',grantToken:'fixture',connect:async(...args)=>{connects++;return connect(...args)},fetchImpl});
 return {session,get connects(){return connects},get releases(){return releases}};
}
test('ambiguous writes are never automatically resubmitted',async()=>{
 let calls=0;const h=fixture(async()=>{calls++;throw new TypeError('connection reset after delivery')});
 await assert.rejects(h.session.call('genesis_submit',{}, {mutating:true}),{code:'REQUEST_INTERRUPTED'});
 assert.equal(calls,1);assert.equal(h.connects,1);assert.equal(h.releases,1);await h.session.close();
});
test('read calls reconnect once after a network failure',async()=>{
 let calls=0;const h=fixture(async()=>{if(++calls===1)throw new TypeError('connection reset');return accepted()});
 assert((await h.session.call('genesis_status',{})).body.ok);assert.equal(calls,2);assert.equal(h.connects,2);await h.session.close();
});
test('rejected expired-session writes can retry unchanged before admission',async()=>{
 const seen=[];const h=fixture(async(url,options)=>{seen.push(options.body);return seen.length===1?new Response(JSON.stringify({error:{code:'SESSION_REQUIRED'}}),{status:401}):accepted()});
 const result=await h.session.call('genesis_submit',{request_key:'same-key'},{mutating:true});
 assert(result.body.ok);assert.equal(seen.length,2);assert.equal(seen[0],seen[1]);await h.session.close();
});
test('concurrent calls share one acquisition and close only releases its lease',async()=>{
 const h=fixture(async()=>accepted());await Promise.all(Array.from({length:8},()=>h.session.call('genesis_status',{})));
 assert.equal(h.connects,1);await h.session.close();assert.equal(h.releases,1);await assert.rejects(h.session.open(),{code:'MCP_SESSION_CLOSED'});
});
test('cancelled protocol waits neither retry nor cancel an admitted app job',async()=>{
 let calls=0;const controller=new AbortController();const h=fixture(async()=>{calls++;controller.abort();throw controller.signal.reason});
 await assert.rejects(h.session.call('genesis_submit',{}, {signal:controller.signal,mutating:true}));assert.equal(calls,1);assert.equal(h.releases,0);await h.session.close();
});
test('closing during acquisition releases the acquired lease',async()=>{
 let finish,released=0;const connected=new Promise(resolve=>{finish=resolve});
 const session=new McpSession(configuration,{connect:()=>connected,fetchImpl:async()=>accepted()});
 const opened=session.open();const closed=session.close();finish({release:async()=>{released++}});
 await assert.rejects(opened,{code:'MCP_SESSION_CLOSED'});await closed;assert.equal(released,1);
});
