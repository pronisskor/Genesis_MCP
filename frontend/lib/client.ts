import type { VideoModel } from './video-models'
import type { components } from '../generated/api'
import {UiError} from './i18n'
import {beginRequest,recordRequestFailure,recordRequestSuccess,clearProjectRequestIssues,requestOperation,type RequestDiagnostic} from './request-status'
import type { CutRequest, CutSource, CutScript } from './cut-edit'
import {jsonWithProgress} from './json-progress'

type OptionalH3Fields = 'h3_first_pass_steps'|'h3_refine_steps'|'h3_randomize_seed'|'h3_audio_reference_ids'|'h3_reference_size_overrides'
export type VideoRequest = Omit<Required<components['schemas']['VideoRequest']>, OptionalH3Fields> & Pick<components['schemas']['VideoRequest'], OptionalH3Fields> & { resolution: ResolutionRequest }
export type VideoContinuationRequest = Required<components['schemas']['VideoContinuationRequest']>
export type ImageRequest = Required<components['schemas']['ImageRequest']>
export type UpscaleRequest = Required<components['schemas']['UpscaleRequest']>
export type MediaInfo = components['schemas']['MediaInfo']
export type H3ReferenceTag = 'CHAR'|'BG'|'PROP'
export type ImportPhotos = (files?:File[], referenceTag?:H3ReferenceTag)=>Promise<string[]>
export type ResolutionRequest = Required<components['schemas']['ResolutionRequest']>
export type ResolutionPlan = components['schemas']['ResolutionPlan']
export type ProjectRecord = Omit<Required<components['schemas']['ProjectRecord']>, 'requests'> & { requests: Partial<{ video: VideoRequest; image: ImageRequest; upscale: UpscaleRequest; cut: CutRequest; model_drafts:Partial<Record<'video'|'image',Record<string,Record<string,unknown>>>> }> }
export type JobSnapshot = components['schemas']['JobSnapshot'] & {requested_at?:string|null;elapsed_seconds?:number|null;saved_at?:string|null}
export type ResourceSnapshot = components['schemas']['ResourceSnapshot']
export type ResultRecord = components['schemas']['ResultRecord']
export type Settings = components['schemas']['AppSettings']
export type QueueRecord = components['schemas']['QueueRecord']
export type QueueItem = components['schemas']['QueueItem']
export type ConnectionPublic = components['schemas']['ConnectionPublic']
export type ConnectionInput = Omit<components['schemas']['ConnectionInput'],'clear_key'> & {clear_key?:boolean}
export type ModelCatalog = Omit<components['schemas']['ModelCatalog'],'models'> & {models:Required<components['schemas']['ModelOption']>[]}
export type LoginState = components['schemas']['LoginState']
export type PromptResult = components['schemas']['PromptResult']
export type ChatView = Omit<components['schemas']['ChatView'],'project'|'conversation'> & {project:ProjectRecord;conversation:Omit<components['schemas']['Conversation'],'messages'> & {messages:components['schemas']['ChatMessage'][]}}
export interface Health { status: string; backend_ready?:boolean;backend_starting?:boolean;setup_required?:boolean;backend_error?:boolean; image_ready: boolean; video_ready: boolean; video_models?: VideoModel[]; release_track?:string; image_engines?:{id:string;label:string;ready:boolean;reason?:string}[] }
export interface Connection { baseUrl: string; token: string }
export type McpEditPlan={schema_version:1;project_id:string;revision:number;intent?:string;viewport:{width:number;height:number};fps:number;clips:{id:string;asset_id:string;in:number;out:number;timeline_start:number;volume:number;layout:'contain'|'cover'}[];captions:{id:string;start:number;end:number;text:string}[];music:{asset_id:string;timeline_start:number;in:number;out:number;volume:number}[];output:{name:string;format:'mp4'}}
export function mcpEditingUrl(route:string):string {
  if(!connection)throw new UiError('Genesis 서비스가 연결되지 않았습니다.')
  const url=new URL('/mcp-editing/'+route,connection.baseUrl);url.searchParams.set('token',connection.token);return url.href
}
export type Theme = 'light' | 'dark'
export interface AppPreferences {language:'ko'|'en';theme:Theme|'system';zoom:number;notifications:{completed:boolean;failed:boolean;sound:boolean}}
export interface UpdateStatus {currentVersion:string;state:'not_checked'|'checking'|'current'|'available'|'downloading'|'downloaded'|'not_published'|'authentication_required'|'failed'|'development'|'disabled';availableVersion:string|null;canCheck:boolean;progress?:number|null;detail?:string|null}
export interface AboutInfo {version:string;buildTime:string|null;releaseTrack?:string|null;buildId?:string|null;licenses:string;logs:string;notificationSupported:boolean;notificationDelivery:string}
export type MaterialFile = {id:string;name:string;kind:'image'|'document';reference?:string;size_bytes:number}
export type Material = {id:string;name:string;created_at:string;files:MaterialFile[];skipped:string[]}
export interface Bridge {
  mcpSetup?(request:Record<string,unknown>):Promise<unknown>
  saveMusic?(projectId:string,id:string,kind:'wav'|'mp3'):Promise<boolean>
  showMusic?(projectId:string,id:string):Promise<void>
  reportRequestIssue?(value:RequestDiagnostic):Promise<void>
  preferences():Promise<AppPreferences>
  setPreferences(patch:Partial<AppPreferences>):Promise<AppPreferences>
  onPreferences(callback:(value:AppPreferences)=>void):()=>void
  chooseOutputFolder():Promise<string|null>
  chooseMaterialFolder():Promise<string|null>
  about():Promise<AboutInfo>
  updateStatus():Promise<UpdateStatus>
  checkUpdates():Promise<UpdateStatus>
  applyUpdate():Promise<{action:string;version?:string}>
  openAppFolder(target:'logs'|'output'):Promise<void>
  notificationTest():Promise<{supported:boolean;delivery:string}>
  theme(): Promise<Theme>
  setTheme(theme: Theme): Promise<Theme>
  connection(): Promise<Connection>
  copyPrompt(text: string): Promise<void>
  showResultPrompt?(projectId:string,resultId:string,language:'ko'|'en',theme:Theme):Promise<void>
  importImage(projectId: string, file?: File|string): Promise<string | null>
  importImages(projectId: string, files?: File[]|string[], referenceTag?:H3ReferenceTag): Promise<{paths:string[];project:ProjectRecord}|null>
  importImageFolder(projectId:string,path?:string,recursive?:boolean):Promise<{paths:string[];project:ProjectRecord;source_count:number}|null>
  importUpscaleMedia(projectId: string, file?: File|string): Promise<MediaInfo | null>
  importCutSource(projectId: string, file?: File|string): Promise<CutSource | null>
  importCutScript(projectId: string, file?: File|string): Promise<CutScript | null>
  importMaterials(projectId: string, files?: File[]|string[]): Promise<Material[] | null>
  saveResult(projectId: string, resultId: string,detailed?:boolean): Promise<boolean|{path:string;sha256:string;size_bytes:number}>
  saveSpeech?(audioId: string): Promise<boolean>
  showSpeech?(audioId: string): Promise<void>
  showResult(projectId: string, resultId: string): Promise<void>
}
declare global { interface Window { genesis?: Bridge } }

