import { app } from 'electron'
import { existsSync } from 'node:fs'
import path from 'node:path'
import { installedLaunchRoots, installedModelRoot, installedReleaseTrack, privatePython } from './installation.js'
import {cutRuntimePaths} from './cut-edit-runtime.js'
import { selectGenerationRuntime } from './generation-runtime.js'

export function genesisPaths() {
  const startup = app.isPackaged
    ? path.join(path.dirname(app.getPath('exe')), 'startup.json')
    : path.join(app.getAppPath(), 'workspace', 'startup.json')
  const { root, addonRoot } = installedLaunchRoots(startup, path.join(app.getPath('appData'), 'Genesis'))
  const code = app.isPackaged ? path.join(process.resourcesPath, 'backend') : path.join(app.getAppPath(), 'backend')
  const generationRuntime = selectGenerationRuntime(startup, privatePython(app.getAppPath(), process.resourcesPath, app.isPackaged))
  const python = generationRuntime.python_executable
  const installation = app.isPackaged
    ? path.join(path.dirname(app.getPath('exe')), 'installation.json')
    : path.join(app.getAppPath(), 'workspace', 'installation.json')
  const modelRoot = installedModelRoot(installation, root)
  if (!existsSync(python)) throw new Error('Genesis 실행환경이 준비되지 않았습니다.')
  return { root, code, python, generationRuntime, modelRoot, addonRoot, releaseTrack:installedReleaseTrack(process.resourcesPath,app.isPackaged), cut:cutRuntimePaths(app.getAppPath(),process.resourcesPath,app.isPackaged) }
}
