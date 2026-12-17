export const REQUEST_OPERATIONS = {
  video_input_save:'영상 입력 저장',image_input_save:'이미지 입력 저장',input_save:'입력 설정 저장',
  video_start:'영상 생성 시작',image_start:'이미지 생성 시작',processing_start:'처리 시작',
  generation_status:'생성 상태 확인',generation_cancel:'생성 중지',
  queue_read:'생성 목록 조회',queue_start:'목록 전체 생성 시작',queue_update:'생성 목록 변경',
  project_list:'프로젝트 목록 조회',project_read:'프로젝트 열기',project_update:'프로젝트 변경',
  resolution_preview:'영상 크기 확인',media_read:'참고 미디어 조회',
  service_read:'앱 준비 상태 확인',resource_read:'컴퓨터 사용량 확인',agent_connection:'에이전트 연결 확인',app_request:'앱 요청 처리',
} as const
export type RequestOperation=keyof typeof REQUEST_OPERATIONS
export type RequestFailureKind='network'|'http'|'response'
export interface RequestDiagnostic {operation:RequestOperation;kind:RequestFailureKind|'recovered';status:number}
export interface RequestIssue {key:string;serial:number;operation:RequestOperation;kind:RequestFailureKind;status:number;detail:string}
export class ApiRequestError extends Error {
  readonly reportedGlobally=true
  constructor(public issue:RequestIssue,public diagnostic:RequestDiagnostic|null){
    super(`${REQUEST_OPERATIONS[issue.operation]}: ${issue.kind==='network'?'앱과 연결하지 못했습니다. 다시 시도해 주세요.':issue.detail||'앱에서 요청을 처리하지 못했습니다.'}`)
  }
}
const issues=new Map<string,RequestIssue>(),settled=new Map<string,number>(),dismissed=new Set<string>(),listeners=new Set<()=>void>()
let sequence=0,snapshot:RequestIssue|null=null
function publish(){
  const next=[...issues.values()].filter(issue=>!dismissed.has(issue.key)).sort((a,b)=>b.serial-a.serial)[0]??null
  if(next===snapshot)return
  snapshot=next;for(const listener of listeners)listener()
}
export function beginRequest(_key:string){return ++sequence}
export function getRequestIssue(){return snapshot}
export function subscribeRequestIssues(listener:()=>void){listeners.add(listener);return()=>{listeners.delete(listener)}}
export function dismissRequestIssue(){if(snapshot){dismissed.add(snapshot.key);publish()}}
export function clearProjectRequestIssues(projectId:string){
  const prefix=`/projects/${projectId}`
  for(const key of issues.keys()){
    const route=key.slice(key.indexOf(' ')+1)
    if(route===prefix||route.startsWith(prefix+'/')){issues.delete(key);dismissed.delete(key)}
  }
  publish()
}
export function recordRequestFailure(key:string,serial:number,operation:RequestOperation,kind:RequestFailureKind,status=0,detail=''){
  const issue:RequestIssue={key,serial,operation,kind,status,detail}
  if(serial<(settled.get(key)??0))return new ApiRequestError(issue,null)
  settled.set(key,serial)
  const previous=issues.get(key),changed=!previous||previous.kind!==kind||previous.status!==status
  issues.set(key,issue);publish()
  return new ApiRequestError(issue,changed?{operation,kind,status}:null)
}
export function recordRequestSuccess(key:string,serial:number):RequestDiagnostic|null{
  if(serial<(settled.get(key)??0))return null
  settled.set(key,serial)
  const previous=issues.get(key);issues.delete(key);dismissed.delete(key);publish()
  return previous?{operation:previous.operation,kind:'recovered',status:previous.status}:null
}
export function requestOperation(route:string,method:string):RequestOperation{
  const path=route.split('?')[0]
  if(/\/draft\/video$/.test(path))return 'video_input_save'
  if(/\/draft\/image$/.test(path))return 'image_input_save'
  if(path.includes('/draft/'))return 'input_save'
  if(path==='/jobs/video'||path==='/jobs/video/continue')return 'video_start'
  if(path==='/jobs/image')return 'image_start'
  if(/^\/jobs\/(upscale|cut)$/.test(path))return 'processing_start'
  if(/^\/jobs\/[^/]+\/cancel$/.test(path))return 'generation_cancel'
  if(/^\/jobs\/[^/]+$/.test(path))return 'generation_status'
  if(/\/queue\/start$/.test(path))return 'queue_start'
  if(path.includes('/queue'))return method==='GET'?'queue_read':'queue_update'
  if(path==='/projects')return method==='GET'?'project_list':'project_update'
  if(/^\/projects\/[^/]+$/.test(path))return method==='GET'?'project_read':'project_update'
  if(path==='/resolution/preview')return 'resolution_preview'
  if(path.includes('/upscale/media')||path.includes('/references'))return 'media_read'
  if(path==='/system/resources')return 'resource_read'
  if(path==='/health'||path==='/upscale/health')return 'service_read'
  if(path.startsWith('/prompt/'))return 'agent_connection'
  return 'app_request'
}
