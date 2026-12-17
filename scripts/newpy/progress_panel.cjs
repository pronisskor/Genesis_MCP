// H3 progress presentation only. Preserve generation, queue execution, and other models.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict'),ts=require('typescript');
const ROOT=path.resolve(__dirname,'../..'),hash=value=>crypto.createHash('sha256').update(value).digest('hex');
function nodes(root,test){const out=[];function visit(n){if(test(n))out.push(n);ts.forEachChild(n,visit)}visit(root);return out}
function one(values,label){assert.equal(values.length,1,label);return values[0]}
const named=(obj,key)=>obj.properties.find(p=>p.name?.text===key);
function alias(fn,key){return one(fn.parameters[0].name.elements.filter(e=>(e.propertyName?.text??e.name.text)===key),key).name.getText()}
async function prepare(root){
 const dist=path.join(root,'dist'),marker=path.join(dist,'progress-panel-patch.json');let html=fs.readFileSync(path.join(dist,'index.html'),'utf8');
 const name=html.match(/src="([^"]*\/assets\/index-[^"]+\.js)"/)?.[1];assert(name);const entry=path.join(dist,name.replace(/^[./]+/,'')),source=fs.readFileSync(entry,'utf8');
 if(fs.existsSync(marker)){const proof=JSON.parse(fs.readFileSync(marker));assert(hash(source)===proof.patched_sha256||require("./renderer_chain.cjs").verifies(root,proof.patched_sha256));assert.equal(hash(fs.readFileSync(path.join(dist,'assets/h3-generation-progress.css'))),proof.css_sha256);return proof}
 const tree=ts.createSourceFile('sdk.js',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
 const component=one(nodes(tree,n=>ts.isFunctionDeclaration(n)&&n.parameters[0]&&ts.isObjectBindingPattern(n.parameters[0].name)&&['draftCache','onGenerateQueue','beforeSend'].every(key=>n.parameters[0].name.elements.some(e=>(e.propertyName?.text??e.name.text)===key))),'VideoGeneration');
 const progress=one(nodes(component,n=>ts.isCallExpression(n)&&n.arguments[1]&&ts.isObjectLiteralExpression(n.arguments[1])&&['job','active','onCancel'].every(key=>named(n.arguments[1],key))),'existing progress');
 const guard=progress.parent;assert(ts.isBinaryExpression(guard)&&guard.operatorToken.kind===ts.SyntaxKind.AmpersandAmpersandToken);
 const existing=one(tree.statements.filter(n=>ts.isFunctionDeclaration(n)&&n.name?.text===progress.arguments[0].getText()),'GenerationProgress');
 const elapsed=one(nodes(existing,n=>ts.isCallExpression(n)&&n.arguments[1]&&ts.isObjectLiteralExpression(n.arguments[1])&&n.arguments[1].properties.length===1&&named(n.arguments[1],'job')),'JobElapsed').arguments[0].getText();
 const react=one(nodes(component,n=>ts.isCallExpression(n)&&ts.isPropertyAccessExpression(n.expression)&&n.expression.name.text==='useState'&&n.arguments[0]?.kind===ts.SyntaxKind.NullKeyword),'React').expression.expression.getText();
 const mount=one(nodes(tree,n=>ts.isCallExpression(n)&&n.arguments[0]?.getText()===component.name.text&&n.arguments[1]&&ts.isObjectLiteralExpression(n.arguments[1])),'VideoGeneration mount');
 assert(named(mount.arguments[1],'queueCount').initializer.getText().includes('z.value'),'Expected 0.2.6 queue snapshot');
 const built=await require('esbuild').build({entryPoints:[path.join(ROOT,'frontend/lib/h3-generation-progress.ts')],bundle:true,minify:true,format:'iife',globalName:'MGH3Progress',target:'chrome144',write:false,logLevel:'silent'});
 const factory=built.outputFiles[0].text+'\nlet __mgProgressType;function __mgH3ProgressType(R){return __mgProgressType??=MGH3Progress.createH3GenerationProgress(R)}\n';
 const params=component.parameters[0].name;
 const replacement=`(${alias(component,'value')}.model_id==="minimax-h3"?${progress.expression.getText()}(__mgH3ProgressType(${react}),{projectId:${alias(component,'project')}.id,job:${alias(component,'job')},active:${alias(component,'active')},queue:__mgH3Queue,onCancel:${alias(component,'onCancel')},korean:document.documentElement.lang!=="en",Elapsed:${elapsed}}):${guard.getText()})`;
 const edits=[{start:0,end:0,text:factory},{start:params.getStart(),end:params.end,text:params.getText().slice(0,-1)+',h3Queue:__mgH3Queue}'},{start:guard.getStart(),end:guard.end,text:replacement},{start:mount.arguments[1].getStart(),end:mount.arguments[1].end,text:mount.arguments[1].getText().slice(0,-1)+',h3Queue:z.value}'}].sort((a,b)=>a.start-b.start);
 for(let i=1;i<edits.length;i++)assert(edits[i-1].end<=edits[i].start);
 let patched=source;for(const edit of [...edits].reverse())patched=patched.slice(0,edit.start)+edit.text+patched.slice(edit.end);
 const css=fs.readFileSync(path.join(ROOT,'frontend/components/h3-generation-progress.css'));fs.writeFileSync(entry,patched);fs.writeFileSync(path.join(dist,'assets/h3-generation-progress.css'),css);
 html=html.replace('</head>','<link data-h3-progress rel="stylesheet" href="./assets/h3-generation-progress.css"></head>');fs.writeFileSync(path.join(dist,'index.html'),html);
 const proof={schema:1,h3_only:true,non_target_bytes_preserved:true,original_sha256:hash(source),patched_sha256:hash(patched),css_sha256:hash(css),entry:path.basename(entry),edits:edits.map(e=>({...e,original:source.slice(e.start,e.end)}))};fs.writeFileSync(marker,JSON.stringify(proof,null,2));return proof;
}
module.exports={prepare};
