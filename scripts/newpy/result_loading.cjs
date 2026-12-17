// Patch only H3 result presentation in the preserved SDK. No generation code.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const ts=require('typescript');
const ROOT=path.resolve(__dirname,'../..');
const hash=value=>crypto.createHash('sha256').update(value).digest('hex');
const named=(node,key)=>node.properties.find(p=>p.name&&(ts.isIdentifier(p.name)||ts.isStringLiteral(p.name))&&p.name.text===key);
function nodes(root,predicate){const found=[];function visit(n){if(predicate(n))found.push(n);ts.forEachChild(n,visit)}visit(root);return found}
function owner(node){while(node&&!ts.isFunctionDeclaration(node))node=node.parent;assert(node,'Expected SDK component function');return node}
function alias(fn,key){const param=fn.parameters[0].name;assert(ts.isObjectBindingPattern(param));const binding=param.elements.find(x=>(x.propertyName?.text||x.name.text)===key);assert(binding,key);return binding.name.getText()}
function patchText(source,factory){
 const tree=ts.createSourceFile('renderer.js',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
 const cards=nodes(tree,n=>ts.isObjectLiteralExpression(n)&&named(n,'className')?.initializer?.getText().includes('`result-card '));assert.equal(cards.length,1,'Expected one result card');
 const card=owner(cards[0]),result=alias(card,'result'),selected=alias(card,'selectedSourceId');
 const isH3=`${result}.metadata?.model_id==="minimax-h3"`;
 const initial=nodes(card,n=>ts.isCallExpression(n)&&ts.isPropertyAccessExpression(n.expression)&&n.expression.name.text==='useState'&&n.arguments.length===1&&n.arguments[0].kind===ts.SyntaxKind.NullKeyword);assert.equal(initial.length,1,'Expected one dimensions state');
 const react=initial[0].expression.expression.getText();
 const languages=nodes(card,n=>ts.isConditionalExpression(n)&&ts.isStringLiteral(n.whenTrue)&&n.whenTrue.text==='ko-KR');assert.equal(languages.length,1);
 const korean=languages[0].condition.getText();
 const videos=nodes(card,n=>ts.isCallExpression(n)&&n.arguments.length>=2&&ts.isStringLiteral(n.arguments[0])&&n.arguments[0].text==='video');assert.equal(videos.length,1);
 const video=videos[0],props=video.arguments[1];assert(ts.isObjectLiteralExpression(props));
 const src=named(props,'src').initializer.getText(),jsx=video.expression.getText();
 const additions=`,selected:${selected}===${result}.id,playLabel:(${korean})?"영상 재생":"Play video",poster:(${src}).replace("/file?","/thumbnail?")+"&v="+encodeURIComponent(${result}.sha256)`;
 const deferred=`${jsx}(__mgH3VideoType(${react}),${props.getText().slice(0,-1)}${additions}})`;
 const resolutions=nodes(card,n=>ts.isConditionalExpression(n)&&ts.isTemplateExpression(n.whenTrue)&&n.whenTrue.templateSpans.some(s=>s.literal.text.includes(' × ')));assert.equal(resolutions.length,1,'Expected resolution label');
 const galleries=nodes(tree,n=>ts.isObjectLiteralExpression(n)&&named(n,'className')?.initializer?.text==='result-gallery');assert.equal(galleries.length,1);
 const gallery=galleries[0],fn=owner(gallery),bindings=fn.parameters[0].name;assert(ts.isObjectBindingPattern(bindings));
 const rest=bindings.elements.find(x=>x.dotDotDotToken)?.name.getText();assert(rest,'Expected gallery actions');
 const map=named(gallery,'children').initializer;assert(ts.isCallExpression(map)&&ts.isPropertyAccessExpression(map.expression)&&map.expression.name.text==='map');
 const call=gallery.parent;assert(ts.isCallExpression(call));
 const newGallery=`${call.expression.getText()}(__mgH3GalleryType(${react}),{items:${map.expression.expression.getText()},render:${map.arguments[0].getText()},selectedId:${rest}.selectedSourceId,moreLabel:(${korean})?"더 보기":"Show more"},${rest}.projectId)`;
 const edits=[
  {start:initial[0].arguments[0].getStart(),end:initial[0].arguments[0].end,text:`()=>MGResultLoading.savedResultDimensions(${result})`},
  {start:video.getStart(),end:video.end,text:`(${isH3}?${deferred}:${video.getText()})`},
  {start:resolutions[0].whenFalse.getStart(),end:resolutions[0].whenFalse.end,text:`(${isH3}?"—":${resolutions[0].whenFalse.getText()})`},
  {start:call.getStart(),end:call.end,text:newGallery},
 ].sort((a,b)=>a.start-b.start);
 for(let i=1;i<edits.length;i++)assert(edits[i-1].end<=edits[i].start,'Overlapping SDK edits');
 let patched=source;
 for(const edit of [...edits].reverse())patched=patched.slice(0,edit.start)+edit.text+patched.slice(edit.end);
 // Check that every byte outside the four identified presentation expressions survives.
 let reconstructed='',previous=0;
 for(const edit of edits){reconstructed+=source.slice(previous,edit.start)+edit.text;previous=edit.end}
 reconstructed+=source.slice(previous);assert.equal(patched,reconstructed);
 const injected=factory+'\nlet __mgH3Video,__mgH3Gallery;function __mgH3VideoType(R){return __mgH3Video??=MGResultLoading.createDeferredResultVideo(R)}function __mgH3GalleryType(R){return __mgH3Gallery??=MGResultLoading.createPagedResultGallery(R)}\n';
 // Keep import statements legal: declarations before imports are permitted in ES modules.
 return {text:injected+patched,proof:{schema:1,original_sha256:hash(source),non_target_bytes_preserved:true,edits:edits.map(e=>({start:e.start,end:e.end,original:source.slice(e.start,e.end),replacement:e.text})),injection_bytes:Buffer.byteLength(injected)}};
}
async function prepare(root){
 const dist=path.join(root,'dist'),marker=path.join(dist,'result-media-loading.json');
 if(fs.existsSync(marker))return JSON.parse(fs.readFileSync(marker));
 const htmlFile=path.join(dist,'index.html');let html=fs.readFileSync(htmlFile,'utf8');
 const entries=[...html.matchAll(/src="([^"]*\/assets\/index-[^"]+\.js)"/g)];assert.equal(entries.length,1);
 const entry=path.join(dist,entries[0][1].replace(/^[./]+/,'')),source=fs.readFileSync(entry,'utf8');
 const built=await require('esbuild').build({entryPoints:[path.join(ROOT,'frontend/lib/deferred-result-video.ts')],bundle:true,minify:true,format:'iife',globalName:'MGResultLoading',target:'chrome144',write:false,logLevel:'silent'});
 const result=patchText(source,built.outputFiles[0].text);
 fs.writeFileSync(entry,result.text);
 fs.copyFileSync(path.join(ROOT,'frontend/components/result-media-loading.css'),path.join(dist,'assets/result-media-loading.css'));
 html=html.replace('</head>','<link data-result-media-loading rel="stylesheet" href="./assets/result-media-loading.css"></head>');fs.writeFileSync(htmlFile,html);
 const proof={...result.proof,patched_sha256:hash(result.text),page_size:24,initial_mp4_preload:false,entry:path.basename(entry)};
 fs.writeFileSync(marker,JSON.stringify(proof,null,2));return proof;
}
function patchBackend(file){
 let text=fs.readFileSync(file,'utf8');if(text.includes('app.include_router(h3_result_preview_router)'))return;
 assert.equal(text.split('    return app').length,2,'Expected one create_app return');
 text=text.replace('    return app','    from genesis.api.routes_h3_result_preview import router as h3_result_preview_router\n    app.include_router(h3_result_preview_router)\n    return app');fs.writeFileSync(file,text);
}
module.exports={prepare,patchText,patchBackend};
