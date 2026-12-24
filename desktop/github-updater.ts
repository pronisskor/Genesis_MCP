import {app,ipcMain,type BrowserWindow} from 'electron'
import fs from 'node:fs'
import path from 'node:path'
import {pathToFileURL} from 'node:url'
import {spawn} from 'node:child_process'
import {createHash} from 'node:crypto'
import {mcpPaths} from './mcp-context.js'
type Status={currentVersion:string;state:string;availableVersion:string|null;canCheck:boolean;progress?:number|null;detail?:string|null}
type GuiConnection={baseUrl:string;token:string}
export function updateContext(){return app.isPackaged&&process.platform==='win32'?{target:path.dirname(app.getPath('exe'))}:undefined}
type Context=NonNullable<ReturnType<typeof updateContext>>
type UpdateLease={baseUrl:string;token:string;release:()=>Promise<void>}
const updateLeases=new Set<UpdateLease>(),updateRequests=new Set<AbortController>(),startupTimers=new Set<NodeJS.Timeout>(),updateTasks=new Set<Promise<unknown>>()
let updatesClosing=false
export async function releaseUpdateConnections(){updatesClosing=true;for(const timer of startupTimers)clearTimeout(timer);startupTimers.clear();for(const controller of updateRequests)controller.abort();await Promise.allSettled([...updateTasks]);await Promise.allSettled([...updateLeases].map(lease=>lease.release()));updateLeases.clear()}
type UpdateAction='status'|'check'|'apply'|'finish-startup'
function request(action:UpdateAction,connection?:GuiConnection){const task=performRequest(action,connection);updateTasks.add(task);return task.finally(()=>updateTasks.delete(task))}
async function performRequest(action:UpdateAction,connection?:GuiConnection){
 if(updatesClosing)throw Error('UPDATE_WINDOW_CLOSED')
 const paths=mcpPaths(),root=paths.packaged?paths.resourcesRoot!:paths.installationRoot
 const client=await import(pathToFileURL(path.join(root,'mcp/service/client.mjs')).href) as {acquireService:(configuration:object,options:object)=>Promise<{baseUrl:string;token:string;release:()=>Promise<void>}>}
 const lease=connection?undefined:await client.acquireService(paths,{role:'gui',updateFirst:action==='apply'})
 if(updatesClosing){await lease?.release();throw Error('UPDATE_WINDOW_CLOSED')}
 const selected=connection||lease!,controller=new AbortController();if(lease)updateLeases.add(lease);updateRequests.add(controller)
 try{const response=await fetch(selected.baseUrl+'/_gui/mcp/update',{method:'POST',headers:{'Content-Type':'application/json','X-Genesis-Token':selected.token},body:JSON.stringify({action}),signal:AbortSignal.any([controller.signal,AbortSignal.timeout(action==='apply'?900000:120000)])});const value=await response.json();if(!response.ok)throw Error(value.error?.code||'UPDATE_FAILED');return value}
 finally{if(lease)updateLeases.delete(lease);updateRequests.delete(controller);await lease?.release().catch(()=>{})}
}
let last:Status={currentVersion:app.getVersion(),state:'not_checked',availableVersion:null,canCheck:app.isPackaged}
export function getUpdateStatus(context?:Context):Status{return context?last:{...last,state:'development',canCheck:false}}
export async function checkForUpdates(context?:Context,connection?:GuiConnection):Promise<Status>{if(!context)return getUpdateStatus();try{last=await request('check',connection) as Status}catch{last={...last,state:'failed'}}return last}
export function hasUnresolvedTransaction(cache:string){const file=path.join(cache,'transaction.json');if(!fs.existsSync(file))return false;try{return !['applied','rolled_back','aborted_busy'].includes(JSON.parse(fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'' )).state)}catch{return true}}
export async function applyBeforeStartup(_context:Context,showUpdate?:()=>Promise<void>):Promise<'continue'|'exit'|'blocked'>{
 const paths=mcpPaths(),cache=path.join(paths.root,'updates')
 const recovery=hasUnresolvedTransaction(cache)
 if(!recovery)return 'continue'
 if(recovery){
  try{
   const journal=path.join(cache,'transaction.json'),row=JSON.parse(fs.readFileSync(journal,'utf8').replace(/^\uFEFF/,''))
   const alive=(pid:number)=>{if(!Number.isSafeInteger(pid)||pid<=0)return false;try{process.kill(pid,0);return true}catch{return false}}
   if(/^[a-f0-9]{32}$/.test(row.id)){
    const ready=path.join(cache,'helpers',row.id+'.ready.json')
    if(fs.existsSync(ready)){
     const owner=JSON.parse(fs.readFileSync(ready,'utf8').replace(/^\uFEFF/,''))
     if(owner.transaction_id===row.id&&alive(owner.helper_pid))return 'exit'
    }
   }
   if(alive(row.broker_pid))return 'blocked'
   const helper=path.resolve(row.helper),expected=path.join(cache,'helpers',row.helper_sha256+'.ps1')
   if(helper!==expected||fs.lstatSync(helper).isSymbolicLink()||createHash('sha256').update(fs.readFileSync(helper)).digest('hex')!==row.helper_sha256||path.resolve(row.target)!==paths.installationRoot||path.resolve(row.data_root)!==paths.root)return 'blocked'
   await showUpdate?.()
   const powershell=path.join(process.env.SystemRoot||'C:\\Windows','System32/WindowsPowerShell/v1.0/powershell.exe')
   const child=spawn(powershell,['-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',helper,'-Journal',journal,'-Recover'],{windowsHide:true,stdio:'ignore'})
   const code=await new Promise<number|null>(resolve=>{child.once('exit',resolve);child.once('error',()=>resolve(1))});if(code!==0)return 'blocked'
   if(hasUnresolvedTransaction(cache))return 'blocked'
  }catch{return 'blocked'}
 }
 // Recover an interrupted file replacement, but never apply a downloaded update on startup.
 return 'continue'
}
export function registerUpdateSettings(window:BrowserWindow,context?:Context,connection?:GuiConnection){
 const guard=(event:Electron.IpcMainInvokeEvent)=>{if(event.sender!==window.webContents||event.senderFrame!==window.webContents.mainFrame)throw Error('앱에서 업데이트를 확인해 주세요.')};
 ipcMain.handle('genesis:update-status',async event=>{guard(event);if(context){try{last=await request('status',connection) as Status}catch{}}return getUpdateStatus(context)});
 ipcMain.handle('genesis:check-updates',event=>{guard(event);return checkForUpdates(context,connection)});
 let applying:Promise<unknown>|undefined;
 ipcMain.handle('genesis:apply-update',event=>{guard(event);if(!context)throw Error('UPDATE_UNAVAILABLE');
  applying??=request('apply',connection).then(value=>{if(value.action==='exit')setTimeout(()=>app.quit(),50);return value}).finally(()=>{applying=undefined});return applying;
 });
}
export function checkAfterLoaded(context:Context,connection?:GuiConnection){
 if(updatesClosing)return
 const timer=setTimeout(()=>{
  startupTimers.delete(timer)
  if(updatesClosing)return
  void request('finish-startup',connection).catch(()=>{})
 },1500)
 startupTimers.add(timer);timer.unref()
}
export async function isolatedUpdateProbe(){return false}
