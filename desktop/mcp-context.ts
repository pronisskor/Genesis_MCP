import {app} from 'electron'
import {existsSync,readFileSync,realpathSync} from 'node:fs'
import {createHash} from 'node:crypto'
import path from 'node:path'
import {installedLaunchRoots,installedModelRoot} from './installation.js'
import {selectGenerationRuntime,type GenerationRuntimeContext} from './generation-runtime.js'
import {cutRuntimePaths} from './cut-edit-runtime.js'
import {recoverSetup} from './setup-recovery.js'

export const MCP_PRODUCT={name:'Genesis MCP',appId:'com.genesis.mcp',repository:'pronisskor/Genesis_MCP',releaseTrack:'minimax-h3-16gb'} as const
export function mcpLaunchRoots(installationRoot:string){
 installationRoot=realpathSync(installationRoot)
 const id=createHash('sha256').update(process.platform==='win32'?installationRoot.toLowerCase():installationRoot).digest('hex').slice(0,24)
 const base=process.env.LOCALAPPDATA||path.join(app.getPath('appData'),'..','Local')
 const legacyRoot=path.join(base,'GenesisMCP',id)
 const selected=path.join(path.dirname(installationRoot),'mcp-installation.json')
 const fallback=app.isPackaged?installedLaunchRoots(selected,legacyRoot,{}).root:legacyRoot
 const startup=path.join(installationRoot,'startup.json')
 const environment={...process.env,GENESIS_DATA_ROOT:process.env.GENESIS_MCP_DATA_ROOT,GENESIS_VIDEO_ADDON_ROOT:process.env.GENESIS_MCP_VIDEO_ADDON_ROOT}
 return {id,startup,...installedLaunchRoots(startup,fallback,environment)}
}

export function mcpPaths(){
 const installationRoot=realpathSync(app.isPackaged?path.dirname(app.getPath('exe')):app.getAppPath())
 const {id,startup,root,addonRoot}=mcpLaunchRoots(installationRoot)
 const setupApplying=recoverSetup(root)==='active'
 const configured=path.join(root,'setup','runtime.json'),runtimeConfiguration=existsSync(configured)?configured:startup
 // A live broker owns the brief publication transaction. Show setup and reuse
 // that service; only a dead owner may be recovered by this fresh window.
 const generationRuntime=setupApplying?undefined:selectGenerationRuntime(runtimeConfiguration,path.join(app.isPackaged?process.resourcesPath:installationRoot,'runtime','python.exe'))
 const common=generationRuntime?.mode==='common'&&existsSync(generationRuntime.python_executable)
 const installation=path.join(installationRoot,'installation.json')
 let serviceNode:{executable:string;sha256:string}|undefined
 const nodeConfiguration=path.join(root,'setup','node.json')
 if(existsSync(nodeConfiguration))serviceNode=JSON.parse(readFileSync(nodeConfiguration,'utf8')) as typeof serviceNode
 const updateRelease=app.isPackaged?path.join(process.resourcesPath,'update-release.json'):undefined
 if(updateRelease&&existsSync(updateRelease)){
  const value=JSON.parse(readFileSync(updateRelease,'utf8')) as {repository?:string}
  if(value.repository!==MCP_PRODUCT.repository)throw Error('Genesis MCP 전용 배포 파일을 사용하세요.')
 }
 return {root,dataRoot:root,installationRoot,installationId:id,packaged:app.isPackaged,resourcesRoot:app.isPackaged?process.resourcesPath:undefined,
  code:app.isPackaged?path.join(process.resourcesPath,'backend'):path.join(installationRoot,'backend'),
  python:common?generationRuntime!.python_executable:undefined,
  generationRuntime:common?generationRuntime:undefined,
  modelRoot:installedModelRoot(installation,root),addonRoot,releaseTrack:MCP_PRODUCT.releaseTrack,
  cut:cutRuntimePaths(installationRoot,process.resourcesPath,app.isPackaged),serviceNode,
  serviceLauncher:serviceNode?undefined:{mode:'electron' as const,executable:process.execPath}}
}
export type McpPaths=ReturnType<typeof mcpPaths>
export type McpRuntime=GenerationRuntimeContext

