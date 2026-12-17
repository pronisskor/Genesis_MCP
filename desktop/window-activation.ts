import type { App, BrowserWindow } from 'electron'

/** Reuse the main window; a relaunch must never create another backend or view. */
export function registerWindowActivation(application: App, mainWindow: () => BrowserWindow | undefined) {
  const reveal = () => {
    const window = mainWindow()
    if (!window || window.isDestroyed()) return
    if (window.isMinimized()) window.restore()
    window.show()
    window.focus()
  }
  application.on('second-instance', reveal)
  application.on('activate', reveal)
}
