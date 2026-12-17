import fs from 'node:fs';import path from 'node:path';import crypto from 'node:crypto';import {pipeline} from 'node:stream/promises';import {Readable} from 'node:stream';import {spawn} from 'node:child_process';import {fileURLToPath} from 'node:url';
import {extractZip} from './zip.mjs';
import {setTimeout as pause} from 'node:timers/promises';
export const digest=async file=>{const hash=crypto.createHash('sha256');for await(const data of fs.createReadStream(file))hash.update(data);return hash.digest('hex');};
export function relative(value){if(typeof value!=='string'||!value||value.length>220||/[\\:\x00-\x1f<>"|?*]/.test(value)||path.posix.isAbsolute(value)||value.split('/').some(p=>!p||p==='.'||p==='..'||/[ .]$/.test(p)||/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(p)))throw Error('INVALID_INSTALL_PATH');return value;}
export function unlinked(file){for(let at=path.resolve(file);;at=path.dirname(at)){if(fs.existsSync(at)&&fs.lstatSync(at).isSymbolicLink())throw Error('LINKED_INSTALL_PATH');if(path.dirname(at)===at)break;}return file;}
export function owned(root,name){relative(name);root=path.resolve(root);const file=path.resolve(root,...name.split('/'));if(!file.toLowerCase().startsWith(root.toLowerCase()+path.sep))throw Error('INVALID_INSTALL_PATH');return unlinked(file);}
export function json(file,value){unlinked(file);fs.mkdirSync(path.dirname(file),{recursive:true});const temp=file+'.'+crypto.randomUUID()+'.tmp';fs.writeFileSync(temp,JSON.stringify(value,null,2));fs.renameSync(temp,file);}
export function read(file,fallback){if(!fs.existsSync(file))return fallback;if(fs.statSync(unlinked(file)).size>16*1024*1024)throw Error('INSTALL_RECORD_TOO_LARGE');return JSON.parse(fs.readFileSync(file,'utf8').replace(/^\uFEFF/,''));}
export function run(executable,args,{signal,env,cwd,onLine}={}){return new Promise((resolve,reject)=>{const environment={...process.env,...env};for(const name of Object.keys(environment))if(/API_KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL/i.test(name)||name==='ELECTRON_RUN_AS_NODE'||name==='CODEX_HOME')delete environment[name];const child=spawn(executable,args,{windowsHide:true,stdio:['ignore','pipe','pipe'],cwd,env:environment});let stdout='',stderr='';const abort=()=>child.kill();signal?.addEventListener('abort',abort,{once:true});child.stdout.on('data',d=>{stdout+=d;if(stdout.length>2*1024*1024)stdout=stdout.slice(-65536);onLine?.(String(d));});child.stderr.on('data',d=>{stderr+=d;if(stderr.length>16384)stderr=stderr.slice(-8192);});child.on('error',reject);child.on('exit',code=>{signal?.removeEventListener('abort',abort);if(signal?.aborted)reject(Error('CANCELLED'));else if(code!==0)reject(Object.assign(Error('INSTALL_COMMAND_FAILED'),{diagnostic:stderr.slice(-1000)}));else resolve(stdout);});});}
export function space(root,bytes){fs.mkdirSync(root,{recursive:true});const stat=fs.statfsSync(root);if(Number(stat.bavail)*Number(stat.bsize)<bytes)throw Error('INSUFFICIENT_SPACE');}
export function allowedUrl(url,validationOnly=false){const value=new URL(url);if(value.username||value.password||value.hash)throw Error('INVALID_COMPONENT_URL');if(validationOnly&&value.protocol==='http:'&&value.hostname==='127.0.0.1')return value.href;if(value.protocol!=='https:'||!['nodejs.org','github.com','objects.githubusercontent.com','release-assets.githubusercontent.com','files.pythonhosted.org','download.pytorch.org','download-r2.pytorch.org','huggingface.co','storage.googleapis.com'].includes(value.hostname))throw Error('INVALID_COMPONENT_URL');return value.href;}
export async function download(row,cache,options={}){
 for(let attempt=0;attempt<3;attempt++){
  options.signal?.throwIfAborted();
  options.onAttempt?.(attempt+1);
  try{return await downloadAttempt(row,cache,options)}catch(error){
   if(options.signal?.aborted)throw error;
   const code=error.cause?.code||error.code||'',transient=error.name==='AbortError'||error.name==='TimeoutError'||['ECONNRESET','ETIMEDOUT','EAI_AGAIN','ECONNREFUSED'].includes(code)||code.startsWith('UND_ERR_')||(error instanceof TypeError&&error.message==='fetch failed')||[408,429,500,502,503,504].includes(error.http_status);
   if(!transient)throw error;
   if(attempt===2)throw Object.assign(Error('DOWNLOAD_FAILED'),{http_status:error.http_status,cause:error});
   await pause(attempt===0?250:750,undefined,{signal:options.signal});
  }
 }
}
async function downloadAttempt(row,cache,{signal,progress=()=>{},validationOnly=false}={}){
 if(!Number.isSafeInteger(row.bytes)||row.bytes<=0||!/^[a-f0-9]{64}$/.test(row.sha256))throw Error('INVALID_COMPONENT_DESCRIPTOR');
 const target=owned(cache,row.sha256+'.download'),receipt=target+'.json';fs.mkdirSync(cache,{recursive:true});
 const known=read(receipt,{});if(fs.existsSync(target)&&known.sha256===row.sha256&&known.bytes===row.bytes&&fs.statSync(target).size===row.bytes&&fs.statSync(target).mtimeMs===known.mtime) return target;
 const part=target+'.partial';let offset=fs.existsSync(part)?fs.statSync(unlinked(part)).size:0;if(offset>=row.bytes){fs.unlinkSync(part);offset=0;}
 space(cache,row.bytes-offset+16*1024*1024);const idle=new AbortController();let timer=setTimeout(()=>idle.abort(),60000);timer.unref?.();const combined=signal?AbortSignal.any([signal,idle.signal]):idle.signal;
 try{const response=await fetch(allowedUrl(row.url,validationOnly),{headers:offset?{Range:`bytes=${offset}-`}:{},signal:combined});
 if(!response.ok){await response.body?.cancel();throw Object.assign(Error('DOWNLOAD_FAILED'),{http_status:response.status});}if(offset&&response.status!==206)offset=0;
 if(offset&&(!response.headers.get('content-range')?.startsWith(`bytes ${offset}-`)))throw Error('INVALID_DOWNLOAD_RANGE');
 let size=offset;const output=fs.createWriteStream(part,{flags:offset?'a':'w'});const stream=Readable.fromWeb(response.body);stream.on('data',chunk=>{clearTimeout(timer);timer=setTimeout(()=>idle.abort(),90000);timer.unref?.();size+=chunk.length;if(size>row.bytes)stream.destroy(Error('DOWNLOAD_SIZE_MISMATCH'));progress(size/row.bytes);});await pipeline(stream,output,{signal:combined});
 if(size!==row.bytes||await digest(part)!==row.sha256){fs.unlinkSync(part);throw Error('DOWNLOAD_INTEGRITY_FAILED');}if(fs.existsSync(target))fs.unlinkSync(unlinked(target));fs.renameSync(part,target);json(receipt,{sha256:row.sha256,bytes:row.bytes,mtime:fs.statSync(target).mtimeMs});return target;
 }finally{clearTimeout(timer);}
}
export const powershell=()=>path.join(process.env.SystemRoot||'C:\\Windows','System32/WindowsPowerShell/v1.0/powershell.exe');
export async function extract(archive,destination,{maximumBytes=16*1024**3,maximumFiles=100000,signal,only='all'}={}){
 if(!['all','node'].includes(only))throw Error('INVALID_EXTRACTION_MODE');
 await extractZip(archive,destination,{maximumBytes,maximumFiles,signal,only});
}
export function removeOwn(root,file){const resolved=path.resolve(file);if(!resolved.toLowerCase().startsWith(path.resolve(root).toLowerCase()+path.sep))throw Error('INVALID_CLEANUP_PATH');unlinked(resolved);fs.rmSync(resolved,{recursive:true,force:true});}
