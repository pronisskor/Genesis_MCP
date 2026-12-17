import fs from 'node:fs';
import path from 'node:path';
import {writePrivate,unlinked,processAlive} from './layout.mjs';
import {fail} from '../security.mjs';
export const maintenancePath=paths=>path.join(paths.privateRoot,'maintenance.json');
export function assertAvailable(paths){
 const file=maintenancePath(paths);if(!fs.existsSync(file))return;
 const row=JSON.parse(fs.readFileSync(unlinked(file),'utf8'));
 if(row.installation_id!==paths.id||processAlive(row.owner_pid))throw fail('SERVICE_DRAINING');
 // An interrupted installer must explicitly reconcile its transaction before launch.
 throw fail('SERVICE_DRAINING');
}
export function beginMaintenance(paths,{owner_pid,transaction_id}){
 if(!Number.isSafeInteger(owner_pid)||!processAlive(owner_pid)||!/^[a-f0-9]{32}$/.test(transaction_id))throw fail('INVALID_INPUT');
 assertAvailable(paths);const file=maintenancePath(paths),fd=fs.openSync(unlinked(file),'wx',0o600);
 try{fs.writeFileSync(fd,JSON.stringify({schema:1,installation_id:paths.id,owner_pid,transaction_id}));}finally{fs.closeSync(fd);}
}
export function finishMaintenance(paths,{owner_pid,transaction_id},options={}){
 const file=maintenancePath(paths),row=JSON.parse(fs.readFileSync(unlinked(file),'utf8'));
 if(row.installation_id!==paths.id||row.transaction_id!==transaction_id||row.owner_pid!==owner_pid||(!processAlive(owner_pid)&&!options.reconciled))throw fail('PERMISSION_DENIED');
 fs.unlinkSync(file);
}
export function replaceConfiguration(paths,configuration){
 // Called only by the trusted GUI/setup owner after its verified installation commit.
 if(configuration.installationId!==paths.id||path.resolve(configuration.dataRoot)!==paths.dataRoot)throw fail('PERMISSION_DENIED');
 writePrivate(paths.configuration,configuration);
}
