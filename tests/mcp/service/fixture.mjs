import fs from 'node:fs';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {ServiceBroker} from '../../../mcp/service/broker.mjs';
import {BackendHost} from '../../../mcp/service/backend.mjs';
const file=process.argv[process.argv.indexOf('--config')+1],configuration=JSON.parse(fs.readFileSync(file));
const factory=configuration=>new BackendHost(configuration,{spawnProcess:(executable,args,options)=>{
 fs.appendFileSync(configuration.fixtureLaunchCounter,JSON.stringify({event:'owned-python-launch'})+'\n');
 const child=spawn(executable,['-B','-u','-X','utf8',fileURLToPath(new URL('./private_backend.py',import.meta.url)),...args.slice(4)],options);
 child.stderr.on('data',chunk=>{
  const clean=String(chunk).replaceAll(options.env.GENESIS_SESSION_TOKEN,'[session]');
  fs.appendFileSync(configuration.fixtureLaunchCounter+'.stderr.log',clean);
 });
 return child;
}});
const broker=new ServiceBroker(configuration,{backend:factory({...configuration,installationId:(await import('../../../mcp/service/layout.mjs')).installationId(configuration.installationRoot)}),idleMilliseconds:500,leaseMilliseconds:2000});
await broker.start();

