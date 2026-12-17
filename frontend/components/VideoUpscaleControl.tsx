import {useEffect,useState} from 'react'
import {t} from '../lib/i18n'
import {parseVideoUpscale,type VideoCapabilities} from '../lib/video-models'

export function VideoUpscaleControl({value,caps,disabled=false,onChange,onValidityChange,idPrefix=''}:{value:number;caps?:VideoCapabilities;disabled?:boolean;onChange:(factor:number)=>void;onValidityChange:(valid:boolean)=>void;idPrefix?:string}){
  const [draft,setDraft]=useState(String(value))
  const range=caps?.upscale_range,id=idPrefix+'video-upscale'
  const valid=!range||!!caps&&parseVideoUpscale(draft,caps)!==null
  useEffect(()=>setDraft(String(value)),[value])
  useEffect(()=>onValidityChange(valid),[valid,onValidityChange])
  if(!range||!caps)return null
  function update(text:string){setDraft(text);if(!caps)return;const next=parseVideoUpscale(text,caps);if(next!==null)onChange(next)}
  return <div className="video-upscale-control">
    <label htmlFor={id}>{t('업스케일')}</label>
    <div><input id={id} aria-label={t('영상 업스케일 배율')} aria-invalid={!valid} aria-describedby={!valid?id+'-error':undefined} type="number" min={range.min} max={range.max} step={range.step} required value={draft} disabled={disabled} onChange={e=>update(e.target.value)}/><span>×</span></div>
    {!valid&&<small id={id+'-error'} className="upscale-error" role="alert">{t('{0}–{1}배로 입력하세요.',{0:range.min,1:range.max})}</small>}
  </div>
}
