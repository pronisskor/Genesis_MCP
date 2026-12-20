import { BrowserWindow, dialog, ipcMain, shell } from 'electron'
import {existsSync} from 'node:fs'
import {lstat,readdir,realpath} from 'node:fs/promises'
import path from 'node:path'
import {createHash} from 'node:crypto'
import type { Connection } from './backend-process.js'
import {defaultResultName, saveResultBytes} from './result-save.js'
import {registerResultPrompt} from './result-prompt.js'
import {registerSpeechFiles} from './speech-files.js'

export function registerFiles(window: BrowserWindow, connection: Connection) {
  registerSpeechFiles(window,connection)
  registerResultPrompt(window,connection)
  const safe = (value: string) => { if (!/^[a-zA-Z0-9_-]{1,100}$/.test(value)) throw new Error('잘못된 결과 ID'); return value }
  const headers = { 'X-Genesis-Token': connection.token }
  ipcMain.handle('genesis:choose-material-folder',async event=>{
    if(event.sender!==window.webContents||event.senderFrame!==window.webContents.mainFrame)throw new Error('앱에서 자료 폴더를 선택하세요.')
    const choice=await dialog.showOpenDialog(window,{title:'사진·프롬프트 폴더 선택 (하위 폴더 포함)',properties:['openDirectory']})
    return choice.canceled?null:choice.filePaths[0]
  })
  ipcMain.handle('genesis:import-image-folder',async(event,projectId:string,selectedPath?:string,recursive=false)=>{
    if(event.sender!==window.webContents||event.senderFrame!==window.webContents.mainFrame)throw new Error('앱에서 사진 폴더를 가져오세요.')
    const id=safe(projectId)
    if(typeof recursive!=='boolean')throw new Error('하위 폴더 포함 여부를 확인하세요.')
    if(selectedPath===undefined){const choice=await dialog.showOpenDialog(window,{properties:['openDirectory']});if(choice.canceled)return null;selectedPath=choice.filePaths[0]}
    if(typeof selectedPath!=='string'||!path.isAbsolute(selectedPath))throw new Error('사진 폴더의 전체 경로를 지정하세요.')
    const root=await realpath(selectedPath),info=await lstat(root)
    if(!info.isDirectory()||info.isSymbolicLink())throw new Error('사진 폴더를 확인하세요.')
    const sources:string[]=[]
    async function collect(folder:string){
      for(const entry of await readdir(folder,{withFileTypes:true})){
        if(entry.isSymbolicLink())continue
        const source=path.join(folder,entry.name)
        if(entry.isFile()&&/\.(png|jpe?g|webp)$/i.test(entry.name))sources.push(source)
        else if(recursive&&entry.isDirectory())await collect(source)
      }
    }
    await collect(root)
    sources.sort((a,b)=>path.relative(root,a).localeCompare(path.relative(root,b),'en',{numeric:true,sensitivity:'base'}))
    if(!sources.length)throw new Error('폴더에 PNG·JPG·WebP 사진이 없습니다.')
    const paths:string[]=[];let project:unknown
    for(let offset=0;offset<sources.length;offset+=500){
      const response=await fetch(`${connection.baseUrl}/projects/${id}/inputs/batch`,{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify({paths:sources.slice(offset,offset+500)})})
      const saved=await response.json()
      if(!response.ok)throw new Error((typeof saved.detail==='string'?saved.detail:'사진 폴더를 가져오지 못했습니다.')+(paths.length?` (${paths.length}장은 이미 보관되었습니다.)`:''))
      paths.push(...saved.paths);project=saved.project
    }
    return {paths,project,source_count:sources.length}
  })
  for (const kind of ['source','script'] as const) {
    ipcMain.handle(`genesis:import-cut-${kind}`, async (event, projectId:string, selectedPath?:string) => {
      if(event.sender!==window.webContents||event.senderFrame!==window.webContents.mainFrame)throw new Error('앱에서 컷 편집 자료를 가져오세요.')
      const id=safe(projectId),extensions=kind==='source'?['mp4','mov','mkv','webm','avi','m4v']:['txt','md']
      if(selectedPath===undefined){
        const choice=await dialog.showOpenDialog(window,{properties:['openFile'],filters:[{name:kind==='source'?'원본 영상':'참고 대본',extensions}]})
        if(choice.canceled)return null
        selectedPath=choice.filePaths[0]
      }
      if(typeof selectedPath!=='string'||!extensions.includes(selectedPath.split('.').at(-1)?.toLowerCase()||''))throw new Error('지원하는 영상 또는 TXT·MD 파일을 선택하세요.')
      const response=await fetch(`${connection.baseUrl}/projects/${id}/cut/${kind==='source'?'sources':'scripts'}`,{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify({path:selectedPath})})
      const value=await response.json()
      if(!response.ok)throw new Error(typeof value.detail==='string'?value.detail:'컷 편집 자료를 가져오지 못했습니다.')
      return value
    })
  }
  ipcMain.handle('genesis:import-upscale-media', async (event, projectId: string, path?: string) => {
    if (event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame) throw new Error('앱에서 원본을 가져와 주세요.')
    const id = safe(projectId)
    if (path === undefined) {
      const result = await dialog.showOpenDialog(window, { properties: ['openFile'], filters: [{ name: '이미지와 영상', extensions: ['png', 'jpg', 'jpeg', 'webp', 'bmp', 'tif', 'tiff', 'mp4', 'mov', 'mkv', 'webm', 'avi', 'm4v'] }] })
      if (result.canceled) return null
      path = result.filePaths[0]
    }
    if (typeof path !== 'string' || !/\.(png|jpe?g|webp|bmp|tiff?|mp4|mov|mkv|webm|avi|m4v)$/i.test(path)) throw new Error('지원하는 이미지 또는 영상 파일을 선택하세요.')
    const response = await fetch(`${connection.baseUrl}/projects/${id}/upscale/media`, { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ path }) })
    const value = await response.json()
    if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail : '원본을 가져오지 못했습니다.')
    return value
  })
  ipcMain.handle('genesis:import-materials', async (event, projectId: string, paths?: string[]) => {
    if (event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame) throw new Error('앱에서 자료를 추가해 주세요.')
    const id = safe(projectId)
    if (paths === undefined) {
      const choice = await dialog.showOpenDialog(window, { properties: ['openFile', 'multiSelections'], filters: [{ name: '제작 자료', extensions: ['zip', 'txt', 'md', 'png', 'jpg', 'jpeg', 'webp'] }] })
      if (choice.canceled) return null
      paths = choice.filePaths
    }
    if (!Array.isArray(paths) || paths.length < 1 || paths.length > 8 || paths.some(path => typeof path !== 'string' || !/\.(zip|txt|md|png|jpe?g|webp)$/i.test(path))) throw new Error('사진·TXT·MD·ZIP 자료를 한 번에 8개까지 선택해 주세요.')
    const response = await fetch(`${connection.baseUrl}/projects/${id}/materials`, { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ paths }) })
    const saved = await response.json()
    if (!response.ok) throw new Error(typeof saved.detail === 'string' ? saved.detail : '제작 자료를 가져오지 못했습니다.')
    return saved
  })
  ipcMain.handle('genesis:import-image', async (_event, projectId: string, path?: string) => {
    const id = safe(projectId)
    if (path === undefined) {
      const result = await dialog.showOpenDialog(window, { properties: ['openFile'], filters: [{ name: '사진', extensions: ['png', 'jpg', 'jpeg', 'webp'] }] })
      if (result.canceled) return null
      path = result.filePaths[0]
    }
    if (typeof path !== 'string' || !/\.(png|jpe?g|webp)$/i.test(path)) throw new Error('PNG, JPG, JPEG, WebP 사진을 선택해 주세요.')
    const response = await fetch(`${connection.baseUrl}/projects/${id}/inputs`, {
      method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ path })
    })
    const saved = await response.json() as { path: string; detail?: string }
    if (!response.ok) throw new Error(typeof saved.detail === 'string' ? saved.detail : '사진을 가져오지 못했습니다.')
    return saved.path
  })
  ipcMain.handle('genesis:import-images', async (event, projectId: string, paths?: string[], referenceTag?: string) => {
    if (event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame) throw new Error('앱에서 사진을 추가해 주세요.')
    if (referenceTag!==undefined&&!['CHAR','BG','PROP'].includes(referenceTag)) throw new Error('레퍼런스 사진 표식을 확인하세요.')
    const id = safe(projectId)
    if (paths === undefined) {
      const choice = await dialog.showOpenDialog(window, { properties: ['openFile', 'multiSelections'], filters: [{ name: '사진', extensions: ['png', 'jpg', 'jpeg', 'webp'] }] })
      if (choice.canceled) return null
      paths = choice.filePaths
    }
    if (!Array.isArray(paths) || !paths.length || paths.length > 500 || paths.some(path => typeof path !== 'string' || !/\.(png|jpe?g|webp)$/i.test(path))) throw new Error('PNG, JPG, JPEG, WebP 사진을 1~500장 선택해 주세요.')
    const response = await fetch(`${connection.baseUrl}/projects/${id}/inputs/batch`, {
      method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ paths, h3_reference_tag: referenceTag })
    })
    const saved = await response.json()
    if (!response.ok) throw new Error(typeof saved.detail === 'string' ? saved.detail : '사진을 가져오지 못했습니다.')
    return saved
  })
  ipcMain.handle('genesis:save-result', async (event, projectId: string, resultId: string,detailed=false) => {
    if (event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame) throw new Error('앱에서 결과를 저장하세요.')
    if(typeof detailed!=='boolean')throw new Error('결과 저장 요청을 확인하세요.')
    const base = `${connection.baseUrl}/projects/${safe(projectId)}/results`
    const listing = await fetch(base, {headers})
    if (!listing.ok) throw new Error('저장할 결과를 찾을 수 없습니다.')
    const records = await listing.json() as {id:string;path:string;sha256:string;metadata?:Record<string,unknown>}[]
    const result = records.find(record=>record.id===safe(resultId))
    if (!result) throw new Error('저장할 결과를 찾을 수 없습니다.')
    const name = defaultResultName(result)
    const ext = path.extname(name).slice(1).toLowerCase()
    if (!['png','mp4'].includes(ext)) throw new Error('지원하는 결과 파일 형식이 아닙니다.')
    const choice = await dialog.showSaveDialog(window, { defaultPath:name, filters: [{ name: '생성 결과', extensions: [ext] }] })
    if (choice.canceled || !choice.filePath) return false
    if (path.extname(choice.filePath).toLowerCase() !== `.${ext}`) throw new Error(`결과 파일 확장자는 .${ext}로 저장하세요.`)
    const response = await fetch(`${base}/${safe(resultId)}/file`, {headers})
    if (!response.ok) throw new Error('저장할 결과를 찾을 수 없습니다.')
    const bytes = Buffer.from(await response.arrayBuffer())
    if (createHash('sha256').update(bytes).digest('hex') !== result.sha256) throw new Error('보관된 결과 파일 내용이 변경되어 저장하지 않았습니다.')
    await saveResultBytes(choice.filePath, bytes)
    return detailed?{path:choice.filePath,sha256:result.sha256,size_bytes:bytes.byteLength}:true
  })
  ipcMain.handle('genesis:show-result', async (_event, projectId: string, resultId: string) => {
    const response = await fetch(`${connection.baseUrl}/projects/${safe(projectId)}/results`, { headers })
    const results = await response.json() as { id: string; path: string; metadata?:{export_path?:string} }[]
    const result = results.find(value => value.id === safe(resultId))
    if (!result) throw new Error('결과를 찾을 수 없습니다.')
    const exported=result.metadata?.export_path
    shell.showItemInFolder(exported&&existsSync(exported)?exported:result.path)
  })
}
