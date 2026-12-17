import { t } from '../lib/i18n'
import { useEffect, useState } from 'react'
import { ChevronDown, ChevronUp } from 'lucide-react'
import {videoFrameCount,type VideoCapabilities} from '../lib/video-models'
import { MIN_DURATION,MAX_DURATION,parseDuration,stepDuration } from '../lib/duration'

export function DurationControl({value,disabled,onChange,onValidityChange,idPrefix='',ariaLabel,caps}:{value:number;disabled:boolean;onChange:(seconds:number)=>void;onValidityChange:(valid:boolean)=>void;idPrefix?:string;ariaLabel?:string;caps?:VideoCapabilities}){
  const [draft,setDraft]=useState(String(value))
  const minimum=caps?.duration.min??MIN_DURATION,maximum=caps?.duration.max??MAX_DURATION
  const seconds=parseDuration(draft,minimum,maximum),valid=seconds!==null,id=idPrefix+'video-duration'
  const base=draft.trim()&&Number.isFinite(Number(draft))?Number(draft):value
  useEffect(()=>setDraft(String(value)),[value])
  useEffect(()=>onValidityChange(valid),[valid,onValidityChange])
  function update(text:string){setDraft(text);const next=parseDuration(text,minimum,maximum);if(next!==null)onChange(next)}
  function step(direction:1|-1){if(disabled)return;update(String(stepDuration(base,direction,minimum,maximum)))}
  return <div className="duration-control">
    <label htmlFor={id}>{t("영상 길이")}</label>
    <div className="duration-input-box">
      <input id={id} aria-label={ariaLabel||(idPrefix?t("목록 영상 길이"):t("영상 길이"))} aria-describedby={!valid?id+'-error':undefined} aria-invalid={!valid} type="number" min={minimum} max={Number.isFinite(maximum)?maximum:undefined} step="any" required value={draft} disabled={disabled} onChange={e=>update(e.target.value)} onKeyDown={e=>{if(e.key==='ArrowUp'||e.key==='ArrowDown'){e.preventDefault();step(e.key==='ArrowUp'?1:-1)}if(e.key==='Enter')e.currentTarget.blur()}}/>
      <span aria-hidden="true">{t("초")}</span>
      <div className="duration-arrows"><button type="button" aria-label={t("영상 길이 늘리기")} disabled={disabled||base>=maximum} onClick={()=>step(1)}><ChevronUp size={12}/></button><button type="button" aria-label={t("영상 길이 줄이기")} disabled={disabled||base<=minimum} onClick={()=>step(-1)}><ChevronDown size={12}/></button></div>
    </div>
    {valid&&caps?.fps&&caps.frame_grid&&<small className="video-frame-hint" aria-label={t('실제 영상 길이')}>{videoFrameCount(seconds!,caps)} {t('프레임')} · {Number(((videoFrameCount(seconds!,caps)??0)/caps.fps).toFixed(3))}{t('초')} · {caps.fps} fps</small>}
    {!valid&&<small id={id+'-error'} className="duration-error" role="alert">{Number.isFinite(maximum)?t('{0}–{1}초로 입력하세요.',{0:minimum,1:maximum}):t('{0}초 이상으로 입력하세요.',{0:minimum})}</small>}
  </div>
}
