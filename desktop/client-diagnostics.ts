import fs from 'node:fs'
import path from 'node:path'
import type {BrowserWindow,IpcMain} from 'electron'

const operations=new Set(['video_input_save','image_input_save','input_save','video_start','image_start','processing_start','generation_status','generation_cancel','queue_read','queue_start','queue_update','project_list','project_read','project_update','resolution_preview','media_read','service_read','resource_read','agent_connection','app_request'])
export function safeClientDiagnostic(value:unknown):{operation:string;kind:string;status:number}|null{
  if(!value||typeof value!=='object'||Array.isArray(value))return null
  const row=value as Record<string,unknown>
  if(Object.keys(row).length!==3||!Object.keys(row).every(k=>['operation','kind','status'].includes(k)))return null
  if(typeof row.operation!=='string'||!operations.has(row.operation)||typeof row.kind!=='string'||!['network','http','response','recovered'].includes(row.kind))return null
  if(typeof row.status!=='number'||!Number.isInteger(row.status)||(row.status!==0&&(row.status<100||row.status>599)))return null
  return {operation:row.operation,kind:String(row.kind),status:row.status}
}
export function registerClientDiagnostics(window:BrowserWindow,root:string,ipc:IpcMain){
  const recent=new Map<string,number>()
  ipc.handle('genesis:request-issue',(event,value:unknown)=>{
    if(event.sender!==window.webContents||event.senderFrame!==window.webContents.mainFrame)throw Error('앱에서 요청해 주세요.')
    const row=safeClientDiagnostic(value)
    if(!row)throw Error('요청 오류 기록 형식을 확인하세요.')
    const key=row.operation+':'+row.kind+':'+row.status,now=Date.now()
    if(now-(recent.get(key)??0)<1000)return
    recent.set(key,now)
    try{const folder=path.join(root,'logs');fs.mkdirSync(folder,{recursive:true});fs.appendFileSync(path.join(folder,'client-requests.jsonl'),JSON.stringify({at:new Date(now).toISOString(),...row})+'\n')}
    catch{/* Diagnostics must never block saving or generation. */}
  })
}
