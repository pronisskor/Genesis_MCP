import { app, dialog, ipcMain, shell, nativeTheme, type BrowserWindow } from 'electron'
import path from 'node:path'
import { McpBackendProcess } from './mcp-service.js'
import { mcpPaths, MCP_PRODUCT } from './mcp-context.js'
import {registerMcpSetup} from './mcp-setup.js'
import {waitForBackend} from './mcp-readiness.js'
import { createWindow } from './window.js'
import { showStartup } from './startup.js'
import { registerWindowActivation } from './window-activation.js'
import { registerFiles } from './files.js'
import { registerMusicFiles } from './music-files.js'
import { registerClipboard } from './clipboard.js'
import { registerH3ReferenceActions } from './h3-reference-actions.js'
import { readTheme, writeTheme } from './appearance.js'
import { readPreferences, writePreferences } from './preferences.js'
import { registerAppSettings } from './app-settings.js'
import {registerClientDiagnostics} from './client-diagnostics.js'
import { updateContext, applyBeforeStartup, checkAfterLoaded, isolatedUpdateProbe, registerUpdateSettings, releaseUpdateConnections } from './github-updater.js'
import { createHash } from 'node:crypto'

app.setName(MCP_PRODUCT.name)
app.setAppUserModelId(MCP_PRODUCT.appId)
const backend = new McpBackendProcess()
const startupAbort=new AbortController()
let quitting = false
let mainWindow: BrowserWindow | undefined
const updater = updateContext()
// Electron's lock is scoped to the installation, independently of project data.
const identityRoot=app.isPackaged?path.dirname(app.getPath('exe')):app.getAppPath()
const identityKey=createHash('sha256').update(identityRoot.toLowerCase()).digest('hex').slice(0,24)
app.setPath('userData',path.join(process.env.LOCALAPPDATA||app.getPath('appData'),'GenesisMCP',identityKey,'electron-gui'))
const primary = app.requestSingleInstanceLock()
if (!primary) app.exit(0)
if (primary) registerWindowActivation(app, () => mainWindow)
app.whenReady().then(async () => {
  try {
    if (!primary) return
    if (updater) {
      const action = await applyBeforeStartup(updater)
      if (action === 'exit') { app.exit(0); return }
      if (action === 'blocked') {
        dialog.showErrorBox('Genesis 업데이트 확인', '업데이트 파일 복구를 확인해 주세요. 설치별 GenesisUpdates 상태와 백업이 보존되어 있습니다.')
        app.exit(1); return
      }
    }
    if (await isolatedUpdateProbe()) return
    const paths = mcpPaths()
    app.setPath('userData', path.join(paths.root,'electron-gui'))
    const preferences = readPreferences(paths.root)
    nativeTheme.themeSource = preferences.theme
    let theme = nativeTheme.shouldUseDarkColors ? 'dark' as const : 'light' as const
    const window = createWindow(theme)
    window.setTitle(MCP_PRODUCT.name)
    window.on('page-title-updated',event=>event.preventDefault())
    mainWindow = window
    window.once('closed', () => { startupAbort.abort();if (mainWindow === window) mainWindow = undefined })
    await showStartup(window, app.getAppPath(), theme, preferences.language)
    if (quitting || window.isDestroyed()) return
    if (quitting || window.isDestroyed()) return
    const connection = await backend.start(paths)
    if (quitting || window.isDestroyed()) return
    ipcMain.handle('genesis:connection', () => connection)
    registerMcpSetup(window,mcpPaths,connection,{openProgram:async()=>{
      const status=await backend.status()
      if(!status?.backend_ready||status.state==='draining')throw Error(status?.backend_error?'실행환경을 시작하지 못했습니다. 프로그램을 다시 실행해 주세요.':status?.setup_required?'기본 실행환경을 먼저 준비해 주세요.':'프로그램을 준비하고 있습니다. 잠시 기다려 주세요.')
      await window.loadFile(path.join(app.getAppPath(),'dist','index.html'))
    }})
    registerAppSettings(window, paths.root, connection)
    registerUpdateSettings(window, updater)
    registerClientDiagnostics(window,paths.root,ipcMain)
    ipcMain.handle('genesis:theme', event => {
      if (event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame) throw new Error('앱에서 설정을 열어주세요.')
      return nativeTheme.shouldUseDarkColors ? 'dark' : 'light'
    })
    ipcMain.handle('genesis:set-theme', (event, value: unknown) => {
      if (event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame) throw new Error('앱에서 설정을 변경해 주세요.')
      try { theme = writeTheme(paths.root, value); writePreferences(paths.root,{theme}) }
      catch { throw new Error('화면 테마를 저장하지 못했습니다. 다시 선택해 주세요.') }
      nativeTheme.themeSource = theme
      window.setBackgroundColor(theme === 'dark' ? '#151821' : '#f7f8fc')
      return theme
    })
    registerClipboard(window)
    if (paths.releaseTrack === 'minimax-h3-16gb') registerH3ReferenceActions(window, paths.root)
    window.webContents.setWindowOpenHandler(({url}) => {
      const guides = new Set(['https://ltx.io/blog/ltx-2-3-prompt-guide',
        'https://github.com/Tongyi-MAI/Z-Image/blob/main/inference.py',
        'https://huggingface.co/Tongyi-MAI/Z-Image-Turbo'])
      if (guides.has(url)) void shell.openExternal(url)
      return {action:'deny'}
    })
    registerFiles(window, connection)
    registerMusicFiles(window, connection, paths.root)
    const preparation=await waitForBackend(()=>backend.status(),startupAbort.signal)
    if(quitting||window.isDestroyed())return
    if(preparation==='ready'&&!app.isPackaged&&process.env.GENESIS_UI_URL)await window.loadURL(process.env.GENESIS_UI_URL)
    else await window.loadFile(path.join(app.getAppPath(),'dist',preparation==='ready'?'index.html':'setup.html'))
    if (updater && !quitting) checkAfterLoaded(updater)
  } catch (error) {
    if (quitting) return
    dialog.showErrorBox('Genesis 시작 실패', error instanceof Error ? error.message : String(error))
    app.quit()
  }
})
app.on('window-all-closed', () => app.quit())
app.on('before-quit', event => {
  if (quitting) return
  event.preventDefault()
  quitting = true
  startupAbort.abort()
  void releaseUpdateConnections().then(()=>backend.stop()).finally(() => app.quit())
})
