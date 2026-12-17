import {useEffect, useState} from 'react'
import {api} from '../lib/client'
import '../mcp-connections.css'

export type SetupFeature = 'common-runtime'|'mcp-node'|'video'|'image'|'voice'|'music'|'hyperframes'|'upscale'|'cut'
type Manifest = {title:string; ready:boolean; available:boolean; reason:string|null; download_bytes:number; missing?:string[]}
type Transfer = {received_bytes:number;total_bytes:number;bytes_per_second:number;files:{name:string;attempt:number}[]}
type Status = {ready:boolean; state:string; phase?:string|null; progress:number; error?:string|null;cancel_requested?:boolean;transfer?:Transfer}
export const featureInstalledEvent = 'genesis:feature-installed'
const statusEvent = 'genesis:setup-status'
const installed = new Set<SetupFeature>()
const monitors = new Set<SetupFeature>()
const running = (status?:Status) => !!status && ['running','downloading','installing','validating','waiting_for_idle','applying'].includes(status.state)
function size(bytes:number){return bytes>=1e9?`${(bytes/1e9).toFixed(2)} GB`:`${(bytes/1e6).toFixed(1)} MB`}
function speed(bytes:number){return bytes>=1e6?`${(bytes/1e6).toFixed(2)} MB/s`:`${Math.round(bytes/1000)} KB/s`}
const phases:Record<string,string> = {
  downloading:'다운로드 중', copying_runtime:'실행환경 준비 중', installing_libraries:'라이브러리 설치 중',
  hashing_inventory:'파일 검증 중', validating_runtime:'실행 확인 중', unpacking_tools:'실행 도구 준비 중',
  waiting_for_idle:'진행 중인 작업이 끝나기를 기다리는 중', applying:'설치 적용 중',
}
const errors:Record<string,string> = {
  DOWNLOAD_FAILED:'파일을 받지 못했습니다. 연결을 확인하고 다시 시도하세요.',
  DOWNLOAD_INTEGRITY_FAILED:'받은 파일을 검증하지 못했습니다. 다시 시도하세요.',
  INSUFFICIENT_SPACE:'설치할 드라이브의 여유 공간이 부족합니다.',
  GENERATION_BUSY:'진행 중인 생성이 끝나면 다시 시도하세요.',
  INSTALL_BUSY:'다른 기능을 설치 중입니다. 완료 후 다시 시도하세요.',
  RUNTIME_PUBLISH_BUSY:'실행환경 폴더가 사용 중입니다. 잠시 뒤 다시 시도하세요.',
  CANCELLED:'설치를 취소했습니다. 다시 시도하면 받은 파일을 이어서 사용합니다.',
}
const setup = <T,>(feature:SetupFeature, action:'manifest'|'status'|'install'|'cancel', signal?:AbortSignal) =>
  api<T>('/_gui/mcp/setup',{feature,action,...(action==='install'||action==='cancel'?{request_key:crypto.randomUUID()}:{})},undefined,signal)

function trackInstallation(feature:SetupFeature) {
  if(monitors.has(feature))return
  monitors.add(feature)
  void (async()=>{
    try {
      let status:Status
      do {
        await new Promise(resolve=>setTimeout(resolve,1200))
        status=await setup<Status>(feature,'status')
        if(status.ready)installed.add(feature)
        window.dispatchEvent(new CustomEvent(statusEvent,{detail:{feature,status}}))
      }while(running(status))
      if(status.ready)window.dispatchEvent(new CustomEvent(featureInstalledEvent,{detail:feature}))
    }catch {
      window.dispatchEvent(new CustomEvent(statusEvent,{detail:{feature,error:'설치 상태를 확인할 수 없습니다. 탭을 다시 열어 주세요.'}}))
    }finally {monitors.delete(feature)}
  })()
}

