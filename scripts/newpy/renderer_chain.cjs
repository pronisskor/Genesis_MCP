const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const hash=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
function verifies(root,expected){
 const html=fs.readFileSync(path.join(root,'dist/index.html'),'utf8'),match=html.match(/src="([^"]*\/assets\/index-[^"]+\.js)"/);assert(match);
 const entry=path.join(root,'dist',match[1].replace(/^[./]+/,''));let current=expected;
 for(const name of ['result-transition-patch.json','reference-actions-patch.json','navigation-zoom-patch.json','progress-panel-patch.json','result-identity-patch.json']){
  const file=path.join(root,'dist',name);if(!fs.existsSync(file))continue;
  const proof=JSON.parse(fs.readFileSync(file));if(proof.original_sha256!==current)continue;
  assert(proof.patched_sha256&&proof.h3_only&&proof.non_target_bytes_preserved,'Incomplete renderer overlay proof');
  for(const [relative,digest]of Object.entries(proof.files||{})){
   const target=path.resolve(root,relative);assert(target.startsWith(path.resolve(root)+path.sep));
   if(target!==entry)assert.equal(hash(target),digest,'Renderer overlay file changed: '+relative);
  }
  current=proof.patched_sha256;
 }
 return current!==expected&&hash(entry)===current;
}
module.exports={verifies};
