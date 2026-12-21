import {BrowserWindow,clipboard,ipcMain} from 'electron'
import path from 'node:path'
import {fileURLToPath} from 'node:url'
import type {Connection} from './backend-process.js'
import {resultPromptHtml,resultPromptTitle,type ResultPrompt} from './result-prompt-html.js'

export function registerResultPrompt(parent:BrowserWindow,connection:Connection){
  const windows=new Map<string,BrowserWindow>(),opening=new Map<string,Promise<void>>()
  const sources=new Map<number,{window:BrowserWindow,value:ResultPrompt}>()
  const channel='genesis:show-result-prompt'
  const copyChannel='genesis:copy-result-prompt'
  ipcMain.handle(copyChannel,(event,kind:unknown)=>{
    const source=sources.get(event.sender.id)
    if(!source||source.window.isDestroyed()||event.sender!==source.window.webContents||event.senderFrame!==source.window.webContents.mainFrame)throw Error('프롬프트 창에서 복사를 요청하세요.')
    if(kind!=='positive'&&kind!=='negative')throw Error('복사할 프롬프트를 선택하세요.')
    const text=kind==='positive'?source.value.prompt:source.value.negative_prompt
    if(typeof text!=='string'||text.length===0)throw Error('복사할 프롬프트가 없습니다.')
    clipboard.writeText(text)
  })
  ipcMain.handle(channel,async(event,projectId:unknown,resultId:unknown,language:unknown='ko',theme:unknown='light')=>{
    if(event.sender!==parent.webContents||event.senderFrame!==parent.webContents.mainFrame)throw Error('앱에서 프롬프트를 확인하세요.')
    if(typeof projectId!=='string'||typeof resultId!=='string'||![projectId,resultId].every(id=>/^[a-zA-Z0-9_-]{1,100}$/.test(id)))throw Error('프롬프트를 확인할 결과를 선택하세요.')
    if(!['ko','en'].includes(String(language))||!['light','dark'].includes(String(theme)))throw Error('화면 설정을 확인하세요.')
    const key=projectId+':'+resultId,existing=windows.get(key)
    if(existing&&!existing.isDestroyed()){existing.show();existing.focus();return}
    const pending=opening.get(key);if(pending)return pending
    const operation=(async()=>{
      const response=await fetch(`${connection.baseUrl}/projects/${projectId}/results/${resultId}/prompt`,{headers:{'X-Genesis-Token':connection.token},signal:AbortSignal.timeout(15000)})
      if(!response.ok)throw Error(language==='en'?'Could not load the saved generation record. Please try again.':'결과에 저장된 기록을 불러오지 못했습니다. 다시 시도하세요.')
      const value=await response.json() as ResultPrompt
      if(parent.isDestroyed())return
      const window=new BrowserWindow({parent,show:false,width:760,height:680,minWidth:420,minHeight:360,
        title:resultPromptTitle(value,language as 'ko'|'en'),autoHideMenuBar:true,
        backgroundColor:theme==='dark'?'#171b26':'#f7f8fc',webPreferences:{sandbox:true,contextIsolation:true,nodeIntegration:false,spellcheck:false,
          preload:path.join(path.dirname(fileURLToPath(import.meta.url)),'preload.cjs'),additionalArguments:['--genesis-result-prompt']}})
      windows.set(key,window);window.setMenu(null)
      sources.set(window.webContents.id,{window,value})
      const contentsId=window.webContents.id
      window.webContents.setWindowOpenHandler(()=>({action:'deny'}))
      window.webContents.on('will-navigate',event=>event.preventDefault())
      window.once('closed',()=>{sources.delete(contentsId);if(windows.get(key)===window)windows.delete(key)})
      try{
        await window.loadURL('data:text/html;charset=utf-8,'+encodeURIComponent(resultPromptHtml(value,language as 'ko'|'en',theme as 'light'|'dark')))
        if(!window.isDestroyed()){window.show();window.focus()}
      }catch(error){if(!window.isDestroyed())window.close();throw error}
    })()
    opening.set(key,operation)
    try{await operation}finally{opening.delete(key)}
  })
  parent.once('closed',()=>{ipcMain.removeHandler(channel);ipcMain.removeHandler(copyChannel);for(const window of windows.values())if(!window.isDestroyed())window.close();windows.clear();sources.clear()})
}
