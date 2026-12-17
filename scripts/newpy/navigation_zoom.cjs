// Patch verified 0.2.5 presentation/navigation only. Preserve engine and other SDK bytes.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict'),ts=require('typescript');
const ROOT=path.resolve(__dirname,'../..'),hash=value=>crypto.createHash('sha256').update(value).digest('hex');
function nodes(root,test){const out=[];function visit(n){if(test(n))out.push(n);ts.forEachChild(n,visit)}visit(root);return out}
function one(values,label){assert.equal(values.length,1,label);return values[0]}
async function prepare(root){
 const dist=path.join(root,'dist'),marker=path.join(dist,'navigation-zoom-patch.json');
 const html=fs.readFileSync(path.join(dist,'index.html'),'utf8'),name=html.match(/src="([^"]*\/assets\/index-[^"]+\.js)"/)?.[1];assert(name);
 const file=path.join(dist,name.replace(/^[./]+/,'')),source=fs.readFileSync(file,'utf8');
 if(fs.existsSync(marker)){const proof=JSON.parse(fs.readFileSync(marker));assert(hash(source)===proof.patched_sha256||require('./renderer_chain.cjs').verifies(root,proof.patched_sha256));assert.equal(hash(fs.readFileSync(path.join(dist,'assets/result-media-loading.css'))),proof.css_sha256);return proof}
 const tree=ts.createSourceFile('sdk.js',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS),app=one(nodes(tree,n=>ts.isFunctionDeclaration(n)&&n.name?.text==='nv'),'0.2.5 App');
 const helper=one(tree.statements.filter(n=>ts.isVariableStatement(n)&&n.declarationList.declarations.some(d=>d.name.getText()==='MGResultLoading')),'H3 helper');
 const built=await require('esbuild').build({entryPoints:[path.join(ROOT,'frontend/lib/deferred-result-video.ts')],bundle:true,minify:true,format:'iife',globalName:'MGResultLoading',target:'chrome144',write:false,logLevel:'silent'});
 const edits=[{start:helper.getStart(),end:helper.end,text:built.outputFiles[0].text.trim()}];
 const edit=(node,text)=>edits.push({start:node.getStart(),end:node.end,text});
 const fn=name=>one(app.body.statements.filter(n=>ts.isFunctionDeclaration(n)&&n.name?.text===name),name);
 const save=one(nodes(app,n=>ts.isVariableDeclaration(n)&&n.name.getText()==='Nr'),'save callback');assert(save.initializer.getText().includes('draft/image'));assert(save.initializer.getText().includes('Wf(L)'));
 edits.push({start:save.parent.parent.getStart(),end:save.parent.parent.getStart(),text:'const __mgProjectNavigator=MGResultLoading.getProjectNavigator();__mgProjectNavigator.configure(te,fresh=>_(current=>current?.id===fresh.id?fresh:current));__mgProjectNavigator.observe(x,{video:M,image:L,upscale:Y,cut:re});'});
 edit(save.initializer,'d.useCallback(async()=>{if(Pt.current)throw new Ce("사진을 가져온 뒤 다시 진행해 주세요.");if(!x||!M||!L||C.current!==x.id||W.current.has(x.id))return;const id=x.id;await __mgProjectNavigator.save(id,{video:M,...Wf(L)?{image:L}:{},...re?.source_id?{cut:re}:{},...Y&&Rp(Y)?{upscale:Y}:{}},(kind,value)=>kind==="video"?cr(value):te(`/projects/${id}/draft/${kind}`,value,"PUT"),()=>W.current.has(id))},[x?.id,M,L,Y,re,cr])');
 assert(fn('ts').getText().includes('S(ei(ae,ct))'));
 edit(fn('ts'),'async function ts(N,V=true,X){try{await __mgProjectNavigator.open(N,{persist:V,save:Nr,source:()=>C.current??null,expectedSource:X,normalize:fresh=>({video:ei(fresh,ct),image:ti(fresh),upscale:{...Qi(fresh.id),...fresh.requests.upscale},cut:{...Ki(fresh.id),...fresh.requests.cut}}),apply:(fresh,drafts)=>{C.current=fresh.id;_(fresh);S(drafts.video);B(drafts.image);xe(drafts.upscale);T(drafts.cut);je("");pt.setError("")},error:error=>je(ye(error))})}catch(error){je(ye(error))}}');
 edit(fn('Ns'),'async function Ns(N){if((C.current??null)!==N)return;const V=await __mgProjectNavigator.list(te);if(!es(V,N)||!N)return;try{const X=await __mgProjectNavigator.load(N,te);if(C.current===N)return X}catch(X){if(C.current!==N||X.name==="AbortError")return;const latest=await __mgProjectNavigator.list(te);if(!es(latest,N))return;throw X}}');
 edit(fn('Zn'),'async function Zn(N=true){const V=C.current??null;try{if(N)void Nr().catch(error=>je(ye(error)));if(pi(V))w(await __mgProjectNavigator.list(te))}catch(error){je(ye(error))}}');
 const clear=fn('pi'),clearText=clear.getText();assert(clearText.includes('(C.current??null)!==N?!1:('));edit(clear,clearText.replace('?!1:(','?!1:(__mgProjectNavigator.leave(),'));
 const del=fn('Ao'),delText=del.getText();assert(delText.includes('"DELETE"),pi(N.id)'));edit(del,delText.replace('"DELETE"),pi(N.id)','"DELETE"),W.current.add(N.id),__mgProjectNavigator.remove(N.id),pi(N.id)'));
 const effect=one(nodes(app,n=>ts.isCallExpression(n)&&n.expression.getText()==='d.useEffect'&&n.arguments[0]?.getText().includes('/upscale/media')),'automatic media scan');
 assert(effect.getText().includes('if(!h||!x)'));edit(effect,effect.getText().replace('if(!h||!x)','if(!h||!x||(M?.model_id==="minimax-h3"&&q!=="upscale"))').replace('[h,x?.id,x?.results.length,x?.inputs.length]','[h,x?.id,x?.results.length,x?.inputs.length,q,M?.model_id]'));
 const gallery=one(nodes(tree,n=>ts.isCallExpression(n)&&n.arguments[0]?.getText().startsWith('__mgH3GalleryType(')),'H3 gallery');
 const props=gallery.arguments[1];edit(props,props.getText().replace('{items:','{projectId:'+gallery.arguments[2].getText()+',items:'));
 for(const call of nodes(app,n=>ts.isCallExpression(n)&&n.expression.getText()==='te'&&n.arguments.length===1&&ts.isStringLiteral(n.arguments[0])&&n.arguments[0].text==='/projects')){
  if(!edits.some(e=>e.start<=call.getStart()&&call.end<=e.end))edit(call,'__mgProjectNavigator.list(te)');
 }
 edits.sort((a,b)=>a.start-b.start);for(let i=1;i<edits.length;i++)assert(edits[i-1].end<=edits[i].start,'Overlapping navigation edits');
 let patched=source;for(const e of [...edits].reverse())patched=patched.slice(0,e.start)+e.text+patched.slice(e.end);
 fs.writeFileSync(file,patched);const css=fs.readFileSync(path.join(ROOT,'frontend/components/result-media-loading.css'));fs.writeFileSync(path.join(dist,'assets/result-media-loading.css'),css);
 const proof={schema:1,h3_only:true,non_target_bytes_preserved:true,original_sha256:hash(source),patched_sha256:hash(patched),css_sha256:hash(css),entry:path.basename(file),edits:edits.map(e=>({...e,original:source.slice(e.start,e.end)}))};
 fs.writeFileSync(marker,JSON.stringify(proof,null,2));return proof;
}
module.exports={prepare};
