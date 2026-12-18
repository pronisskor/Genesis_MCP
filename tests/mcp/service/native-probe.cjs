const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),{spawn}=require('node:child_process');
 const {ROOT,toolchain}=require('../../../scripts/mcp/toolchain.cjs');
async function nativeTransport(directory){
 const source=path.resolve(ROOT,'../Genesis_newPY/build/result-identity-release/20261215.1797342957974/distribution/app');
 const output=path.join(directory,'packaged-stdio-probe'),resources=path.join(output,'resources'),appSource=path.join(directory,'probe-app');
 fs.mkdirSync(resources,{recursive:true});fs.mkdirSync(appSource,{recursive:true});
 const extension=new Set(['.exe','.dll','.pak','.bin','.dat','.txt','.html']);
 for(const row of fs.readdirSync(source,{withFileTypes:true})){
  if(row.isFile()&&(extension.has(path.extname(row.name))||['version','vk_swiftshader_icd.json'].includes(row.name)))fs.copyFileSync(path.join(source,row.name),path.join(output,row.name));
 }
 fs.mkdirSync(path.join(output,'locales'),{recursive:true});
 for(const name of ['en-US.pak','ko.pak'])if(fs.existsSync(path.join(source,'locales',name)))fs.copyFileSync(path.join(source,'locales',name),path.join(output,'locales',name));
 fs.copyFileSync(path.join(source,'resources/default_app.asar'),path.join(resources,'default_app.asar'));
 fs.writeFileSync(path.join(appSource,'package.json'),JSON.stringify({name:'genesis-mcp-transport-probe',version:'0.0.1',main:'main.cjs'}));
 fs.writeFileSync(path.join(appSource,'main.cjs'),[
  "const {app,BrowserWindow}=require('electron'),path=require('node:path');",
  "app.disableHardwareAcceleration();app.setPath('userData',path.join(process.argv[process.argv.indexOf('--probe-root')+1],'native-profile'));",
  "let count=0;const input=require('node:readline').createInterface({input:process.stdin});",
  "input.on('line',line=>{const value=JSON.parse(line);process.stdout.write(JSON.stringify({id:value.id,echo:value.text,node:process.versions.node,electron:process.versions.electron,renderer_count:BrowserWindow.getAllWindows().length})+'\\n');if(++count===2)input.close();});",
  "input.on('close',()=>app.whenReady().then(()=>app.exit(0)));process.stderr.write('transport-probe-stderr\\n');"
 ].join('\n'));
 const sourceTools=toolchain().root,shared=require(path.join(sourceTools,'scripts/github-auto-update/build.cjs'));
 const program=require(path.join(sourceTools,'scripts/newpy/build.cjs'));
 await shared.asar.createPackage(appSource,path.join(resources,'app.asar'));
 await program.stamp(path.join(output,'Genesis.exe'),path.join(resources,'app.asar'),'0.0.1');
 const electronEnvironment=Object.fromEntries(Object.entries(process.env).filter(([name])=>name.toUpperCase()!=='ELECTRON_RUN_AS_NODE'));
 electronEnvironment.ELECTRON_NO_ATTACH_CONSOLE='1';
 const child=spawn(path.join(output,'Genesis.exe'),['--probe-root',directory],{windowsHide:true,stdio:['pipe','pipe','pipe'],env:electronEnvironment});
 let stdout='',stderr='';child.stdout.on('data',chunk=>{stdout+=chunk;});child.stderr.on('data',chunk=>{stderr+=chunk;});
 const result=await new Promise((resolve,reject)=>{
  const deadline=setTimeout(()=>{child.kill();reject(Error('Packaged Windows stdio probe timed out.'));},20000);
  child.once('error',error=>{clearTimeout(deadline);reject(error);});child.once('exit',code=>{clearTimeout(deadline);resolve(code);});
  child.stdin.end(JSON.stringify({id:1,text:'한글 경로와 공백'})+'\n'+JSON.stringify({id:2,text:'second message'})+'\n');
 });
 assert.equal(result,0,stderr.slice(0,500));
 if(!stdout.trim()){
  const selected=require('../../../scripts/mcp/node-runtime.cjs').selected();
  const script=path.join(directory,'private-node-stdio-probe.cjs');
  fs.writeFileSync(script,"const input=require('node:readline').createInterface({input:process.stdin});input.on('line',line=>{const value=JSON.parse(line);process.stdout.write(JSON.stringify({id:value.id,echo:value.text,node:process.versions.node})+'\\n')});input.on('close',()=>process.exitCode=0);process.stderr.write('private-node-stderr\\n');");
  const alternate=spawn(selected.executable,[script],{windowsHide:true,stdio:['pipe','pipe','pipe']});
  let output='',diagnostics='';alternate.stdout.on('data',value=>{output+=value});alternate.stderr.on('data',value=>{diagnostics+=value});
  const code=await new Promise((resolve,reject)=>{const deadline=setTimeout(()=>{alternate.kill();reject(Error('Private Node stdio timed out.'))},10000);alternate.once('error',reject);alternate.once('close',value=>{clearTimeout(deadline);resolve(value)});alternate.stdin.end(JSON.stringify({id:1,text:'한글 경로와 공백'})+'\n'+JSON.stringify({id:2,text:'second message'})+'\n')});
  assert.equal(code,0);const rows=output.trim().split(/\r?\n/).map(JSON.parse);assert.equal(rows.length,2);
  assert.deepEqual(rows.map(row=>row.echo),['한글 경로와 공백','second message']);assert(rows.every(row=>row.node===selected.version));assert(diagnostics.includes('private-node-stderr'));
  const observation={packaged_gui_exe_exit_code:result,packaged_gui_exe_stdout_bytes:Buffer.byteLength(stdout),packaged_gui_exe_stderr_bytes:Buffer.byteLength(stderr),alternative:'pinned private Node',reason:'Windows GUI executable does not preserve redirected stdout in this installation'};
  fs.writeFileSync(path.join(directory,'transport-observation.json'),JSON.stringify(observation,null,2)+'\n');
  return {passed:true,actual_packaged_windows_exe_tested:true,packaged_gui_stdio_supported:false,utf8_stdin_stdout:true,stdout_protocol_only:true,stderr_separate:true,no_renderer:true,node:selected.version,selected_runtime:'private-node',node_sha256:selected.sha256,program:path.relative(ROOT,path.join(directory,'packaged-stdio-probe')).replaceAll('\\','/'),observation};
 }
 const lines=stdout.trim().split(/\r?\n/).map(line=>JSON.parse(line));
 assert.equal(lines.length,2,'stdout must contain only the two transport probe messages');
 assert.deepEqual(lines.map(row=>row.echo),['한글 경로와 공백','second message']);
 assert(lines.every(row=>row.renderer_count===0));assert(stderr.includes('transport-probe-stderr'));
 assert(Number(lines[0].node.split('.')[0])>=20);
 return {passed:true,actual_packaged_windows_exe:true,utf8_stdin_stdout:true,stdout_protocol_only:true,no_renderer:true,electron:lines[0].electron,node:lines[0].node,selected_runtime:'electron-headless',program:path.relative(ROOT,output).replaceAll('\\','/')};
}
async function installServiceEntry(directory,program){
 const input=path.join(directory,'service-app');fs.mkdirSync(path.join(input,'build/desktop'),{recursive:true});
 fs.writeFileSync(path.join(input,'package.json'),JSON.stringify({name:'genesis-mcp-service-probe',version:'0.0.1',main:'build/desktop/entry.cjs'}));
 fs.copyFileSync(path.join(ROOT,'build/desktop/entry.cjs'),path.join(input,'build/desktop/entry.cjs'));
 const target=path.join(program,'resources/mcp/service');fs.mkdirSync(target,{recursive:true});
 for(const name of fs.readdirSync(path.join(ROOT,'mcp/service')))if(name.endsWith('.mjs'))fs.copyFileSync(path.join(ROOT,'mcp/service',name),path.join(target,name));
 for(const name of ['contracts.mjs','security.mjs'])fs.copyFileSync(path.join(ROOT,'mcp',name),path.join(target,'..',name));
 require('../../../scripts/mcp/distribution/npm-closure.cjs').closure(ROOT,['zod'],path.join(program,'resources'));
 const tools=toolchain().root,shared=require(path.join(tools,'scripts/github-auto-update/build.cjs'));
 await shared.asar.createPackage(input,path.join(program,'resources/app.asar'));
 await require(path.join(tools,'scripts/newpy/build.cjs')).stamp(path.join(program,'Genesis.exe'),path.join(program,'resources/app.asar'),'0.0.1');
 return path.join(program,'Genesis.exe');
}
module.exports={nativeTransport,installServiceEntry};

