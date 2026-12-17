const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),vm=require('node:vm');
module.exports=async function({ROOT,out}){
 const {toolchain}=require('../../../scripts/mcp/toolchain.cjs'),esbuild=toolchain().require('esbuild');
 const result=await esbuild.build({entryPoints:[path.join(ROOT,'frontend/lib/h3-project-navigation.ts')],bundle:true,format:'cjs',platform:'node',write:false,logLevel:'silent'});
 const memory=new Map(),module={exports:{}};vm.runInNewContext(result.outputFiles[0].text,{module,exports:module.exports,AbortController,DOMException,localStorage:{getItem:k=>memory.get(k),setItem:(k,v)=>memory.set(k,v),removeItem:k=>memory.delete(k)},Map,Promise,JSON,Set});
 const nav=new module.exports.H3ProjectNavigation(),project=id=>({id,name:id,inputs:[],results:[],requests:{}}),a=project('A'),b=project('B');let release,shown=[],requests=[];
 const request=async(route,_body,_method,signal)=>{requests.push(route);if(route.includes('/A/'))await new Promise(r=>release=r);return {...(route.includes('/A/')?a:b),results:Array.from({length:24},(_,n)=>({id:String(n),media_type:'video/mp4',metadata:{model_id:'minimax-h3'}})),h3_results_total:10000};};
 const open=view=>nav.open(view,{persist:true,save:()=>new Promise(()=>{}),normalize:()=>({}),apply:v=>shown.push(v.id),error:e=>{throw e},source:()=>null});nav.configure(request);
 const pending=open(a);await Promise.resolve();const start=Date.now();await open(b);assert.equal(shown.at(-1),'B');assert(Date.now()-start<500);release();await pending;assert.equal(shown.at(-1),'B');
 const cached=nav.select(b).view;assert.equal(cached.results.length,24);assert.equal(cached.h3_results_total,10000);assert(requests.every(r=>r.includes('limit=24')));
 const progress=await esbuild.build({entryPoints:[path.join(ROOT,'frontend/lib/h3-generation-progress.ts')],bundle:true,format:'cjs',platform:'node',write:false,logLevel:'silent'}),m={exports:{}};vm.runInNewContext(progress.outputFiles[0].text,{module:m,exports:m.exports,Set,Math,Number});const panel=new m.exports.H3ProgressPresentation();
 const q={project_id:'A',queue_run_id:'batch',state:'running',items:[{kind:'video',state:'completed',request:{model_id:'minimax-h3'}},{kind:'video',state:'pending',request:{model_id:'minimax-h3'}}],current_job:null};
 for(let i=0;i<30;i++){const view=panel.observe({projectId:'A',job:null,active:true,queue:q});assert(view.active&&view.waiting);assert.equal(view.phase,'next');}
 q.state='completed';q.items[1].state='completed';assert.equal(panel.observe({projectId:'A',job:null,active:false,queue:q}).phase,'batch_completed');
 fs.writeFileSync(path.join(out,'navigation-progress-result.json'),JSON.stringify({latest_selection_priority:true,pending_save_nonblocking:true,cached_page_size:24,total_metadata:10000,progress_gap_observations:30}));
 return {production_navigation_components_cpu:true,latest_selection_priority:true,bounded_page_cache:true,progress_continuous_between_jobs:true};
};
