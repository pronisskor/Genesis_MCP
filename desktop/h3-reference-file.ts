import {lstat, readFile, realpath} from 'node:fs/promises'
import path from 'node:path'

export class H3ReferenceError extends Error {
  constructor(readonly code: 'invalid'|'missing'|'too-large'|'busy'|'failed') { super(code) }
}

// Atomic project manifests can be read without waiting for the backend's global
// project lock. Return only the selected input; never open result/video files.
export async function ownedH3Reference(dataRoot: string, projectId: unknown, index: unknown) {
  if (typeof projectId !== 'string' || !/^[a-zA-Z0-9_-]{1,100}$/.test(projectId) ||
      typeof index !== 'number' || !Number.isSafeInteger(index) || index < 0)
    throw new H3ReferenceError('invalid')
  const projects = await realpath(path.join(dataRoot, 'projects'))
  const projectRoot = path.join(projects, projectId)
  const inputs = path.join(projectRoot, 'inputs')
  const manifest = path.join(projectRoot, 'project.json')
  for (const directory of [projectRoot, inputs]) {
    const info = await lstat(directory)
    if (info.isSymbolicLink() || !info.isDirectory() || await realpath(directory) !== directory)
      throw new H3ReferenceError('invalid')
  }
  const manifestInfo = await lstat(manifest)
  if (!manifestInfo.isFile() || manifestInfo.isSymbolicLink()) throw new H3ReferenceError('invalid')
  const project = JSON.parse(await readFile(manifest, 'utf8'))
  const source = project.inputs?.[index]
  if (project.id !== projectId || typeof source !== 'string' || !path.isAbsolute(source) ||
      !/\.(png|jpe?g|webp)$/i.test(source) || await realpath(path.dirname(source)) !== inputs)
    throw new H3ReferenceError('invalid')
  const info = await lstat(source), resolved = await realpath(source)
  if (!info.isFile() || info.isSymbolicLink() || path.dirname(resolved) !== inputs)
    throw new H3ReferenceError('invalid')
  const name = project.input_metadata?.[source]?.name
  return {path: resolved, name: typeof name === 'string' && name ? name : path.basename(source), size: info.size}
}