let connection: Connection | undefined
export async function connect(): Promise<void> {
  if (window.genesis) connection = await window.genesis.connection()
  else {
    // An explicit local development connection; no installed-app address is assumed.
    const query = new URLSearchParams(location.search)
    const baseUrl = query.get('backend'), token = query.get('session')
    if (!baseUrl || !token || !/^http:\/\/127\.0\.0\.1:\d+$/.test(baseUrl)) throw new UiError('Genesis 서비스 연결이 필요합니다.')
    connection = { baseUrl, token }
  }
}
interface ProjectDeletion {
  done:Promise<boolean>;finish:(deleted:boolean)=>void;deleted:boolean;request?:Promise<unknown>
}
const projectDeletions=new Map<string,ProjectDeletion>()
export function markProjectDeleted(projectId:string){
  const current=projectDeletions.get(projectId)
  if(current){current.deleted=true;current.finish(true)}
  else projectDeletions.set(projectId,{done:Promise.resolve(true),finish(){},deleted:true})
  clearProjectRequestIssues(projectId)
}
function projectRequestWait(projectId:string|undefined,deleting:boolean){
  const current=projectId?projectDeletions.get(projectId):undefined
  if(current?.deleted)throw Object.assign(new Error(''),{reportedGlobally:true})
  return deleting?undefined:current?.done
}
export function api<T>(route: string, body?: unknown, method?: string, signal?: AbortSignal, progress?:(fraction:number)=>void): Promise<T> {
  const match=method==='DELETE'?route.match(/^\/projects\/([^/?]+)$/):null
  if(!match)return request<T>(route,body,method,signal,progress)
  const projectId=match[1],current=projectDeletions.get(projectId)
  if(current?.request)return current.request as Promise<T>
  if(current?.deleted)return Promise.resolve({deleted:true,project_id:projectId} as T)
  let finish!:(deleted:boolean)=>void
  const state:ProjectDeletion={done:new Promise<boolean>(resolve=>{finish=resolve}),finish:value=>finish(value),deleted:false}
  projectDeletions.set(projectId,state)
  const deletion=request<T>(route,body,method,signal).then(value=>{markProjectDeleted(projectId);return value},error=>{
    if(state.deleted)return {deleted:true,project_id:projectId} as T
    throw error
  }).finally(()=>{
    state.finish(state.deleted)
    if(!state.deleted&&projectDeletions.get(projectId)===state)projectDeletions.delete(projectId)
  })
  state.request=deletion
  return deletion
}
async function request<T>(route: string, body?: unknown, method?: string, signal?: AbortSignal, progress?:(fraction:number)=>void): Promise<T> {
  if (!connection) throw new UiError('Genesis 서비스가 연결되지 않았습니다.')
  const verb=method || (body === undefined ? 'GET' : 'POST'),key=verb+' '+route.split('?')[0],serial=beginRequest(key),operation=requestOperation(route,verb)
  const report=(value:RequestDiagnostic|null)=>{if(value)void window.genesis?.reportRequestIssue?.(value).catch(()=>{})}
  const path=route.split('?')[0],projectId=path.match(/^\/projects\/([^/]+)(?:\/|$)/)?.[1],deleting=verb==='DELETE'&&path===`/projects/${projectId}`
  const failed=async(kind:'network'|'http'|'response',status=0,detail='')=>{
    for(let pending;pending=projectRequestWait(projectId,deleting);)await pending
    const error=recordRequestFailure(key,serial,operation,kind,status,detail);report(error.diagnostic);return error
  }
  for(let pending;pending=projectRequestWait(projectId,deleting);)await pending
  const raw=body instanceof FormData||body instanceof Blob
  let response:Response
  try{response = await fetch(connection.baseUrl + route, { method: verb,
    headers: { 'X-Genesis-Token': connection.token, ...(body === undefined || raw ? {} : { 'Content-Type': 'application/json' }) },
    body: raw ? body : body === undefined ? undefined : JSON.stringify(body), signal })}
  catch(error){if(signal?.aborted)throw error;throw await failed('network')}
  let value
  try{value=await jsonWithProgress(response,progress)}catch(error){if(signal?.aborted)throw error;throw await failed('response',response.status)}
  for(let pending;pending=projectRequestWait(projectId,deleting);)await pending
  if (!response.ok) {
    const failure=value as {detail?:string|{message?:string};error?:{message?:string}}|null
    const detail=failure&&typeof failure==='object'?(typeof failure.detail==='string'?failure.detail:typeof failure.detail?.message==='string'?failure.detail.message:failure.error?.message):undefined
    throw await failed('http',response.status,typeof detail==='string'?detail:'')
  }
  report(recordRequestSuccess(key,serial))
  return value as T
}
export function apiForm<T>(route: string, body: FormData): Promise<T> {
  return api<T>(route, body)
}
export function speechAudioUrl(id: string, download=false): string {
  if (!connection) return ''
  return `${connection.baseUrl}/tts/audio/${encodeURIComponent(id)}${download?'/download':''}?token=${encodeURIComponent(connection.token)}`
}
export function resultThumbnailUrl(projectId:string,result:ResultRecord):string {
  const original=resultUrl(projectId,result.id)
  return original?original.replace('/file?', '/thumbnail?')+'&v='+encodeURIComponent(result.sha256):''
}
export function resultUrl(projectId: string, resultId: string): string {
  if (!connection) return ''
  return `${connection.baseUrl}/projects/${projectId}/results/${resultId}/file?token=${encodeURIComponent(connection.token)}`
}
export function inputUrl(projectId: string, index: number): string {
  if (!connection) return ''
  return `${connection.baseUrl}/projects/${projectId}/inputs/${index}/file?token=${encodeURIComponent(connection.token)}`
}
export function referenceUrl(projectId:string,id:string,full=false):string{
  if(!connection)return ''
  return `${connection.baseUrl}/projects/${projectId}/references/${encodeURIComponent(id)}/${full?'file':'thumbnail'}?token=${encodeURIComponent(connection.token)}`
}
export function upscaleMediaUrl(projectId: string, sourceId: string): string {
  if (!connection) return ''
  return `${connection.baseUrl}/projects/${projectId}/upscale/media/${encodeURIComponent(sourceId)}/file?token=${encodeURIComponent(connection.token)}`
}
export function cutMediaUrl(projectId:string,sourceId:string):string {
  if(!connection)return ''
  return `${connection.baseUrl}/projects/${projectId}/cut/sources/${encodeURIComponent(sourceId)}/file?token=${encodeURIComponent(connection.token)}`
}
export const defaultResolution: ResolutionRequest = { preset: '540p', ratio: '16:9', ratio_basis: 'video', target_mp: null, source_size_auto:false, source_size_explicit:false }
export const defaultVideo = (projectId: string): VideoRequest => ({ project_id: projectId, model_id:'ltx-2.3', reference_image_paths:[], prompt: '', negative_prompt: '',
  duration_seconds: 5, fps: 24, seed: 188, start_image_path: null, end_image_path: null, upscale_factor:2,
  sampler: 'euler', resolution: { ...defaultResolution }, image_interpolation: 'bicubic', image_condition_strength: 0.9 })
export const defaultImage = (projectId: string): ImageRequest => ({ project_id: projectId, model_id:'z-image-turbo', prompt: '', width: 768, height: 768, seed: 188, num_images: 1, num_steps: 9 })
