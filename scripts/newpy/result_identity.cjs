// H3 queue context and saved playback duration only; preserve all execution paths.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict'),ts=require('typescript');
const ROOT=path.resolve(__dirname,'../..'),hash=value=>crypto.createHash('sha256').update(value).digest('hex');
function nodes(root,test){const out=[];function visit(n){if(test(n))out.push(n);ts.forEachChild(n,visit)}visit(root);return out}
function one(values,label){assert.equal(values.length,1,label);return values[0]}
const named=(obj,key)=>obj.properties.find(p=>p.name?.text===key);
function alias(fn,key){return one(fn.parameters[0].name.elements.filter(e=>(e.propertyName?.text??e.name.text)===key),key).name.getText()}
async function prepare(root){
 const dist=path.join(root,'dist'),marker=path.join(dist,'result-identity-patch.json');let html=fs.readFileSync(path.join(dist,'index.html'),'utf8');
 const name=html.match(/src="([^"]*\/assets\/index-[^"]+\.js)"/)?.[1];assert(name);const entry=path.join(dist,name.replace(/^[./]+/,'')),source=fs.readFileSync(entry,'utf8');
 if(fs.existsSync(marker)){const proof=JSON.parse(fs.readFileSync(marker));assert.equal(hash(source),proof.patched_sha256);assert.equal(hash(fs.readFileSync(path.join(dist,'assets/h3-result-identity.css'))),proof.css_sha256);return proof}
 const tree=ts.createSourceFile('sdk.js',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
 const composer=one(nodes(tree,n=>ts.isFunctionDeclaration(n)&&n.parameters[0]&&ts.isObjectBindingPattern(n.parameters[0].name)&&['initialVideo','initialKind','item','onSave'].every(key=>n.parameters[0].name.elements.some(e=>(e.propertyName?.text??e.name.text)===key))),'QueueComposer');
 const item=alias(composer,'item'),save=alias(composer,'onSave');
 const edit=one(nodes(composer,n=>ts.isVariableDeclaration(n)&&ts.isArrayBindingPattern(n.name)&&n.initializer&&ts.isCallExpression(n.initializer)&&n.initializer.arguments[0]?.getText()===item+'?.id'),'edit id');
 const react=edit.initializer.expression.expression.getText(),editId=edit.name.elements[0].getText();
 const video=one(nodes(composer,n=>ts.isCallExpression(n)&&n.arguments[1]&&ts.isObjectLiteralExpression(n.arguments[1])&&named(n.arguments[1],'idPrefix')?.initializer.text==='queue-'&&named(n.arguments[1],'draftCache')),'video composer');
 assert(ts.isArrayLiteralExpression(video.parent));
 const videoState=named(video.arguments[1],'value').initializer.getText(),jsx=video.expression.getText();
 const onSave=one(nodes(composer,n=>ts.isCallExpression(n)&&n.expression.getText()===save&&n.arguments.length===2&&n.arguments[1].getText()===editId),'save request');
 const mount=one(nodes(tree,n=>ts.isCallExpression(n)&&n.arguments[0]?.getText()===composer.name.text&&n.arguments[1]&&ts.isObjectLiteralExpression(n.arguments[1])),'queue mount');
 const queueMounts=nodes(tree,n=>ts.isCallExpression(n)&&n.arguments[1]&&ts.isObjectLiteralExpression(n.arguments[1])&&named(n.arguments[1],'onEdit')&&named(n.arguments[1],'value'));
 const queueValue=one([...new Set(queueMounts.map(n=>named(n.arguments[1],'value').initializer.getText()))],'queue value');
 const details=one(nodes(tree,n=>ts.isObjectLiteralExpression(n)&&named(n,'className')?.initializer.text==='result-details'),'result details');
 const children=named(details,'children').initializer;assert(ts.isArrayLiteralExpression(children));
 const filename=one(children.elements.filter(n=>ts.isCallExpression(n)&&n.arguments[1]&&ts.isObjectLiteralExpression(n.arguments[1])&&named(n.arguments[1],'className')?.initializer.text==='result-name'),'filename');
 let card=details.parent;while(card&&!ts.isFunctionDeclaration(card))card=card.parent;assert(card);
 const result=alias(card,'result');
 const mediaCall=one(nodes(card,n=>ts.isCallExpression(n)&&n.arguments[0]?.getText().includes('__mgH3VideoType')&&n.arguments[1]&&ts.isObjectLiteralExpression(n.arguments[1])),'existing deferred video');
 const media=named(mediaCall.arguments[1],'ref').initializer.getText();
 const built=await require('esbuild').build({entryPoints:[path.join(ROOT,'frontend/lib/h3-result-identity.ts')],bundle:true,minify:true,format:'iife',globalName:'MGResultIdentity',target:'chrome144',write:false,logLevel:'silent'});
 const factory=built.outputFiles[0].text+'\nlet __mgQueueIdentity,__mgPlayback;function __mgQueueIdentityType(R){return __mgQueueIdentity??=MGResultIdentity.createH3QueueIdentity(R)}function __mgPlaybackType(R){return __mgPlayback??=MGResultIdentity.createH3PlaybackDuration(R)}\n';
 const params=composer.parameters[0].name;
 const edits=[
  {start:0,end:0,text:factory},
  {start:params.end-1,end:params.end-1,text:',queueItems:__mgQueueItems=[]'},
  {start:mount.arguments[1].end-1,end:mount.arguments[1].end-1,text:`,queueItems:${queueValue}?.items??[]`},
  {start:video.getStart(),end:video.getStart(),text:`${jsx}(__mgQueueIdentityType(${react}),{item:${item},editId:${editId},items:__mgQueueItems,modelId:${videoState}.model_id,korean:document.documentElement.lang!=="en"}),`},
  {start:onSave.arguments[0].getStart(),end:onSave.arguments[0].end,text:`MGResultIdentity.preserveQueueTitle(${onSave.arguments[0].getText()},${item},${editId},__mgQueueItems)`},
  {start:filename.end,end:filename.end,text:`,(${result}.media_type.startsWith("video/")&&${result}.metadata?.model_id==="minimax-h3"?${filename.expression.getText()}(__mgPlaybackType(${react}),{metadata:${result}.metadata,media:${media},korean:document.documentElement.lang!=="en"}):null)`}
 ].sort((a,b)=>a.start-b.start);
 for(let i=1;i<edits.length;i++)assert(edits[i-1].end<=edits[i].start);
 let patched=source;for(const e of [...edits].reverse())patched=patched.slice(0,e.start)+e.text+patched.slice(e.end);
 assert.equal(ts.createSourceFile('sdk.js',patched,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS).parseDiagnostics.length,0);
 const css=fs.readFileSync(path.join(ROOT,'frontend/components/h3-result-identity.css'));fs.writeFileSync(entry,patched);fs.writeFileSync(path.join(dist,'assets/h3-result-identity.css'),css);
 html=html.replace('</head>','<link data-h3-result-identity rel="stylesheet" href="./assets/h3-result-identity.css"></head>');fs.writeFileSync(path.join(dist,'index.html'),html);
 const proof={schema:1,h3_only:true,non_target_bytes_preserved:true,original_sha256:hash(source),patched_sha256:hash(patched),css_sha256:hash(css),entry:path.basename(entry),edits:edits.map(e=>({...e,original:source.slice(e.start,e.end)}))};fs.writeFileSync(marker,JSON.stringify(proof,null,2));return proof;
}
module.exports={prepare};
