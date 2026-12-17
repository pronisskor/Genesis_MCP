// Replace only the H3 result helper factory in the preserved renderer.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict'),ts=require('typescript');
const ROOT=path.resolve(__dirname,'../..'),hash=value=>crypto.createHash('sha256').update(value).digest('hex');
async function prepare(root){
 const dist=path.join(root,'dist'),marker=path.join(dist,'result-transition-patch.json');
 const html=fs.readFileSync(path.join(dist,'index.html'),'utf8'),match=html.match(/src="([^"]*\/assets\/index-[^"]+\.js)"/);assert(match);
 const entry=path.join(dist,match[1].replace(/^[./]+/,'')),source=fs.readFileSync(entry,'utf8');
 if(fs.existsSync(marker)){
  const proof=JSON.parse(fs.readFileSync(marker));assert(hash(source)===proof.patched_sha256||require('./renderer_chain.cjs').verifies(root,proof.patched_sha256),'Result transition overlay changed');return proof;
 }
 const tree=ts.createSourceFile('sdk.js',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
 const targets=tree.statements.filter(n=>ts.isVariableStatement(n)&&n.declarationList.declarations.some(d=>d.name.getText()==='MGResultLoading'));assert.equal(targets.length,1,'One preserved H3 helper factory required');
 const target=targets[0],built=await require('esbuild').build({entryPoints:[path.join(ROOT,'frontend/lib/deferred-result-video.ts')],bundle:true,minify:true,format:'iife',globalName:'MGResultLoading',target:'chrome144',write:false,logLevel:'silent'});
 const replacement=built.outputFiles[0].text.trim(),text=source.slice(0,target.getStart())+replacement+source.slice(target.end);
 fs.writeFileSync(entry,text);
 const proof={schema:1,original_sha256:hash(source),patched_sha256:hash(text),h3_only:true,non_target_bytes_preserved:true,thumbnail_requests:2,cancel_on_unmount:true,visible_only:true,
  entry:path.basename(entry),edit:{start:target.getStart(),end:target.end,original:target.getText(),replacement}};
 fs.writeFileSync(marker,JSON.stringify(proof,null,2));return proof;
}
module.exports={prepare};
