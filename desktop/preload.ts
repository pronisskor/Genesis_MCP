import { contextBridge, ipcRenderer, webUtils } from 'electron'

if(process.argv.includes('--genesis-result-prompt')){
  window.addEventListener('DOMContentLoaded',()=>{
    for(const button of document.querySelectorAll<HTMLButtonElement>('button[data-copy]')){
      let reset:ReturnType<typeof setTimeout>|undefined
      button.addEventListener('click',async()=>{
        if(button.disabled)return
        if(reset)clearTimeout(reset)
        button.disabled=true
        try{
          await ipcRenderer.invoke('genesis:copy-result-prompt',button.dataset.copy)
          button.textContent=button.dataset.copiedLabel??'Copied'
        }catch{button.textContent=button.dataset.copyError??'Try again'}
        finally{
          button.disabled=false
          reset=setTimeout(()=>{button.textContent=button.dataset.copyLabel??'Copy'},2000)
        }
      })
    }
  })
}else contextBridge.exposeInMainWorld('genesis', {
  mcpSetup:(request:Record<string,unknown>)=>ipcRenderer.invoke('genesis:mcp-setup',request),
  referenceFileAction: (projectId: string, index: number, action: 'reveal'|'copy-image'|'copy-name'|'copy-path'|'image-bytes', png?: ArrayBuffer) => ipcRenderer.invoke('minigene:h3-reference-action', projectId, index, action, png),
  saveMusic: (project:string,identity:string,kind:'wav'|'mp3') => ipcRenderer.invoke('genesis:save-music',project,identity,kind),
  showMusic: (project:string,identity:string) => ipcRenderer.invoke('genesis:show-music',project,identity),
  saveSpeech: (identity:string) => ipcRenderer.invoke('genesis:save-speech',identity),
  showSpeech: (identity:string) => ipcRenderer.invoke('genesis:show-speech',identity),
  reportRequestIssue: (value:unknown) => ipcRenderer.invoke('genesis:request-issue',value),
  preferences: () => ipcRenderer.invoke('genesis:preferences'),
  setPreferences: (patch: unknown) => ipcRenderer.invoke('genesis:set-preferences',patch),
  onPreferences: (callback: (value: unknown)=>void) => {
    const listener = (_event: unknown, value: unknown)=>callback(value)
    ipcRenderer.on('genesis:preferences-changed',listener)
    return ()=>ipcRenderer.removeListener('genesis:preferences-changed',listener)
  },
  chooseOutputFolder: () => ipcRenderer.invoke('genesis:choose-output-folder'),
  chooseMaterialFolder: () => ipcRenderer.invoke('genesis:choose-material-folder'),
  about: () => ipcRenderer.invoke('genesis:about'),
  updateStatus: () => ipcRenderer.invoke('genesis:update-status'),
  checkUpdates: () => ipcRenderer.invoke('genesis:check-updates'),
  applyUpdate: () => ipcRenderer.invoke('genesis:apply-update'),
  openAppFolder: (target: 'logs'|'output') => ipcRenderer.invoke('genesis:open-app-folder',target),
  notificationTest: () => ipcRenderer.invoke('genesis:notification-test'),
  theme: () => ipcRenderer.invoke('genesis:theme'),
  setTheme: (theme: 'light' | 'dark') => ipcRenderer.invoke('genesis:set-theme', theme),
  connection: () => ipcRenderer.invoke('genesis:connection'),
  copyPrompt: (text: string) => ipcRenderer.invoke('genesis:copy-prompt', text),
  showResultPrompt:(projectId:string,resultId:string,language:'ko'|'en',theme:'light'|'dark')=>ipcRenderer.invoke('genesis:show-result-prompt',projectId,resultId,language,theme),
  importCutSource: (projectId:string,file?:File|string) => {
    const path=typeof file==='string'?file:file?webUtils.getPathForFile(file):undefined
    if(file&&!path)throw new Error('내 컴퓨터에 저장된 영상 파일을 선택하세요.')
    return ipcRenderer.invoke('genesis:import-cut-source',projectId,path)
  },
  importCutScript: (projectId:string,file?:File|string) => {
    const path=typeof file==='string'?file:file?webUtils.getPathForFile(file):undefined
    if(file&&!path)throw new Error('내 컴퓨터에 저장된 대본 파일을 선택하세요.')
    return ipcRenderer.invoke('genesis:import-cut-script',projectId,path)
  },
  importUpscaleMedia: (projectId: string, file?: File|string) => {
    const path = typeof file==='string'?file:file ? webUtils.getPathForFile(file) : undefined
    if (file && !path) throw new Error('내 컴퓨터에 저장된 원본 파일을 끌어놓아 주세요.')
    return ipcRenderer.invoke('genesis:import-upscale-media', projectId, path)
  },
  importMaterials: (projectId: string, files?: File[]|string[]) => {
    const paths = files?.map(file => typeof file==='string'?file:webUtils.getPathForFile(file))
    if (paths?.some(path => !path)) throw new Error('내 컴퓨터에 저장된 제작 자료를 끌어놓아 주세요.')
    return ipcRenderer.invoke('genesis:import-materials', projectId, paths)
  },
  importImage: (projectId: string, file?: File|string) => {
    const path = typeof file==='string'?file:file ? webUtils.getPathForFile(file) : undefined
    if (file && !path) throw new Error('내 컴퓨터에 저장된 사진 파일을 끌어놓아 주세요.')
    return ipcRenderer.invoke('genesis:import-image', projectId, path)
  },
  importImages: (projectId: string, files?: File[]|string[], referenceTag?: string) => {
    const paths = files?.map(file => typeof file==='string'?file:webUtils.getPathForFile(file))
    if (paths?.some(path => !path)) throw new Error('내 컴퓨터에 저장된 사진 파일을 선택하세요.')
    return ipcRenderer.invoke('genesis:import-images', projectId, paths, referenceTag)
  },
  importImageFolder:(projectId:string,path?:string,recursive=false)=>ipcRenderer.invoke('genesis:import-image-folder',projectId,path,recursive),
  saveResult: (projectId: string, resultId: string,detailed=false) => ipcRenderer.invoke('genesis:save-result', projectId, resultId,detailed),
  showResult: (projectId: string, resultId: string) => ipcRenderer.invoke('genesis:show-result', projectId, resultId),
})
