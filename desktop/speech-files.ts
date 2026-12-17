import {BrowserWindow, dialog, ipcMain, shell} from 'electron'
import path from 'node:path'
import type {Connection} from './backend-process.js'
import {saveResultBytes} from './result-save.js'

export function registerSpeechFiles(window:BrowserWindow, connection:Connection) {
  const saved=new Map<string,string>()
  ipcMain.handle('genesis:show-speech', async(event,identity:string)=>{
    if(event.sender!==window.webContents || event.senderFrame!==window.webContents.mainFrame || !/^[a-f0-9]{32}$/.test(identity))throw new Error('음성을 다시 선택하세요.')
    let destination=saved.get(identity)
    if(!destination){
      const response=await fetch(`${connection.baseUrl}/tts/audio/${identity}/location`,{headers:{'X-Genesis-Token':connection.token}})
      if(!response.ok)throw new Error('음성을 찾을 수 없습니다.')
      destination=((await response.json()) as {path:string}).path
    }
    shell.showItemInFolder(destination)
  })
  ipcMain.handle('genesis:save-speech', async(event, identity:string)=>{
    if(event.sender!==window.webContents || event.senderFrame!==window.webContents.mainFrame) throw new Error('앱에서 음성을 저장하세요.')
    if(typeof identity!=='string' || !/^[a-f0-9]{32}$/.test(identity)) throw new Error('음성을 다시 선택하세요.')
    const location=await fetch(`${connection.baseUrl}/tts/audio/${identity}/location`,{headers:{'X-Genesis-Token':connection.token}})
    if(!location.ok)throw new Error('저장할 음성을 찾을 수 없습니다.')
    const info=await location.json() as {filename?:string}
    const defaultPath=info.filename || `MiniGene-voice-${identity.slice(0,8)}.wav`
    const choice=await dialog.showSaveDialog(window,{defaultPath,filters:[{name:'음성',extensions:['wav']}]})
    if(choice.canceled || !choice.filePath)return false
    if(path.extname(choice.filePath).toLowerCase()!=='.wav')throw new Error('WAV 파일로 저장하세요.')
    const response=await fetch(`${connection.baseUrl}/tts/audio/${identity}`,{headers:{'X-Genesis-Token':connection.token}})
    if(!response.ok)throw new Error('저장할 음성을 찾을 수 없습니다.')
    const bytes=Buffer.from(await response.arrayBuffer())
    if(bytes.length<44 || bytes.toString('ascii',0,4)!=='RIFF' || bytes.toString('ascii',8,12)!=='WAVE')throw new Error('음성 파일을 확인하세요.')
    await saveResultBytes(choice.filePath,bytes)
    saved.set(identity,choice.filePath)
    return true
  })
}
