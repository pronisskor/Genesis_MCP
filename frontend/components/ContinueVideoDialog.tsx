import {useEffect,useRef,useState} from 'react'
import {X,Film} from 'lucide-react'
import {api,type VideoContinuationRequest,type VideoRequest,type ResultRecord,type MediaInfo} from '../lib/client'
import {t} from '../lib/i18n'
import {resultName} from '../lib/generation-time'

export function ContinueVideoDialog({projectId,result,defaults,onClose,onSubmit}:{projectId:string;result:ResultRecord;defaults:VideoRequest;onClose:()=>void;onSubmit:(request:VideoContinuationRequest)=>Promise<boolean>}){
 const [prompt,setPrompt]=useState(''),[negative,setNegative]=useState('')
 const [duration,setDuration]=useState(defaults.duration_seconds),[seed,setSeed]=useState(()=>String(crypto.getRandomValues(new Uint32Array(1))[0]))
 const [sampler,setSampler]=useState(defaults.sampler),[info,setInfo]=useState<MediaInfo|null>(null)
 const [error,setError]=useState(''),[submitting,setSubmitting]=useState(false)
 const form=useRef<HTMLFormElement>(null),busy=useRef(false)
 useEffect(()=>{
  let live=true;const previous=document.activeElement as HTMLElement|null
  void api<MediaInfo>(`/projects/${projectId}/video/continuation/${result.id}`).then(value=>{if(live)setInfo(value)}).catch(error=>{if(live)setError(error.message)})
  form.current?.querySelector('textarea')?.focus()
  const key=(event:KeyboardEvent)=>{
   if(event.key==='Escape'&&!busy.current)onClose()
   if(event.key==='Tab'){
    const elements=Array.from(form.current?.querySelectorAll<HTMLElement>('button:not(:disabled),textarea:not(:disabled),input:not(:disabled),select:not(:disabled)')||[])
    if(event.shiftKey&&document.activeElement===elements[0]){event.preventDefault();elements.at(-1)?.focus()}
    else if(!event.shiftKey&&document.activeElement===elements.at(-1)){event.preventDefault();elements[0]?.focus()}
   }
  }
  document.addEventListener('keydown',key)
  return()=>{live=false;document.removeEventListener('keydown',key);previous?.focus()}
 },[projectId,result.id])
 const samplerValid=sampler==='euler'||sampler==='heun'
 const valid=samplerValid&&prompt.trim()&&Number.isFinite(duration)&&duration>=1&&/^\d+$/.test(seed)&&Number.isSafeInteger(Number(seed))
 async function submit(){
  if(!valid||!info||busy.current||(sampler!=='euler'&&sampler!=='heun'))return
  busy.current=true;setSubmitting(true);setError('')
  try{
   if(await onSubmit({project_id:projectId,source_result_id:result.id,prompt,negative_prompt:negative,duration_seconds:duration,seed:Number(seed),sampler}))onClose()
   else setError(t('생성을 시작하지 못했습니다. 설정과 생성 상태를 확인하세요.'))
  }catch(error){setError((error as Error).message)}
  finally{busy.current=false;setSubmitting(false)}
 }
 return <div className="modal-overlay"><form ref={form} className="modal continuation-modal" role="dialog" aria-modal="true" aria-labelledby="continuation-title" onSubmit={event=>{event.preventDefault();void submit()}}>
  <button type="button" className="icon-button close" aria-label={t('닫기')} disabled={submitting} onClick={onClose}><X size={18}/></button>
  <h2 id="continuation-title"><Film size={20}/>{t('이어서 만들기')}</h2>
  <p className="muted">{t('마지막 화면을 시작으로 새 장면을 만들고 원본 영상에 연결합니다.')}</p>
  <div className="continuation-source"><strong>{resultName(result.path,result.metadata)}</strong><span>{info?`${info.width} × ${info.height} · ${info.fps} FPS`:t('원본 확인 중')}</span></div>
  <label className="stacked-label" htmlFor="continuation-prompt">{t('긍정 프롬프트')}</label>
  <textarea id="continuation-prompt" rows={5} required value={prompt} disabled={submitting} onChange={event=>setPrompt(event.target.value)}/>
  <label className="stacked-label" htmlFor="continuation-negative">{t('부정 프롬프트')}</label>
  <textarea id="continuation-negative" rows={2} value={negative} disabled={submitting} onChange={event=>setNegative(event.target.value)}/>
  <div className="continuation-controls"><label>{t('추가 영상 길이')}<input type="number" min={1} step="any" required value={duration} disabled={submitting} onChange={event=>setDuration(event.target.valueAsNumber)}/><small>{t('초')}</small></label>
   <label>{t('시드')}<input type="text" inputMode="numeric" required pattern="[0-9]+" value={seed} disabled={submitting} onChange={event=>setSeed(event.target.value)}/></label>
   <label>{t('샘플러')}<select value={sampler} disabled={submitting} onChange={event=>setSampler(event.target.value)}>{!samplerValid&&<option value={sampler}>{sampler} · {t('지원되지 않음')}</option>}<option value="euler">Euler</option><option value="heun">Heun</option></select></label></div>
  {error&&<p className="error-text" role="alert">{error}</p>}
  <footer className="modal-footer"><button type="button" className="secondary" disabled={submitting} onClick={onClose}>{t('취소')}</button><button type="submit" className="primary" disabled={!valid||!info||submitting}>{t(submitting?'요청 처리 중…':'생성하고 연결')}</button></footer>
 </form></div>
}
