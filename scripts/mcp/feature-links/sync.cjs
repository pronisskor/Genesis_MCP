const fs=require('node:fs'),path=require('node:path');
module.exports=()=>{const root=path.resolve(__dirname,'../../..'),work=JSON.parse(fs.readFileSync(path.join(root,'docs/mcp/feature-links/working.json')));for(const target of [path.join(work.app,'resources/backend'),path.join(work.data,'backend')])fs.cpSync(path.join(root,'backend'),target,{recursive:true,filter:p=>!p.includes('__pycache__')&&!p.endsWith('.pyc')});};
if(require.main===module)module.exports();
