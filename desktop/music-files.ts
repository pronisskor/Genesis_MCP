import {BrowserWindow,dialog,ipcMain,shell} from 'electron'
import path from 'node:path'
import {promises as fs} from 'node:fs'
import type {Connection} from './backend-process.js'
import {saveResultBytes} from './result-save.js'

export function registerMusicFiles(window:BrowserWindow,connection:Connection,dataRoot:string){
 const saved=new Map<string,string>()
 function validate(event:Electron.IpcMainInvokeEvent,project:string,id:string){
  if(event.sender!==window.webContents||event.senderFrame!==window.webContents.mainFrame||!/^\w{32}$/.test(project)||!/^\w{32}$/.test(id))throw Error('앱에서 저장할 노래를 선택하세요.')
 }
 async function result(project:string,id:string){
  const r=await fetch(`${connection.baseUrl}/projects/${project}/music/results`,{headers:{'X-Genesis-Token':connection.token}})
  if(!r.ok)throw Error('노래를 찾을 수 없습니다.')
  const rows=await r.json() as {id:string;name:string}[],value=rows.find(v=>v.id===id)
  if(!value)throw Error('현재 프로젝트의 노래를 선택하세요.');return value
 }
 ipcMain.handle('genesis:save-music',async(event,project:string,id:string,kind:'wav'|'mp3')=>{
  validate(event,project,id);if(kind!=='wav'&&kind!=='mp3')throw Error('음악 파일 형식을 확인하세요.')
  const row=await result(project,id),name=row.name.replace(/[\\/:*?"<>|]/g,' ').trim().slice(0,60)||'노래'
  const choice=await dialog.showSaveDialog(window,{defaultPath:name+'.'+kind,filters:[{name:kind.toUpperCase()+' 음악',extensions:[kind]}]})
  if(choice.canceled||!choice.filePath)return false
  if(path.extname(choice.filePath).toLowerCase()!=='.'+kind)throw Error(kind.toUpperCase()+' 파일로 저장하세요.')
  const r=await fetch(`${connection.baseUrl}/projects/${project}/music/results/${id}/${kind}`,{headers:{'X-Genesis-Token':connection.token}})
  if(!r.ok)throw Error('저장할 노래를 찾을 수 없습니다.')
  const bytes=Buffer.from(await r.arrayBuffer())
  if(bytes.length<44||bytes.length>80*1024*1024||(kind==='wav'&&(bytes.toString('ascii',0,4)!=='RIFF'||bytes.toString('ascii',8,12)!=='WAVE')))throw Error('음악 파일을 확인해 주세요.')
  await saveResultBytes(choice.filePath,bytes);saved.set(project+id,choice.filePath);return true
 })
 ipcMain.handle('genesis:show-music',async(event,project:string,id:string)=>{
  validate(event,project,id);await result(project,id)
  const destination=saved.get(project+id)
  if(destination){shell.showItemInFolder(destination);return}
  const root=await fs.realpath(path.join(dataRoot,'music','results'))
  const file=await fs.realpath(path.join(root,project,id,'song.mp3'))
  const relative=path.relative(root,file)
  if(relative.startsWith('..')||path.isAbsolute(relative))throw Error('노래 결과 위치를 확인하세요.')
  shell.showItemInFolder(file)
 })
}
