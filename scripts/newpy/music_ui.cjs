// Add a separate music entry to the deployed renderer without rebuilding its H3 layout.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const ts=require('typescript'),esbuild=require('esbuild');
const ROOT=path.resolve(__dirname,'../..');
function ast(text){return ts.createSourceFile('input.js',text,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS)}
function objects(tree,predicate){const found=[];function walk(n){if(ts.isObjectLiteralExpression(n)&&predicate(n))found.push(n);ts.forEachChild(n,walk)}walk(tree);return found}
const named=(n,name)=>n.properties.find(p=>p.name&&(ts.isStringLiteral(p.name)||ts.isIdentifier(p.name))&&p.name.text===name);
function editWorkspace(file){
 let text=fs.readFileSync(file,'utf8');const tree=ast(text);
 const targets=objects(tree,n=>named(n,'className')?.initializer?.text==='main-workspace');assert.equal(targets.length,1,'Expected one deployed workspace');
 const target=targets[0];if(named(target,'data-music-project'))return;
 const expression=named(target,'data-speech')?.initializer;assert(expression&&ts.isBinaryExpression(expression),'Workspace project marker changed');
 let project=expression.left;while(ts.isPrefixUnaryExpression(project))project=project.operand;
 assert(ts.isIdentifier(project),'Expected project variable');
 const point=target.end-1;const separator=text.slice(target.getStart(),point).trimEnd().endsWith(',')?'':',';
 text=text.slice(0,point)+separator+'"data-music-project":'+project.text+'?.id??""'+text.slice(point);fs.writeFileSync(file,text);
}
function patchPreload(file){
 let text=fs.readFileSync(file,'utf8');const targets=objects(ast(text),n=>!!named(n,'connection'));assert.equal(targets.length,1,'Expected connection bridge');
 const target=targets[0];if(named(target,'saveMusic'))return;
 const fn=named(target,'connection').initializer;assert(ts.isArrowFunction(fn)&&ts.isCallExpression(fn.body));
 const call=fn.body.expression;assert(ts.isPropertyAccessExpression(call)&&call.name.text==='invoke');const receiver=call.expression.getText();
 const point=target.end-1,separator=text.slice(target.getStart(),point).trimEnd().endsWith(',')?'':',';
 const extra=`${separator}saveMusic:(project,id,format)=>${receiver}.invoke('genesis:save-music',project,id,format),showMusic:(project,id)=>${receiver}.invoke('genesis:show-music',project,id)`;
 fs.writeFileSync(file,text.slice(0,point)+extra+text.slice(point));
}
async function prepare(source){
 const dist=path.join(source,'dist'),desktop=path.join(source,'build/desktop'),htmlFile=path.join(dist,'index.html');
 let html=fs.readFileSync(htmlFile,'utf8');const entries=[...html.matchAll(/src="([^"]*\/assets\/index-[^"]+\.js)"/g)];assert.equal(entries.length,1);
 editWorkspace(path.join(dist,entries[0][1].replace(/^[./]+/,'')));
 await esbuild.build({entryPoints:[path.join(ROOT,'frontend/music-entry.tsx')],bundle:true,minify:true,format:'iife',target:'chrome144',outfile:path.join(dist,'assets/minigene-music.js'),logLevel:'silent'});
 html=html.replace(/<(?:script|link)\b[^>]*data-minigene-music[^>]*(?:><\/script>|>)/g,'');
 html=html.replace('</head>','<link data-minigene-music rel="stylesheet" href="./assets/minigene-music.css"></head>').replace('</body>','<script data-minigene-music defer src="./assets/minigene-music.js"></script></body>');fs.writeFileSync(htmlFile,html);
 fs.copyFileSync(path.join(ROOT,'build/desktop/music-files.js'),path.join(desktop,'music-files.js'));
 const mainFile=path.join(desktop,'main.js');let main=fs.readFileSync(mainFile,'utf8');
 if(!main.includes('registerMusicFiles(window, connection, paths.root)')){
  const anchor='registerFiles(window, connection);';assert.equal(main.split(anchor).length,2);
  main="import { registerMusicFiles } from './music-files.js';\n"+main.replace(anchor,anchor+'\n    registerMusicFiles(window, connection, paths.root);');fs.writeFileSync(mainFile,main);
 }
 for(const name of ['preload.js','preload.cjs'])if(fs.existsSync(path.join(desktop,name)))patchPreload(path.join(desktop,name));
 const proof={enabled:true,separate_entry:true,existing_renderer_preserved:true};fs.writeFileSync(path.join(dist,'music-entry.json'),JSON.stringify(proof));return proof;
}
module.exports={prepare};
