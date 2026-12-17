// Retire only Qwen Image from an installed renderer, preserving its other fixes.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const ts=require('typescript'),esbuild=require('esbuild');
const postcss=require(require.resolve('postcss',{paths:[path.dirname(require.resolve('vite/package.json'))]}));
const retired='qwen-image-2.1';
const overlays=['api/app.py','api/routes_image.py','api/routes_jobs.py','api/routes_minigene_queue_copy.py',
 'api/routes_minigene_result_queue.py','contracts/requests.py','chat/actions.py','chat/contracts.py','chat/service.py',
 'jobs/manager.py','jobs/queue.py','storage/registered_result_naming.py','operations/service.py','operations/vision.py',
 'materials/sources.py','materials/store.py','prompts/contracts.py','prompts/guides.py','prompts/service.py',
 'runtime/engines.py','runtime/minigene_support.py','runtime/comfy_bootstrap.py',
 'storage/projects.py','storage/queue.py','storage/image_retirement.py'];
function includeBackend(name){
 return !/^genesis\/image\/qwen_[^/]+\.py$/.test(name)
  && !['genesis/image/workflows/','genesis/image/resources/qwen21/','genesis/prompts/references/qwen21/','genesis/prompts/resources/qwen21/'].some(prefix=>name===prefix.slice(0,-1)||name.startsWith(prefix));
}
function rewriteRenderer(root){
 const marker=path.join(root,'dist/retired-features.json'),html=fs.readFileSync(path.join(root,'dist/index.html'),'utf8');
 const assets=path.join(root,'dist/assets');
 const references=[...html.matchAll(/(?:src|href)=["']\.\/assets\/([^"']+)["']/g)].map(row=>row[1]);
 const entry=references.find(name=>name.startsWith('index-')&&name.endsWith('.js'));
 assert(entry,'Installed renderer entry required');
 const file=path.join(assets,entry),source=fs.readFileSync(file,'utf8');
 if(fs.existsSync(marker)){
  assert(JSON.parse(fs.readFileSync(marker)).removed.includes(retired));
  assert(!/qwen-image-2\.1|Qwen-Image|image\/qwen/.test(source));
  return {alreadyRemoved:true,entry};
 }
 const absolute=path.resolve(file),compilerOptions={allowJs:true,noLib:true,noResolve:true,target:ts.ScriptTarget.Latest};
 const original=ts.createSourceFile(absolute,source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
 const host=ts.createCompilerHost(compilerOptions);host.getSourceFile=name=>path.resolve(name)===absolute?original:undefined;
 const checker=ts.createProgram([absolute],compilerOptions,host).getTypeChecker();
 const constants=new Map(),pureFactories=new Set();
 function collect(node){
  if(ts.isVariableDeclaration(node)&&ts.isIdentifier(node.name)&&node.initializer&&ts.isBinaryExpression(node.initializer)){
   const value=node.initializer;
   if([value.left,value.right].some(v=>ts.isStringLiteral(v)&&v.text===retired)){
    const kind=value.operatorToken.kind;
    if([ts.SyntaxKind.EqualsEqualsEqualsToken,ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(kind))constants.set(checker.getSymbolAtLocation(node.name),kind===ts.SyntaxKind.ExclamationEqualsEqualsToken);
   }
  }
  if(ts.isVariableDeclaration(node)&&ts.isIdentifier(node.name)&&node.initializer&&ts.isArrowFunction(node.initializer)&&node.initializer.parameters.length===0){
   const body=node.initializer.body,object=ts.isParenthesizedExpression(body)?body.expression:body;
   if(ts.isObjectLiteralExpression(object)&&object.properties.some(p=>p.name&&p.name.getText(original)==='outpaint_left'))pureFactories.add(checker.getSymbolAtLocation(node.name));
  }
  if(ts.isFunctionDeclaration(node)&&node.name&&node.parameters.length===0&&node.body?.statements.length===1&&ts.isReturnStatement(node.body.statements[0])&&ts.isObjectLiteralExpression(node.body.statements[0].expression)&&node.body.statements[0].expression.properties.some(p=>p.name&&p.name.getText(original)==='outpaint_left'))pureFactories.add(checker.getSymbolAtLocation(node.name));
  ts.forEachChild(node,collect);
 }
 collect(original);assert(constants.size>=2&&pureFactories.size===1,'Expected bound image-only flags');
 const draft=original.statements.filter(node=>ts.isFunctionDeclaration(node)&&node.getText(original).includes('model_drafts?.image'));
 assert.equal(draft.length,1,'Expected the deployed image draft adapter');
 const draftName=draft[0].name.text;let comparisons=0,options=0,properties=0,legacyDraft=0;
 const propertyName=node=>ts.isIdentifier(node)||ts.isStringLiteral(node)?node.text:null;
 const isRetiredOption=node=>ts.isCallExpression(node)&&node.arguments[0]&&ts.isStringLiteral(node.arguments[0])&&node.arguments[0].text==='option'&&node.arguments[1]&&ts.isObjectLiteralExpression(node.arguments[1])&&node.arguments[1].properties.some(p=>ts.isPropertyAssignment(p)&&propertyName(p.name)==='value'&&ts.isStringLiteral(p.initializer)&&p.initializer.text===retired);
 const transformed=ts.transform(original,[context=>{
  const f=context.factory;
  function visit(node){
   if(ts.isShorthandPropertyAssignment(node)&&constants.has(checker.getSymbolAtLocation(node.name)))return f.createPropertyAssignment(node.name,constants.get(checker.getSymbolAtLocation(node.name))?f.createTrue():f.createFalse());
   if(ts.isIdentifier(node)&&constants.has(checker.getSymbolAtLocation(node))&&!(ts.isVariableDeclaration(node.parent)&&node.parent.name===node))return constants.get(checker.getSymbolAtLocation(node))?f.createTrue():f.createFalse();
   if(ts.isCallExpression(node)&&ts.isIdentifier(node.expression)&&pureFactories.has(checker.getSymbolAtLocation(node.expression)))return f.createVoidZero();
   if(ts.isBinaryExpression(node)&&[ts.SyntaxKind.EqualsEqualsEqualsToken,ts.SyntaxKind.ExclamationEqualsEqualsToken,ts.SyntaxKind.EqualsEqualsToken,ts.SyntaxKind.ExclamationEqualsToken].includes(node.operatorToken.kind)&&[node.left,node.right].some(v=>ts.isStringLiteral(v)&&v.text===retired)){
    comparisons++;return [ts.SyntaxKind.ExclamationEqualsEqualsToken,ts.SyntaxKind.ExclamationEqualsToken].includes(node.operatorToken.kind)?f.createTrue():f.createFalse();
   }
   if(ts.isArrayLiteralExpression(node)){
    const elements=node.elements.filter(value=>{if(isRetiredOption(value)){options++;return false}return true});
    node=f.updateArrayLiteralExpression(node,elements);
   }
   if(ts.isObjectLiteralExpression(node)){
    const values=node.properties.filter(p=>{if(ts.isPropertyAssignment(p)&&propertyName(p.name)==='qwen'){properties++;return false}return true});
    node=f.updateObjectLiteralExpression(node,values);
   }
   if(ts.isPropertyAccessExpression(node)&&node.name.text==='qwen'){
    assert(!(ts.isBinaryExpression(node.parent)&&node.parent.left===node&&node.parent.operatorToken.kind===ts.SyntaxKind.EqualsToken),'Unexpected mutable image draft');
    return f.createVoidZero();
   }
   if(ts.isFunctionDeclaration(node)&&node.name?.text===draftName){
    const body=ts.visitNode(node.body,function draftVisit(part){
     if(ts.isReturnStatement(part)&&part.expression&&ts.isObjectLiteralExpression(part.expression)){
      legacyDraft++;
      const properties=part.expression.properties.map(property=>{
       if(!ts.isSpreadAssignment(property)||!ts.isCallExpression(property.expression))return property;
       const call=property.expression,raw=call.arguments[0];assert(raw&&ts.isIdentifier(raw));
       const model=f.createPropertyAccessExpression(raw,'model_id');
       const retiredDraft=f.createBinaryExpression(model,ts.SyntaxKind.AmpersandAmpersandToken,f.createBinaryExpression(model,ts.SyntaxKind.ExclamationEqualsEqualsToken,f.createStringLiteral('z-image-turbo')));
       const prompt=f.createObjectLiteralExpression([f.createPropertyAssignment('prompt',f.createBinaryExpression(f.createPropertyAccessExpression(raw,'prompt'),ts.SyntaxKind.QuestionQuestionToken,f.createStringLiteral('')))]);
       return f.updateSpreadAssignment(property,f.updateCallExpression(call,call.expression,call.typeArguments,[f.createConditionalExpression(retiredDraft,undefined,prompt,undefined,raw),...call.arguments.slice(1)]));
      });
      return f.updateReturnStatement(part,f.updateObjectLiteralExpression(part.expression,[...properties,f.createPropertyAssignment('model_id',f.createStringLiteral('z-image-turbo'))]));
     }
     return ts.visitEachChild(part,draftVisit,context);
    });
    node=f.updateFunctionDeclaration(node,node.modifiers,node.asteriskToken,node.name,node.typeParameters,node.parameters,node.type,body);
   }
   return ts.visitEachChild(node,visit,context);
  }
  return node=>ts.visitNode(node,visit);
 }]);
 assert(comparisons>=10&&options===1&&properties>=2&&legacyDraft===1,'Unexpected deployed Qwen renderer shape');
 const printed=ts.createPrinter().printFile(transformed.transformed[0]);transformed.dispose();
 const output=esbuild.transformSync(printed,{loader:'js',target:'es2022',format:'esm',treeShaking:true,minifySyntax:true,minifyWhitespace:true,minifyIdentifiers:false,legalComments:'eof'}).code;
 const survived=[...output.matchAll(/qwen-image-2\.1|Qwen-Image|image\/qwen|qwen-controls|qwen-mask/g)].slice(0,5).map(row=>output.slice(Math.max(0,row.index-70),row.index+110));
 assert.equal(survived.length,0,'Retired renderer code survived: '+JSON.stringify(survived));
 fs.writeFileSync(file,output);
 for(const name of references.filter(name=>name.endsWith('.css'))){
  const css=postcss.parse(fs.readFileSync(path.join(assets,name),'utf8'));
  css.walkRules(rule=>{if(rule.selector.includes('qwen-')){rule.selectors=rule.selectors.filter(selector=>!selector.includes('qwen-'));if(!rule.selectors.length)rule.remove()}});
  fs.writeFileSync(path.join(assets,name),css.toString());
 }
 // Historical hotfix bundles are not imported by the current, self-contained entry.
 const module=ts.createSourceFile('retired-renderer.js',output,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
 let imports=0;
 function inspect(node){if(ts.isImportDeclaration(node)||(ts.isCallExpression(node)&&node.expression.kind===ts.SyntaxKind.ImportKeyword))imports++;ts.forEachChild(node,inspect)}
 inspect(module);assert.equal(imports,0,'Inspect renderer dependencies before pruning');
 let stale=0;
 for(const name of fs.readdirSync(assets))if(/^index-.*\.(js|css)$/.test(name)&&!references.includes(name)){fs.unlinkSync(path.join(assets,name));stale++}
 const proof={schemaVersion:1,removed:[retired],entry,comparisons,options,properties,legacyDraft,staleBundlesRemoved:stale};
 fs.writeFileSync(marker,JSON.stringify(proof));return proof;
}
module.exports={includeBackend,overlays,rewriteRenderer};
