import {createHash} from 'node:crypto'
import {createReadStream} from 'node:fs'
import {lstat, open, unlink, type FileHandle} from 'node:fs/promises'
import path from 'node:path'

export function defaultResultName(result: {path:string;metadata?:Record<string,unknown>}): string {
  const basename = result.path.split(/[\\/]/).at(-1) || ''
  if (!basename || basename === '.' || basename === '..') throw new Error('결과 파일 이름을 확인하세요.')
  const stored = result.metadata?.result_name
  return typeof stored === 'string' && stored === basename ? stored : basename
}

async function sameContents(destination:string, bytes:Uint8Array):Promise<boolean> {
  const info = await lstat(destination)
  if (!info.isFile() || info.size !== bytes.byteLength) return false
  const hash = createHash('sha256')
  for await (const chunk of createReadStream(destination)) hash.update(chunk)
  return hash.digest('hex') === createHash('sha256').update(bytes).digest('hex')
}

export async function saveResultBytes(destination:string, bytes:Uint8Array,
  write:(handle:FileHandle, bytes:Uint8Array)=>Promise<void> = (handle, data)=>handle.writeFile(data)
):Promise<'created'|'existing'> {
  if (path.resolve(destination).length > 259 || path.basename(destination).length > 255) {
    throw new Error('결과 저장 경로가 너무 깁니다. 더 짧은 저장 폴더를 선택하세요.')
  }
  let handle:FileHandle
  try {
    handle = await open(destination, 'wx')
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'EEXIST') throw error
    if (await sameContents(destination, bytes)) return 'existing'
    throw new Error('같은 이름의 다른 파일이 있습니다. 다른 이름이나 저장 폴더를 선택하세요.')
  }
  const owned = await handle.stat()
  try {
    await write(handle, bytes)
    await handle.close()
    return 'created'
  } catch (error) {
    await handle.close().catch(()=>{})
    const current = await lstat(destination).catch(()=>null)
    if (current?.isFile() && current.dev === owned.dev && current.ino === owned.ino) {
      await unlink(destination)
    }
    throw error
  }
}
