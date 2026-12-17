// H3 queue admission UI only; preserve the deployed SDK and generation code.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const ts=require('typescript');
const ROOT=path.resolve(__dirname,'../..'),hash=value=>crypto.createHash('sha256').update(value).digest('hex');
function nodes(root,test){const result=[];function walk(n){if(test(n))result.push(n);ts.forEachChild(n,walk)}walk(root);return result}
function one(values,label){assert.equal(values.length,1,label);return values[0]}
const named=(object,name)=>object.properties.find(p=>p.name?.text===name);
function owner(n){while(n&&!ts.isFunctionDeclaration(n))n=n.parent;assert(n);return n}
function alias(fn,name){return one(fn.parameters[0].name.elements.filter(p=>(p.propertyName?.text??p.name.text)===name),name).name.getText()}
function statePair(app,setter){return one(nodes(app,n=>ts.isVariableDeclaration(n)&&ts.isArrayBindingPattern(n.name)&&n.name.elements[1]?.getText()===setter),'state '+setter).name.elements[0].getText()}
function patchText(source,factory){
 const tree=ts.createSourceFile('sdk.js',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
 const component=one(nodes(tree,n=>ts.isFunctionDeclaration(n)&&n.parameters[0]&&ts.isObjectBindingPattern(n.parameters[0].name)&&n.parameters[0].name.elements.some(p=>p.propertyName?.text==='copyEnabled'||p.name.text==='copyEnabled')),'H3 queue component');
 const call=one(nodes(tree,n=>ts.isCallExpression(n)&&n.arguments[0]?.getText()===component.name.text&&ts.isObjectLiteralExpression(n.arguments[1])),'H3 queue mount');
 const props=call.arguments[1],app=owner(call),actionName=one(nodes(named(props,'onAction').initializer,n=>ts.isCallExpression(n)&&ts.isIdentifier(n.expression)),'queue action callback').expression.getText();
 const action=one(nodes(app,n=>ts.isFunctionDeclaration(n)&&n.name?.text===actionName),'queue action');
 const mutation=one(nodes(action,n=>ts.isCallExpression(n)&&ts.isPropertyAccessExpression(n.expression)&&n.expression.name.text==='mutate'),'queue mutation');
 const queue=mutation.expression.expression.getText(),catchBlock=one(nodes(action,n=>ts.isCatchClause(n)),'queue catch');
 const noticeCall=catchBlock.block.statements[0].expression,noticeSetter=noticeCall.expression.getText(),errorText=noticeCall.arguments[0].expression.getText(),notice=statePair(app,noticeSetter);
 const noticeDeclaration=one(nodes(app,n=>ts.isVariableDeclaration(n)&&ts.isArrayBindingPattern(n.name)&&n.name.elements[1]?.getText()===noticeSetter),'notice declaration');
 const noticeHook=one(nodes(tree,n=>ts.isFunctionDeclaration(n)&&n.name?.text===noticeDeclaration.initializer.expression.getText()),'notice hook');
 const display=one(nodes(noticeHook,n=>ts.isReturnStatement(n)&&ts.isArrayLiteralExpression(n.expression)),'notice return').expression.elements[0].expression.getText();
 const generate=one(nodes(app,n=>ts.isFunctionDeclaration(n)&&n!==app&&n!==action&&nodes(n,c=>ts.isCallExpression(c)&&c.expression.getText()===queue+'.mutate'&&c.arguments[0]?.text==='/start').length),'main generate');
 const acceptance=one(generate.body.statements.filter(n=>ts.isExpressionStatement(n)&&nodes(n,b=>ts.isBinaryExpression(b)&&b.left.getText().endsWith('.current')&&['!0','true'].includes(b.right.getText())).length),'generation acceptance');
 const guard=one(nodes(acceptance,n=>ts.isBinaryExpression(n)&&n.left.getText().endsWith('.current')),'generation guard').left.getText();
 const pendingSetter=one(nodes(acceptance,n=>ts.isCallExpression(n)&&ts.isIdentifier(n.expression)),'acceptance setter').expression.getText(),pending=statePair(app,pendingSetter);
 const track=one(nodes(named(props,'copyEnabled').initializer,n=>ts.isPropertyAccessExpression(n)&&n.name.text==='release_track'),'release track').getText();
 const enabled=`MGQueueStart.isH3QueueStart(${track},${queue}.value)`;
 const [route,body,method]=action.parameters.map(p=>p.name.getText());assert.equal(action.parameters.length,3);
 const actionBody=`{if(${route}!=="/start"||!${enabled}){${action.body.getText().slice(1,-1)}return}if(${guard})return;const __mgPreviousNotice=${notice};${guard}=true;${pendingSetter}(true);try{await ${queue}.mutate(${route},${body},${method});${noticeSetter}(__mgCurrent=>MGQueueStart.queueStartNotice(__mgCurrent,__mgPreviousNotice,${display}))}catch(__mgError){${noticeSetter}(${errorText}(__mgError))}finally{${guard}=false;${pendingSetter}(false)}}`;
 const direct=alias(component,'directActive'),binding=component.parameters[0].name;
 const label=one(nodes(component,n=>ts.isCallExpression(n)&&n.arguments[0]?.text==='순서대로 생성'),'start label');
 const closeLabel=one(nodes(component,n=>ts.isPropertyAssignment(n)&&n.name?.text==='aria-label'&&nodes(n,c=>ts.isStringLiteral(c)&&c.text==='생성 목록 닫기').length),'close label');
 const closeDisabled=named(closeLabel.parent,'disabled');assert(closeDisabled,'Expected copy-busy close guard');
 const edits=[
  {start:binding.end-1,end:binding.end-1,text:',starting:__mgQueueStarting=false'},
  {start:component.body.getStart()+1,end:component.body.getStart()+1,text:`if(__mgQueueStarting)${direct}=true;`},
  {start:closeDisabled.initializer.getStart(),end:closeDisabled.initializer.end,text:`(${closeDisabled.initializer.getText()}||__mgQueueStarting)`},
  {start:label.getStart(),end:label.end,text:`(__mgQueueStarting?(document.documentElement.lang==="en"?"Starting…":"시작 요청 중…"):${label.getText()})`},
  {start:props.end-1,end:props.end-1,text:`,starting:(${enabled}&&${pending})`},
  {start:action.body.getStart(),end:action.body.end,text:actionBody},
 ].sort((a,b)=>a.start-b.start);
 for(let i=1;i<edits.length;i++)assert(edits[i-1].end<=edits[i].start,'Overlapping queue UI edits');
 let text=source;for(const edit of [...edits].reverse())text=text.slice(0,edit.start)+edit.text+text.slice(edit.end);
 const prefix=factory+'\n';
 return {text:prefix+text,proof:{schema:1,original_sha256:hash(source),patched_sha256:hash(prefix+text),non_target_bytes_preserved:true,h3_only:true,injection_bytes:prefix.length,edits:edits.map(e=>({...e,original:source.slice(e.start,e.end)}))}};
}
async function prepare(root){
 const dist=path.join(root,'dist'),marker=path.join(dist,'queue-start-patch.json');
 const html=fs.readFileSync(path.join(dist,'index.html'),'utf8'),match=html.match(/src="([^"]*\/assets\/index-[^"]+\.js)"/);assert(match);
 const entry=path.join(dist,match[1].replace(/^[./]+/,''));
 if(fs.existsSync(marker)){const proof=JSON.parse(fs.readFileSync(marker));assert(hash(fs.readFileSync(entry))===proof.patched_sha256||require('./reference_actions.cjs').verifiesParent(root,proof.patched_sha256),'Queue patch changed after verification');return proof}
 const factory=await require('esbuild').build({entryPoints:[path.join(ROOT,'frontend/lib/minigene-queue-start.ts')],bundle:true,minify:true,format:'iife',globalName:'MGQueueStart',target:'chrome144',write:false,logLevel:'silent'});
 const result=patchText(fs.readFileSync(entry,'utf8'),factory.outputFiles[0].text);
 fs.writeFileSync(entry,result.text);const proof={...result.proof,entry:path.basename(entry)};fs.writeFileSync(marker,JSON.stringify(proof,null,2));return proof;
}
module.exports={prepare,patchText};
