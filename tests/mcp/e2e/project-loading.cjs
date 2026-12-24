const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=async function({ROOT,out}){
 const tools=require('../../../scripts/mcp/toolchain.cjs').toolchain(),file=path.join(out,'json-progress.cjs');
 await tools.require('esbuild').build({entryPoints:[path.join(ROOT,'frontend/lib/json-progress.ts')],outfile:file,bundle:true,format:'cjs',platform:'node',logLevel:'silent'});
 const {jsonWithProgress}=require(file),data={name:'한글 프로젝트',projects:[1,2,3]},bytes=new TextEncoder().encode(JSON.stringify(data)),values=[];let stream;
 const response=new Response(new ReadableStream({start(controller){stream=controller;controller.enqueue(bytes.slice(0,12))}}),{headers:{'Content-Length':String(bytes.length)}});
 const pending=jsonWithProgress(response,value=>values.push(value));await new Promise(r=>setTimeout(r,0));
 assert(values.some(v=>v>0&&v<1));assert(!values.includes(1),'Never show completion while still reading');
 stream.enqueue(bytes.slice(12,17));stream.enqueue(bytes.slice(17));stream.close();assert.deepEqual(await pending,data);assert.equal(values.at(-1),1);assert(values.every((v,i)=>!i||v>=values[i-1]));
 const failed=[];await assert.rejects(jsonWithProgress(new Response('{invalid',{headers:{'Content-Length':'8'}}),v=>failed.push(v)));assert(!failed.includes(1),'A JSON failure must not report completion');
 const unknown=[];assert.deepEqual(await jsonWithProgress(new Response(JSON.stringify(data)),v=>unknown.push(v)),data);assert.deepEqual(unknown,[0,1]);
 const navigation=await require('./navigation.cjs')({ROOT,out});
  const renderFile=path.join(out,'loading-ui.cjs');
  await tools.require('esbuild').build({stdin:{contents:"export {ProjectLoading} from './frontend/components/ProjectLoading'; export {Home} from './frontend/views/Home';",resolveDir:ROOT,loader:'tsx'},outfile:renderFile,bundle:true,format:'cjs',platform:'node',external:['react','react/jsx-runtime','react-dom'],logLevel:'silent'});
  const {ProjectLoading,Home}=require(renderFile),React=tools.require('react'),render=tools.require('react-dom/server').renderToStaticMarkup;
  const panel=render(React.createElement(ProjectLoading,{percent:45,name:'느린 프로젝트'}));assert(panel.includes('45%')&&panel.includes('value="45"')&&panel.includes('느린 프로젝트'));
  const home=render(React.createElement(Home,{projects:[],loading:true,onOpen(){},onNew(){},onDelete(){}}));assert(home.includes('목록을 불러오는 중'));assert(!home.includes('0개 프로젝트'));
  return {measured_response_progress:true,unicode_chunks_preserved:true,no_premature_completion:true,unknown_length_supported:true,loading_percent_and_bar_rendered:true,initial_empty_count_hidden:true,...navigation};
};
