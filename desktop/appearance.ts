import fs from 'node:fs'
import path from 'node:path'
import { randomUUID } from 'node:crypto'

export type Theme = 'light' | 'dark'
export function isTheme(value: unknown): value is Theme {
  return value === 'light' || value === 'dark'
}
export function readTheme(root: string): Theme {
  try {
    const value: unknown = JSON.parse(fs.readFileSync(path.join(root, 'appearance.json'), 'utf8'))
    const theme = value && typeof value === 'object' ? (value as {theme?: unknown}).theme : undefined
    return isTheme(theme) ? theme : 'light'
  } catch (error) {
    if (error instanceof SyntaxError || (error as NodeJS.ErrnoException).code === 'ENOENT') return 'light'
    throw error
  }
}
export function writeTheme(root: string, value: unknown): Theme {
  if (!isTheme(value)) throw new Error('라이트 또는 다크를 선택해 주세요.')
  fs.mkdirSync(root, {recursive: true})
  const temporary = path.join(root, `.appearance-${randomUUID()}.tmp`)
  try {
    fs.writeFileSync(temporary, JSON.stringify({theme: value}) + '\n', {encoding: 'utf8', flag: 'wx'})
    fs.renameSync(temporary, path.join(root, 'appearance.json'))
  } finally {
    fs.rmSync(temporary, {force: true})
  }
  return value
}
