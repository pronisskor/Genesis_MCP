// Update only the video ratio menu in the preserved deployed renderer.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),ts=require('typescript');
const groups=[{name:'가로',values:['1:1','2:1','4:3','5:4','16:9']},{name:'세로',values:['1:1','1:2','3:4','4:5','9:16']}];
const original=[{name:'가로',values:['16:9','4:3','3:2','2:1']},{name:'세로',values:['9:16','3:4','2:3','1:2']}];
const css='.ratio-menu .ratio-grid{grid-template-columns:repeat(5,minmax(0,1fr))}';
function rewriteRenderer(root){
 const html=fs.readFileSync(path.join(root,'dist/index.html'),'utf8');
 const references=[...html.matchAll(/(?:src|href)=["']\.\/assets\/([^"']+)["']/g)].map(v=>v[1]);
 const entry=references.find(n=>n.startsWith('index-')&&n.endsWith('.js'));assert(entry,'Renderer entry required');
 const file=path.join(root,'dist/assets',entry),source=fs.readFileSync(file,'utf8');
 const tree=ts.createSourceFile('renderer.js',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
 const matches=[];
 function inspect(node){
  if(ts.isArrayLiteralExpression(node)&&node.elements.length===2){
   const value=node.elements.map(element=>{
    if(!ts.isObjectLiteralExpression(element))return null;
    const properties=Object.fromEntries(element.properties.filter(ts.isPropertyAssignment).map(p=>[p.name.getText(tree).replace(/["']/g,''),p.initializer]));
    if(!properties.name||!ts.isStringLiteral(properties.name)||!properties.values||!ts.isArrayLiteralExpression(properties.values)||!properties.values.elements.every(ts.isStringLiteral))return null;
    return {name:properties.name.text,values:properties.values.elements.map(v=>v.text)};
   });
   if(JSON.stringify(value)===JSON.stringify(original)||JSON.stringify(value)===JSON.stringify(groups))matches.push({node,current:JSON.stringify(value)===JSON.stringify(groups)});
  }
  ts.forEachChild(node,inspect);
 }
 inspect(tree);assert.equal(matches.length,1,'Exactly one video ratio menu must match');
 const selected=matches[0];
 if(!selected.current)fs.writeFileSync(file,source.slice(0,selected.node.getStart(tree))+JSON.stringify(groups)+source.slice(selected.node.end));
 const stylesheet=references.find(n=>n.startsWith('index-')&&n.endsWith('.css'));assert(stylesheet,'Renderer stylesheet required');
 const cssFile=path.join(root,'dist/assets',stylesheet),before=fs.readFileSync(cssFile,'utf8');
 if(!before.includes(css))fs.writeFileSync(cssFile,before+'\n'+css+'\n');
 const proof={groups,columns:5,entry};
 fs.writeFileSync(path.join(root,'dist/video-aspect-ratios.json'),JSON.stringify(proof));
 return proof;
}
module.exports={groups,css,rewriteRenderer};
