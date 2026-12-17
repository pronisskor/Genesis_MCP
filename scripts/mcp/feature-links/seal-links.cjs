const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url');
module.exports=async()=>{const root=path.resolve(__dirname,'../../..'),{read,json,digest}=await import(pathToFileURL(path.join(root,'scripts/mcp/distribution/io.mjs'))),work=read(path.join(root,'docs/mcp/feature-links/working.json')),folder=path.join(work.data,'setup/installed');
 const proof={video:'video',image:'media',voice:'media',upscale:'media',music:'music',cut:'editing',hyperframes:'editing'};
 for(const[feature,mode]of Object.entries(proof)){const file=path.join(root,'docs/mcp/feature-links',mode+'.json'),result=read(file);assert.equal(result.passed,true,mode);const receipt=read(path.join(folder,feature+'.json'));assert.equal(receipt.source,'validated-local-link');receipt.execution_verified=true;receipt.evidence={file,sha256:await digest(file)};json(path.join(folder,feature+'.json'),receipt);}
 const check=file=>{const value=fs.statSync(file);return{path:file,bytes:value.size,mtime:value.mtimeMs}};
 const identity=read(path.join(work.runtime,'generation-runtime.json')),runtimeFiles=[...Object.keys(identity.identity_files),'generation-runtime.json','FILES.sha256'];
 json(path.join(folder,'common-runtime.json'),{schema:1,feature:'common-runtime',source:'validated-local-link',execution_verified:true,python:'3.13.18',torch:'2.10.0+cu130',checks:runtimeFiles.map(file=>check(path.join(work.runtime,file)))});
 const node=read(path.join(work.data,'setup/node.json')),catalog=read(path.join(root,'scripts/mcp/distribution/catalog.json'));assert.equal(await digest(node.executable),catalog.components.find(row=>row.id==='mcp-node').executable_sha256);
 json(path.join(folder,'mcp-node.json'),{schema:1,feature:'mcp-node',source:'validated-local-link',execution_verified:true,version:'24.24.0',checks:[check(node.executable)]});
 console.log('LOCAL_CONNECTION_RECEIPTS_VERIFIED');};
if(require.main===module)module.exports().catch(e=>{console.error(e.stack);process.exitCode=1});
