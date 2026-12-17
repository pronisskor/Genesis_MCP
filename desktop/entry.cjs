// Select headless entry points before loading any renderer, login, or GUI backend owner.
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),crypto=require('node:crypto'),{pathToFileURL}=require('node:url');
const args=process.argv.slice(1),headless=args.includes('--service')||args.includes('--mcp-stdio');
if(headless){
 const {app}=require('electron');
 app.setName('Genesis MCP');app.setAppUserModelId('com.genesis.mcp');app.disableHardwareAcceleration();
 const nonce=crypto.randomBytes(12).toString('hex');
 const at=args.indexOf('--config'),configuration=at>=0&&args[at+1]?JSON.parse(fs.readFileSync(args[at+1],'utf8')):undefined;
 const profileBase=configuration?.dataRoot||path.join(process.env.LOCALAPPDATA||os.tmpdir(),'GenesisMCP','stdio');
 app.setPath('userData',path.join(profileBase,'electron-headless',nonce));
 globalThis.__genesisMcpElectronExit=code=>app.exit(code);
 const root=path.resolve(__dirname,'../..'),external=path.join(process.resourcesPath,'mcp');
 const base=fs.existsSync(external)?external:path.join(root,'mcp');
 app.whenReady().then(()=>import(pathToFileURL(path.join(base,args.includes('--service')?'service/run.mjs':'stdio.mjs')).href)).catch(()=>{
  process.stderr.write('Genesis MCP 실행 파일 준비를 확인하세요.\n');app.exit(1);
 });
}else void import('./main.js');

