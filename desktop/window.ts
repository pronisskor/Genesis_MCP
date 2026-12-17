import { BrowserWindow } from 'electron'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { registerEditMenu } from './edit-menu.js'
import type { Theme } from './appearance.js'

export function createWindow(theme: Theme = 'light') {
  const directory = path.dirname(fileURLToPath(import.meta.url))
  const window = new BrowserWindow({ width: 1360, height: 900, minWidth: 1000, minHeight: 700, backgroundColor: theme === 'dark' ? '#151821' : '#f7f8fc',
    title: 'Genesis', show: false, webPreferences: { preload: path.join(directory, 'preload.cjs'), contextIsolation: true, nodeIntegration: false, sandbox: true } })
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  window.webContents.on('will-navigate', event => event.preventDefault())
  registerEditMenu(window)
  window.once('ready-to-show', () => window.show())
  return window
}
