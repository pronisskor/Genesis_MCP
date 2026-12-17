import { BrowserWindow,clipboard,ipcMain } from 'electron'

export function registerClipboard(window:BrowserWindow){
  ipcMain.handle('genesis:copy-prompt',(event,text:unknown)=>{
    if(event.sender!==window.webContents||event.senderFrame!==window.webContents.mainFrame)throw new Error('앱에서 복사를 요청해 주세요.')
    if(typeof text!=='string'||!text.trim()||text.length>16000)throw new Error('복사할 프롬프트를 확인해 주세요.')
    clipboard.writeText(text)
  })
}
