// H3 photo-menu overlay for the preserved SDK. No backend/generation changes.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict'),ts=require('typescript');
const ROOT=path.resolve(__dirname,'../..'),hash=value=>crypto.createHash('sha256').update(value).digest('hex');
function nodes(root,test){const found=[];function visit(n){if(test(n))found.push(n);ts.forEachChild(n,visit)}visit(root);return found}
function one(items,label){assert.equal(items.length,1,label);return items[0]}
function owner(n){while(n&&!ts.isFunctionDeclaration(n))n=n.parent;assert(n);return n}
function alias(fn,key){return one(fn.parameters[0].name.elements.filter(p=>(p.propertyName?.text||p.name.text)===key),key).name.getText()}
const named=(object,name)=>object.properties.find(p=>p.name?.text===name);
function patchText(source,factory){
 const tree=ts.createSourceFile('sdk.js',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
 const bridge=one(nodes(tree,n=>ts.isCallExpression(n)&&n.expression.getText()==='window.genesis.referenceFileAction'),'H3 reference IPC call');
 const action=owner(bridge),component=owner(action.parent),project=alias(component,'project'),onError=alias(component,'onError');
 const selected=one(action.body.statements.filter(ts.isVariableStatement).flatMap(n=>[...n.declarationList.declarations]).filter(n=>ts.isIdentifier(n.initializer)),'selected photo');
 const menu=selected.initializer.getText();
 const pair=one(nodes(component,n=>ts.isVariableDeclaration(n)&&ts.isArrayBindingPattern(n.name)&&n.name.elements[0]?.getText()===menu),'menu state');
 const close=pair.name.elements[1].getText(),react=pair.initializer.expression.expression.getText();
 const [parameter]=action.parameters;assert(parameter);
 const body=`{const __mgSelected=${menu};if(__mgReferenceAction.pending||!__mgSelected)return;${close}(null);await __mgReferenceAction.run(${project}.inputs.indexOf(__mgSelected.path),${parameter.name.getText()})}`;
 const cards=one(nodes(component,n=>ts.isObjectLiteralExpression(n)&&named(n,'className')?.initializer?.text==='video-reference-cards h3-reference-cards'),'H3 cards');
 const cardsCall=cards.parent;assert(ts.isCallExpression(cardsCall));
 const jsx=cardsCall.expression.getText().replace(/\.jsxs?$/,'.jsx');
 const english='document.documentElement.lang==="en"';
 const status=`,__mgReferenceAction.pending?${jsx}("p",{role:"status",className:"hint h3-reference-action-status",children:${english}?"Processing photo…":"사진 메뉴 처리 중…"}):null,__mgReferenceAction.canRetry?${jsx}("button",{type:"button",className:"text-button h3-reference-action-retry",disabled:__mgReferenceAction.pending,onClick:()=>void __mgReferenceAction.retry(),children:${english}?"Try again":"다시 시도"}):null`;
 const buttons=nodes(component,n=>ts.isObjectLiteralExpression(n)&&named(n,'role')?.initializer?.text==='menuitem'&&named(n,'onClick')&&nodes(named(n,'onClick'),c=>ts.isCallExpression(c)&&c.expression.getText()===action.name.text).length);
 assert.equal(buttons.length,4,'Four H3 photo file actions');
 const edits=[
  {start:component.body.getStart()+1,end:component.body.getStart()+1,text:`const __mgReferenceAction=__mgH3ReferenceHook(${react})(${project}.id,${onError});`},
  {start:action.body.getStart(),end:action.body.end,text:body},
  {start:cardsCall.end,end:cardsCall.end,text:status},
  ...buttons.map(n=>({start:n.end-1,end:n.end-1,text:',disabled:__mgReferenceAction.pending'})),
 ].sort((a,b)=>a.start-b.start);
 for(let i=1;i<edits.length;i++)assert(edits[i-1].end<=edits[i].start,'Overlapping reference edits');
 let text=source;for(const edit of [...edits].reverse())text=text.slice(0,edit.start)+edit.text+text.slice(edit.end);
 const prefix=factory+'\nlet __mgReferenceHook;function __mgH3ReferenceHook(R){return __mgReferenceHook??=MGReferenceActions.createReferenceActionHook(R)}\n';
 return {text:prefix+text,proof:{schema:1,original_sha256:hash(source),patched_sha256:hash(prefix+text),injection_length:prefix.length,non_target_bytes_preserved:true,h3_only:true,edits:edits.map(e=>({...e,original:source.slice(e.start,e.end)}))}};
}
async function prepare(root){
 const dist=path.join(root,'dist'),marker=path.join(dist,'reference-actions-patch.json');
 const html=fs.readFileSync(path.join(dist,'index.html'),'utf8'),entryName=html.match(/src="([^\"]*\/assets\/index-[^\"]+\.js)"/)?.[1];assert(entryName);
 const entry=path.join(dist,entryName.replace(/^[./]+/,''));
 if(fs.existsSync(marker)){
  const proof=JSON.parse(fs.readFileSync(marker));
  for(const [relative,digest]of Object.entries(proof.files)){const target=path.join(root,relative);assert(hash(fs.readFileSync(target))===digest||(target===entry&&require('./renderer_chain.cjs').verifies(root,digest)),'Reference overlay changed: '+relative)}
  return proof;
 }
 const factory=await require('esbuild').build({entryPoints:[path.join(ROOT,'frontend/lib/minigene-reference-actions.ts')],bundle:true,minify:true,format:'iife',globalName:'MGReferenceActions',target:'chrome144',write:false,logLevel:'silent'});
 const result=patchText(fs.readFileSync(entry,'utf8'),factory.outputFiles[0].text);
 const mainFile=path.join(root,'build/desktop/main.js'),main=fs.readFileSync(mainFile,'utf8');
 const tree=ts.createSourceFile('main.js',main,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
 const call=one(nodes(tree,n=>ts.isCallExpression(n)&&n.expression.getText()==='registerH3ReferenceActions'),'H3 reference registration');
 assert.equal(call.arguments.length,2);assert.equal(call.arguments[0].getText(),'window');
 const patchedMain=main.slice(0,call.arguments[1].getStart())+'paths.root'+main.slice(call.arguments[1].end);
 const files={};
 for(const name of ['h3-reference-file','h3-reference-actions']){
  const built=ts.transpileModule(fs.readFileSync(path.join(ROOT,'desktop',name+'.ts'),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ES2022}}).outputText;
  const relative='build/desktop/'+name+'.js';fs.writeFileSync(path.join(root,relative),built);files[relative]=hash(built);
 }
 fs.writeFileSync(mainFile,patchedMain);fs.writeFileSync(entry,result.text);
 files['build/desktop/main.js']=hash(patchedMain);files[path.relative(root,entry).replaceAll('\\','/')]=hash(result.text);
 const proof={...result.proof,entry:path.basename(entry),local_owned_photo_lookup:true,backend_requests:0,main:{original_sha256:hash(main),patched_sha256:hash(patchedMain),original_argument:call.arguments[1].getText(),replacement:'paths.root'},files};
 fs.writeFileSync(marker,JSON.stringify(proof,null,2));return proof;
}
function verifiesParent(root,expected){
 return require('./renderer_chain.cjs').verifies(root,expected);
}
module.exports={prepare,patchText,verifiesParent};
