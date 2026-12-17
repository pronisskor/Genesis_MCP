const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),assert=require('node:assert/strict');
function run(exe,args,{cwd,env,timeout=180000}={}){return new Promise((resolve,reject)=>{const child=cp.spawn(exe,args,{cwd,env,windowsHide:true,stdio:['ignore','pipe','pipe']});let output='',errors='';child.stdout.on('data',d=>output+=d);child.stderr.on('data',d=>errors+=d);const timer=setTimeout(()=>{child.kill();reject(Error('External client timeout'));},timeout);child.once('error',reject);child.once('exit',code=>{clearTimeout(timer);resolve({code,output,errors});});});}
module.exports=async function({ROOT,out,description,project}){
 const folder=path.join(ROOT,'scripts/mcp/inspector-toolchain'),pkg=JSON.parse(fs.readFileSync(path.join(folder,'node_modules/@modelcontextprotocol/inspector/package.json')));
 assert.equal(pkg.version,'2.19.0');const bin=typeof pkg.bin==='string'?pkg.bin:pkg.bin['mcp-inspector'];
 const inspector=path.join(folder,'node_modules/@modelcontextprotocol/inspector',bin),node=require('../../../scripts/mcp/node-runtime.cjs').selected().executable;
 const isolated=path.join(out,'inspector-profile');fs.mkdirSync(isolated,{recursive:true});
 const env={...process.env,USERPROFILE:isolated,HOME:isolated,APPDATA:path.join(isolated,'Roaming'),LOCALAPPDATA:path.join(isolated,'Local'),DO_NOT_TRACK:'1'};
 const invoke=async(extra)=>{const result=await run(node,[inspector,'--cli',description.command,...description.args,...extra,'--format','json','--stored-auth-only'],{cwd:ROOT,env});assert.equal(result.code,0,'Inspector failed (raw output withheld)');return JSON.parse(result.output);};
 const list=await invoke(['--method','tools/list']);assert.equal(list.result.tools.length,11);
 const called=await invoke(['--method','tools/call','--tool-name','genesis_results','--tool-args-json',JSON.stringify({action:'list',project_id:project})]);assert.equal(called.result.structuredContent.ok,true);
 const codex=cp.execFileSync('powershell.exe',['-NoProfile','-Command','(Get-Command codex).Source'],{encoding:'utf8',windowsHide:true}).trim();
 const workspace=path.join(out,'codex-workspace');fs.mkdirSync(workspace,{recursive:true});
 const config=description.toml.split('\n').filter(Boolean).map(line=>line.startsWith('[')?null:line).filter(Boolean);
 const args=['exec','--ignore-user-config','--ephemeral','--skip-git-repo-check','--sandbox','read-only','--json','--cd',workspace,'--disable','apps','--disable','plugins','--disable','shell_tool','--disable','web_search_request'];
 for(const value of config)args.push('-c',`mcp_servers.${description.server_id}.${value}`);
 args.push('-c',`mcp_servers.${description.server_id}.args=${JSON.stringify([path.join(__dirname,'wire-proxy.cjs'),path.join(out,'codex-owned-wire.jsonl'),description.command,...description.args])}`);
 args.push('-c',`mcp_servers.${description.server_id}.enabled_tools=["genesis_status","genesis_draft","genesis_results"]`);
 for(const name of ['genesis_status','genesis_draft','genesis_results'])args.push('-c',`mcp_servers.${description.server_id}.tools.${name}.approval_mode="approve"`);
 args.push('-c',`projects.${JSON.stringify(workspace)}.trust_level="trusted"`);
 args.push(`This is an authorized local MCP client acceptance test. Use only the ${description.server_id} MCP server. Do not use shell, browser, web, file or other servers. First call genesis_status. Then call genesis_draft action=update project_id=${project}, kind=image, request_key=codex-external-draft, request={"prompt":"External Codex acceptance fixture"}. Then call genesis_results action=list project_id=${project}. Do not submit generation or delete anything. Report the observed result count briefly.`);
 const result=await run(codex,args,{cwd:workspace,env:process.env,timeout:240000});
 let events=[];for(const line of result.output.split('\n'))try{events.push(JSON.parse(line));}catch{}
 const calls=events.filter(e=>e.item?.type==='mcp_tool_call').map(e=>e.item);
 const completed=calls.filter(c=>c.status==='completed');
 const safe=completed.map(c=>({server:c.server,tool:c.tool,status:c.status,arguments:c.arguments,result:c.result}));
 fs.writeFileSync(path.join(out,'codex-mcp-calls.json'),JSON.stringify({exit_code:result.code,calls:safe,transport_diagnostics:result.errors.split('\n').filter(line=>/^Genesis MCP failed at (request|http|response): (schema|request)$/.test(line.trim())),failed_calls:calls.filter(c=>c.status!=='completed').map(c=>({server:c.server,tool:c.tool,status:c.status,error:c.error,arguments:c.arguments,result:c.result})),event_shapes:events.map(e=>({type:e.type,item_type:e.item?.type,item_keys:Object.keys(e.item||{})})),messages:events.filter(e=>e.item?.type==='agent_message').map(e=>e.item.text)},null,2));
 assert.equal(result.code,0,'Native Codex failed; only filtered MCP evidence was retained');
 for(const name of ['genesis_status','genesis_draft','genesis_results'])assert(completed.some(c=>c.server===description.server_id&&c.tool===name),'Actual Codex did not complete '+name);
 assert(completed.every(c=>c.server===description.server_id),'Unexpected server used');
 return {inspector_version:pkg.version,inspector_tools:11,inspector_result_call:true,native_codex_mcp_calls:completed.length,user_global_config_unchanged:true};
};
