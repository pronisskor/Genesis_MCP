import {clipboard, ipcMain, nativeImage, shell, type BrowserWindow} from 'electron'
import {readFile} from 'node:fs/promises'
import {H3ReferenceError, ownedH3Reference} from './h3-reference-file.js'

export function registerH3ReferenceActions(window: BrowserWindow, dataRoot: string) {
  const channel = 'minigene:h3-reference-action'
  let working = false
  ipcMain.handle(channel, async (event, projectId: unknown, index: unknown, action: unknown, png?: unknown) => {
    if (event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame)
      return {ok: false, code: 'invalid'}
    if (typeof action !== 'string' || !['reveal', 'copy-image', 'copy-name', 'copy-path', 'image-bytes'].includes(action))
      return {ok: false, code: 'invalid'}
    if (working) return {ok: false, code: 'busy'}
    working = true
    try {
      const photo = await ownedH3Reference(dataRoot, projectId, index)
      if (action === 'reveal') shell.showItemInFolder(photo.path)
      else if (action === 'copy-name') clipboard.writeText(photo.name)
      else if (action === 'copy-path') clipboard.writeText(photo.path)
      else if (action === 'image-bytes') {
        if (photo.size > 100 * 1024 * 1024) throw new H3ReferenceError('too-large')
        const bytes = await readFile(photo.path)
        if (bytes.length > 100 * 1024 * 1024) throw new H3ReferenceError('too-large')
        return {ok: true, bytes: Uint8Array.from(bytes).buffer}
      } else {
        // Preserve the renderer's PNG conversion: Electron nativeImage cannot
        // decode WebP directly. Both legs verify this is an owned project input.
        if (!(png instanceof ArrayBuffer)) throw new H3ReferenceError('invalid')
        if (png.byteLength > 100 * 1024 * 1024) throw new H3ReferenceError('too-large')
        const bytes = Buffer.from(png)
        if (bytes.length < 24 || !bytes.subarray(0, 8).equals(Buffer.from([137,80,78,71,13,10,26,10])))
          throw new H3ReferenceError('invalid')
        const width = bytes.readUInt32BE(16), height = bytes.readUInt32BE(20)
        if (!width || !height || width * height > 1e8) throw new H3ReferenceError('too-large')
        const image = nativeImage.createFromBuffer(bytes)
        if (image.isEmpty()) throw new H3ReferenceError('failed')
        clipboard.writeImage(image)
      }
      return {ok: true}
    } catch (error) {
      const code = error instanceof H3ReferenceError ? error.code :
        error && typeof error === 'object' && 'code' in error && ['ENOENT','ENOTDIR'].includes(String(error.code)) ? 'missing' : 'failed'
      return {ok: false, code}
    } finally { working = false }
  })
  window.once('closed', () => ipcMain.removeHandler(channel))
}
