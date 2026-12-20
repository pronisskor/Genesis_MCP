import fs from 'node:fs';
import path from 'node:path';
import {ServiceBroker} from './broker.mjs';
import {layout,unlinked} from './layout.mjs';
const at=process.argv.indexOf('--config'),file=at>=0?process.argv[at+1]:undefined;
if(!file)throw Error('MCP 서비스 설정이 필요합니다.');
const configuration=JSON.parse(fs.readFileSync(unlinked(path.resolve(file)),'utf8'));
const expected=layout(configuration.installationRoot,configuration.dataRoot);
if(path.resolve(file)!==expected.configuration)throw Error('MCP 서비스 설정 경계를 확인하세요.');
const broker=new ServiceBroker(configuration,{updateFirst:process.argv.includes('--update-first')});
broker.onClose=()=>{
 if(globalThis.__genesisMcpElectronExit)globalThis.__genesisMcpElectronExit(0);
 else process.exit(0);
};
try{await broker.start();}catch(error){
 process.stderr.write(JSON.stringify({event:'mcp-service-start-failed',code:error.message==='SERVICE_ALREADY_STARTING'?'SERVICE_ALREADY_STARTING':'SERVICE_START_FAILED'})+'\n');
 process.exitCode=1;globalThis.__genesisMcpElectronExit?.(1);
}
process.on('SIGTERM',()=>{void broker.active().then(active=>{if(!active)return broker.close();}).catch(()=>{});});

