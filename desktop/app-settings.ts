import {app, BrowserWindow, dialog, ipcMain, nativeTheme, Notification, shell} from 'electron'
import fs from 'node:fs'
import path from 'node:path'
import {readPreferences,writePreferences} from './preferences.js'
import {CompletionTracker,type CompletionEvent} from './notifications.js'
import type {Connection} from './backend-process.js'

export function registerAppSettings(window:BrowserWindow,root:string,connection:Connection){
  let prefs=readPreferences(root),cursor:number|undefined,stopped=false,polling=false
  let delivery='not-tested'
  const tracker=new CompletionTracker(),notifications=new Set<Notification>()
  const logs=path.join(root,'logs')
  const log=(event:Record<string,unknown>)=>{
    try{fs.mkdirSync(logs,{recursive:true});fs.appendFileSync(path.join(logs,'app-events.jsonl'),JSON.stringify({at:new Date().toISOString(),...event})+'\n')}
    catch{/* A logging failure must never stop generation. */}
  }
  const apply=()=>{
    nativeTheme.themeSource=prefs.theme
    window.webContents.setZoomFactor(prefs.zoom/100)
    window.setBackgroundColor(nativeTheme.shouldUseDarkColors?'#151821':'#f7f8fc')
    window.webContents.send('genesis:preferences-changed',prefs)
  }
  const guard=(event:Electron.IpcMainInvokeEvent)=>{
    if(event.sender!==window.webContents||event.senderFrame!==window.webContents.mainFrame)throw Error('앱에서 설정을 열어주세요.')
  }
  const show=(event:CompletionEvent|undefined)=>{
    const failed=event?.state==='failed'
    if(event&&!(failed?prefs.notifications.failed:prefs.notifications.completed))return
    if(!Notification.isSupported()){delivery='unsupported';log({event:'notification',delivery});return}
    const en=prefs.language==='en'
    const notification=new Notification({title:'Genesis',body:event?
      (failed?(en?'Processing failed. Check the app for details.':'작업에 실패했습니다. 앱에서 내용을 확인하세요.'):(en?'Your result is ready.':'작업이 완료되었습니다. 결과를 확인하세요.')):
      (en?'Test notification.':'알림 시험입니다.'),silent:!prefs.notifications.sound})
    notifications.add(notification)
    delivery='requested'
    const record={event:'notification',...(event?{job_id:event.id,state:event.state,kind:event.kind}:{}),sound:prefs.notifications.sound}
    log({...record,delivery})
    notification.once('show',()=>{delivery='shown';log({...record,delivery})})
    notification.once('failed',()=>{delivery='failed';log({...record,delivery})})
    notification.once('close',()=>notifications.delete(notification))
    notification.once('click',()=>{if(!window.isDestroyed()){window.restore();window.show();window.focus()}})
    notification.show()
  }
  ipcMain.handle('genesis:preferences',event=>{guard(event);return prefs})
  ipcMain.handle('genesis:set-preferences',(event,patch:unknown)=>{guard(event);prefs=writePreferences(root,patch);apply();return prefs})
  ipcMain.handle('genesis:choose-output-folder',async event=>{
    guard(event)
    const selected=await dialog.showOpenDialog(window,{title:prefs.language==='en'?'Choose result folder':'결과 저장 폴더 선택',properties:['openDirectory','createDirectory']})
    return selected.canceled?null:selected.filePaths[0]
  })
  ipcMain.handle('genesis:notification-test',event=>{guard(event);show(undefined);return {supported:Notification.isSupported(),delivery}})
  ipcMain.handle('genesis:about',event=>{
    guard(event)
    let buildTime:string|null=null,releaseTrack:string|null=null,buildId:string|null=null,licenses=''
    try{
      const metadata=JSON.parse(fs.readFileSync(path.join(app.getAppPath(),'dist','build-info.json'),'utf8'))
      buildTime=typeof metadata.builtAt==='string'?metadata.builtAt:null
      releaseTrack=typeof metadata.releaseTrack==='string'&&/^[a-z][a-z0-9-]{0,31}$/.test(metadata.releaseTrack)?metadata.releaseTrack:null
      buildId=typeof metadata.buildId==='string'?metadata.buildId:null
    }catch{/* Unbuilt development session. */}
    try{licenses=fs.readFileSync(path.join(app.getAppPath(),'THIRD_PARTY_NOTICES.md'),'utf8')}catch{/* Report missing file honestly. */}
    return {version:app.getVersion(),buildTime,releaseTrack,buildId,licenses,logs,notificationSupported:Notification.isSupported(),notificationDelivery:delivery}
  })
  ipcMain.handle('genesis:open-app-folder',async(event,target:unknown)=>{
    guard(event)
    let folder=logs
    if(target==='logs')fs.mkdirSync(logs,{recursive:true})
    else if(target==='output'){
      const response=await fetch(connection.baseUrl+'/preferences/output',{headers:{'X-Genesis-Token':connection.token}})
      if(!response.ok)throw Error('저장 폴더를 확인하지 못했습니다.')
      const value=await response.json() as {directory:string|null}
      folder=value.directory||path.join(root,'projects')
      fs.mkdirSync(folder,{recursive:true})
    }else throw Error('지원하지 않는 폴더입니다.')
    const error=await shell.openPath(folder)
    if(error)throw Error('폴더를 열지 못했습니다.')
  })
  const onTheme=()=>{if(!window.isDestroyed())window.setBackgroundColor(nativeTheme.shouldUseDarkColors?'#151821':'#f7f8fc')}
  nativeTheme.on('updated',onTheme)
  window.webContents.on('did-finish-load',apply)
  apply()
  async function poll(){
    if(stopped||polling)return
    polling=true
    try{
      const response=await fetch(connection.baseUrl+'/jobs/events'+(cursor===undefined?'':'?cursor='+cursor),{headers:{'X-Genesis-Token':connection.token},signal:AbortSignal.timeout(5000)})
      if(!response.ok)return
      const feed=await response.json() as {cursor:number;baseline:boolean;events:CompletionEvent[]}
      for(const event of tracker.receive(feed.events,feed.baseline))show(event)
      cursor=feed.cursor
    }catch{/* Retry after backend startup or transient local connection failure. */}
    finally{polling=false}
  }
  const interval=setInterval(()=>void poll(),600)
  void poll()
  log({event:'app-start',version:app.getVersion()})
  window.once('closed',()=>{stopped=true;clearInterval(interval);nativeTheme.removeListener('updated',onTheme);log({event:'app-stop'})})
}
