import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'

export function installedReleaseTrack(resourcesRoot:string,packaged:boolean):string{
  if(!packaged)return 'base'
  const file=path.join(resourcesRoot,'update-release.json')
  if(!existsSync(file))return 'base'
  const value=JSON.parse(readFileSync(file,'utf8')) as {track?:unknown;releaseTrack?:unknown}
  const track=value.track??value.releaseTrack
  if(typeof track!=='string'||!/^[a-z][a-z0-9-]{0,31}$/.test(track))throw Error('Genesis 배포 계열 정보를 확인하세요.')
  return track
}

/** Optional package-local launch settings; explicit environment values win. */
export function installedLaunchRoots(configurationPath: string, fallbackRoot: string, environment: NodeJS.ProcessEnv = process.env) {
  let configuredRoot: string | undefined, configuredAddon: string | undefined
  if (existsSync(configurationPath)) {
    const config = JSON.parse(readFileSync(configurationPath, 'utf8')) as Record<string, unknown> | null
    if (!config || config.schema_version !== 1) throw new Error('Genesis 실행 연결 정보가 올바르지 않습니다.')
    for (const key of ['data_root', 'video_addon_root']) {
      if (config[key] !== undefined && (typeof config[key] !== 'string' || !config[key].trim())) {
        throw new Error('Genesis 실행 연결 경로가 올바르지 않습니다.')
      }
    }
    const directory = path.dirname(configurationPath)
    if (typeof config.data_root === 'string') configuredRoot = path.resolve(directory, config.data_root)
    if (typeof config.video_addon_root === 'string') configuredAddon = path.resolve(directory, config.video_addon_root)
  }
  return {
    root: environment.GENESIS_DATA_ROOT || configuredRoot || fallbackRoot,
    addonRoot: environment.GENESIS_VIDEO_ADDON_ROOT !== undefined ? environment.GENESIS_VIDEO_ADDON_ROOT || undefined : configuredAddon,
  }
}

/** Local installation data is prepared by Genesis, never by a renderer dialog. */
export function installedModelRoot(configurationPath: string, dataRoot: string): string {
  if (!existsSync(configurationPath)) return path.join(dataRoot, 'models')
  const config = JSON.parse(readFileSync(configurationPath, 'utf8')) as { schema_version?: number; model_root?: unknown }
  if (config.schema_version !== 1 || typeof config.model_root !== 'string' || !config.model_root.trim()) {
    throw new Error('Genesis 모델 연결 정보가 올바르지 않습니다.')
  }
  return path.resolve(path.dirname(configurationPath), config.model_root)
}

export function privatePython(appRoot: string, resourcesRoot: string, packaged: boolean): string {
  return packaged ? path.join(resourcesRoot, 'runtime', 'python.exe') : path.join(appRoot, 'build', 'genesis-runtime', 'python.exe')
}
