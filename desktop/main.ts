import { app, dialog, ipcMain, shell, nativeTheme, type BrowserWindow } from 'electron'
import path from 'node:path'
import { McpBackendProcess } from './mcp-service.js'
import { mcpPaths, mcpLaunchRoots, MCP_PRODUCT } from './mcp-context.js'
import {registerMcpSetup} from './mcp-setup.js'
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

app.setName(MCP_PRODUCT.name)
app.setAppUserModelId(MCP_PRODUCT.appId)
const backend = new McpBackendProcess()
let quitting = false
let shutdownComplete = false
let mainWindow: BrowserWindow | undefined
const updater = updateContext()
// Electron's lock is scoped to the installation, independently of project data.
const identityRoot=app.isPackaged?path.dirname(app.getPath('exe')):app.getAppPath()
const launchRoot=mcpLaunchRoots(identityRoot).root
app.setPath('userData',path.join(launchRoot,'electron-gui'))
const primary = app.requestSingleInstanceLock()
if (!primary) app.exit(0)
if (primary) registerWindowActivation(app, () => mainWindow)
app.whenReady().then(async () => {
  try {
    if (!primary) return
    const preferences = readPreferences(launchRoot)
    nativeTheme.themeSource = preferences.theme
    let theme = nativeTheme.shouldUseDarkColors ? 'dark' as const : 'light' as const
    const window = createWindow(theme)
    window.setTitle(MCP_PRODUCT.name)
    window.on('page-title-updated',event=>event.preventDefault())
    mainWindow = window
    window.once('closed', () => { if (mainWindow === window) mainWindow = undefined })
    const startup = (phase: 'preparing' | 'updating') => showStartup(window, app.getAppPath(), theme, preferences.language, phase)
    await startup('preparing')
    if (quitting || window.isDestroyed()) return
    if (updater) {
      let showingUpdate = false
      const action = await applyBeforeStartup(updater, async () => { await startup('updating'); showingUpdate = true })
      if (action === 'exit') { app.exit(0); return }
      if (quitting || window.isDestroyed()) return
      if (action === 'blocked') {
        await dialog.showMessageBox(window, {type:'error',title:'Genesis 업데이트 확인',
          message:'업데이트를 적용하지 못했습니다. Genesis를 다시 실행해 주세요.'})
        app.exit(1); return
      }
      if (showingUpdate) await startup('preparing')
    }
    if (quitting || window.isDestroyed()) return
    if (await isolatedUpdateProbe()) return
    const paths = mcpPaths()
    const connection = await backend.start(paths)
    if (quitting || window.isDestroyed()) return
    ipcMain.handle('genesis:connection', () => connection)
    registerMcpSetup(window,mcpPaths,connection)
    registerAppSettings(window, paths.root, connection)
    registerUpdateSettings(window, updater, connection)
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
    if(quitting||window.isDestroyed())return
    if(!app.isPackaged&&process.env.GENESIS_UI_URL)await window.loadURL(process.env.GENESIS_UI_URL)
    else await window.loadFile(path.join(app.getAppPath(),'dist','index.html'))
    if (updater && !quitting) checkAfterLoaded(updater, connection)
  } catch (error) {
    if (quitting) return
    dialog.showErrorBox('Genesis 시작 실패', error instanceof Error ? error.message : String(error))
    app.quit()
  }
})
app.on('window-all-closed', () => app.quit())
app.on('before-quit', event => {
  if (shutdownComplete) return
  event.preventDefault()
  if (quitting) return
  quitting = true
  void releaseUpdateConnections().finally(()=>backend.stop()).catch(error=>{
    console.error('Genesis 종료 확인 실패',error)
  }).finally(()=>{
    shutdownComplete = true
    app.quit()
  })
})
