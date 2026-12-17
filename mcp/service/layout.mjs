import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {execFileSync} from 'node:child_process';
export const PRODUCT={id:'com.genesis.mcp',name:'Genesis MCP',repository:'pronisskor/Genesis_MCP',releaseTrack:'minimax-h3-16gb'};
export function canonical(value){return fs.realpathSync.native(path.resolve(value));}
export function installationId(value){const normalized=canonical(value);return crypto.createHash('sha256').update(process.platform==='win32'?normalized.toLowerCase():normalized).digest('hex').slice(0,24);}
export function layout(installationRoot,dataRoot){
 const root=canonical(installationRoot),id=installationId(root);
 const data=path.resolve(dataRoot||path.join(process.env.LOCALAPPDATA||path.join(os.homedir(),'.local','share'),'GenesisMCP',id));
 return {installationRoot:root,id,dataRoot:data,privateRoot:path.join(data,'service'),descriptor:path.join(data,'service','connection.json'),lock:path.join(data,'service','launch.lock'),configuration:path.join(data,'service','configuration.json')};
}
export function unlinked(file){
 for(let current=path.resolve(file);;current=path.dirname(current)){
  if(fs.existsSync(current)&&fs.lstatSync(current).isSymbolicLink())throw new Error('연결 경로는 사용할 수 없습니다.');
  if(path.dirname(current)===current)break;
 }
 return file;
}
export function secureDirectory(directory){
 unlinked(directory);fs.mkdirSync(directory,{recursive:true,mode:0o700});
 if(process.platform==='win32'){
  const account=(process.env.USERDOMAIN?process.env.USERDOMAIN+'\\':'')+os.userInfo().username;
  execFileSync('icacls.exe',[directory,'/inheritance:r','/grant:r',account+':(OI)(CI)F','/grant:r','SYSTEM:(OI)(CI)F'],{windowsHide:true,stdio:'pipe'});
 }else fs.chmodSync(directory,0o700);
}
export function writePrivate(file,value){
 unlinked(file);const temporary=file+'.'+crypto.randomBytes(8).toString('hex')+'.tmp';
 fs.writeFileSync(temporary,JSON.stringify(value),{mode:0o600,flag:'wx'});
 try{fs.renameSync(temporary,file);}finally{if(fs.existsSync(temporary))fs.unlinkSync(temporary);}
}
export const secret=()=>crypto.randomBytes(32).toString('hex');
export const sameSecret=(a,b)=>typeof a==='string'&&typeof b==='string'&&Buffer.byteLength(a)===Buffer.byteLength(b)&&crypto.timingSafeEqual(Buffer.from(a),Buffer.from(b));
export function processAlive(pid){if(!Number.isSafeInteger(pid)||pid<=0)return false;try{process.kill(pid,0);return true;}catch(error){return error.code==='EPERM';}}

