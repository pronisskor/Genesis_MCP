import { t } from '../lib/i18n'
import { useEffect, useState } from 'react'
import { X, Wand2 } from 'lucide-react'
import { api, type ConnectionPublic, type PromptResult } from '../lib/client'

export function PromptAssistant({kind,initial,duration,start,end,videoModelId='ltx-2.3',referenceImageCount=0,onApply,onClose}:{kind:'image'|'video';initial:string;duration:number;start:boolean;end:boolean;videoModelId?:string;referenceImageCount?:number;onApply:(prompt:string)=>void;onClose:()=>void}){
  const [connection,setConnection]=useState<ConnectionPublic|null>(null),[description,setDescription]=useState(initial),[style,setStyle]=useState(''),[result,setResult]=useState(''),[meta,setMeta]=useState<PromptResult|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('')
  useEffect(()=>{void api<ConnectionPublic>('/prompt/connection').then(setConnection).catch(e=>setError(e.message))},[])
  async function write(){setBusy(true);setError('');try{const v=await api<PromptResult>('/prompt/write',{kind,description,style,duration_seconds:duration,has_start_image:start,has_end_image:end,video_model_id:videoModelId,reference_image_count:referenceImageCount});setResult(v.prompt);setMeta(v)}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
  return <div className="modal-overlay"><section className="modal prompt-modal" role="dialog" aria-label={t("프롬프트 작성")}><button className="icon-button close" aria-label={t("프롬프트 작성 닫기")} disabled={busy} onClick={onClose}><X size={19}/></button><p className="eyebrow">{t("SHAPE YOUR IDEA")}</p><h2>{kind==='image'?t("이미지"):t("영상")} {t(" 프롬프트 작성")}</h2><p className="muted">{t("원하는 장면과 스타일을 설명하세요. ")}{connection?`${connection.provider} · ${connection.model||t("기본 모델")}`:t("연결 확인 중")} {t(" · 연결 변경은 설정에서 할 수 있습니다.")}</p>
    <label className="stacked-label" htmlFor="prompt-description">{t("만들고 싶은 장면")}</label><textarea id="prompt-description" value={description} disabled={busy} onChange={e=>setDescription(e.target.value)} placeholder={t("장면·인물·행동·대사·카메라·소리를 설명하세요.")}/>
    <label className="stacked-label" htmlFor="prompt-style">{t("원하는 스타일")}</label><input id="prompt-style" value={style} disabled={busy} onChange={e=>setStyle(e.target.value)} placeholder={t("예: 자연스러운 실사, 영화 같은 조명")}/>
    {kind==='video'&&start&&<p className="muted">{end?t("시작·끝 사진"):t("시작 사진")}{t("을 사용하는 영상입니다. 사진 내용과 원하는 변화를 설명에 적어주세요.")}</p>}
    <button className="secondary writer-button" disabled={busy||!description.trim()||!connection} onClick={()=>void write()}><Wand2 size={16}/>{busy?t("작성 중…"):t("프롬프트 작성")}</button>{error&&<p className="inline-error" role="alert">{error}</p>}
    <label className="stacked-label" htmlFor="prompt-result">{t("작성 결과 · 직접 수정할 수 있습니다")}</label><textarea id="prompt-result" value={result} onChange={e=>setResult(e.target.value)} disabled={busy} placeholder={t("작성한 프롬프트가 여기에 표시됩니다.")}/>{meta&&<p className="muted">{t("작성 기준: ")}{meta.sources.map((url,i)=><a key={url} href={url} target="_blank" rel="noreferrer">{i===0?(kind==='video'?t("LTX 공식 가이드"):t("Z-Image 공식 예제")):t(" · 모델 카드")}</a>)}</p>}
    <footer className="modal-footer"><button className="secondary" disabled={busy} onClick={onClose}>{t("취소")}</button><button className="primary" disabled={busy||!result.trim()} onClick={()=>onApply(result.trim())}>{t("생성 입력에 적용")}</button></footer></section></div>
}