export function FeaturePreparation({feature,showReady=false,disabled=false,recheck=false}:{feature:SetupFeature;showReady?:boolean;disabled?:boolean;recheck?:boolean}) {
  const [manifest,setManifest]=useState<Manifest|null>(null),[status,setStatus]=useState<Status>()
  const [ready,setReady]=useState(!recheck&&installed.has(feature)),[submitting,setSubmitting]=useState(false),[error,setError]=useState('')
  useEffect(()=>{
    const cancel=new AbortController()
    const onStatus=(event:Event)=>{
      const detail=(event as CustomEvent<{feature:SetupFeature;status?:Status;error?:string}>).detail
      if(detail.feature!==feature)return
      if(detail.status){setStatus(detail.status);setReady(detail.status.ready)}
      if(detail.error){setStatus(undefined);setError(detail.error)}
    }
    window.addEventListener(statusEvent,onStatus)
    const load=async()=>{
      if(!recheck&&installed.has(feature))return
      const current=await setup<Status>(feature,'status',cancel.signal)
      if(cancel.signal.aborted)return
      setStatus(current)
      if(current.ready){installed.add(feature);setReady(true);return}
      installed.delete(feature)
      if(running(current))trackInstallation(feature)
      const details=await setup<Manifest>(feature,'manifest',cancel.signal)
      if(!cancel.signal.aborted)setManifest(details)
    }
    void load().catch(value=>{if(!cancel.signal.aborted)setError(value instanceof Error?value.message:String(value))})
    return()=>{cancel.abort();window.removeEventListener(statusEvent,onStatus)}
  },[feature,recheck])

  async function change(action:'install'|'cancel') {
    setError('');setSubmitting(true)
    try {
      const current=await setup<Status>(feature,action)
      setStatus(current)
      if(current.ready){installed.add(feature);setReady(true)}
      if(running(current))trackInstallation(feature)
    }catch(value){const message=value instanceof Error?value.message:String(value);setError(errors[message]||message)}
    finally{setSubmitting(false)}
  }

  if(ready)return showReady?<p className="feature-preparation" role="status">이 기능을 사용할 준비가 됐습니다.</p>:null
  if(!manifest&&!status&&!error)return null
  const active=running(status),applying=status?.state==='applying',cancelling=active&&status?.cancel_requested,transfer=status?.transfer
  const message=error||(status?.error&&(errors[status.error]||'준비를 마치지 못했습니다. 다시 시도하세요.'))
  return <section className="mcp-setup-runtime feature-preparation" aria-label="기능 설치 준비">
    {manifest&&<><strong>{manifest.title} 준비</strong>
      {manifest.available?<p>{manifest.missing?.length?`${manifest.missing.join(', ')} 준비가 필요합니다.`:'이 기능에 필요한 파일을 준비해 주세요.'}{manifest.download_bytes>0&&<small>최대 다운로드 {size(manifest.download_bytes)}</small>}</p>:<p>{manifest.reason}</p>}
    </>}
    {active&&status&&<><progress max={1} value={status.progress}/><small role="status">{cancelling?'설치를 취소하고 있습니다.':phases[status.phase||'']||'준비 중'}</small></>}
    {active&&transfer&&!cancelling&&<div className="feature-transfer"><small>{size(transfer.received_bytes)} / {size(transfer.total_bytes)} · {transfer.bytes_per_second>0?speed(transfer.bytes_per_second):'응답 대기 중'}</small>
      {transfer.files.map(file=><small key={file.name}>{file.name}{file.attempt>1?` · 재시도 ${file.attempt-1}/2`:''}</small>)}
    </div>}
    {(manifest?.available||active)&&<button type="button" disabled={disabled||submitting||applying||cancelling} onClick={()=>void change(active?'cancel':'install')}>
      {cancelling?'취소 중':applying?'설치 적용 중':active?'설치 취소':status?.state==='failed'?'다운로드 다시 시도':'다운로드 및 설치'}
    </button>}
    {message&&<p role="alert">{message}</p>}
  </section>
}
