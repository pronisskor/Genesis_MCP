import fs from 'node:fs';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {ServiceBroker} from '../../../mcp/service/broker.mjs';
import {BackendHost} from '../../../mcp/service/backend.mjs';
import {installationId} from '../../../mcp/service/layout.mjs';
const configuration=JSON.parse(fs.readFileSync(process.argv[process.argv.indexOf('--config')+1]));
const backend=new BackendHost({...configuration,installationId:installationId(configuration.installationRoot)},{spawnProcess:(exe,args,options)=>{
 fs.appendFileSync(configuration.fixtureLaunchCounter,'launch\n');
 const child=spawn(exe,['-B','-u','-X','utf8',fileURLToPath(new URL('../adapters/private_backend.py',import.meta.url)),...args.slice(4)],options);
 const log=configuration.fixtureLaunchCounter+'.backend.log';
 for(const stream of [child.stdout,child.stderr])stream.on('data',chunk=>fs.appendFileSync(log,String(chunk).replaceAll(options.env.GENESIS_SESSION_TOKEN,'[session]')));
 return child;
}});
const broker=new ServiceBroker(configuration,{backend,idleMilliseconds:700,leaseMilliseconds:60000});await broker.start();
