import { t } from '../lib/i18n'
import { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { inputUrl } from '../lib/client'

export type ChatPhoto = { reference: string; role?: 'reference'|'start'|'end' }
const roles = { reference: '참고 사진', start: '시작 사진', end: '끝 사진' }

export function ChatPhotos({projectId,photos,onChange,disabled=false}:{projectId:string;photos:ChatPhoto[];onChange?:(photos:ChatPhoto[])=>void;disabled?:boolean}) {
  const [opened,setOpened]=useState<number|null>(null)
  const close=useRef<HTMLButtonElement>(null)
  useEffect(()=>{
    if(opened===null)return
    const previous=document.activeElement as HTMLElement|null
    close.current?.focus()
    const key=(event:KeyboardEvent)=>{if(event.key==='Escape')setOpened(null);if(event.key==='Tab'){event.preventDefault();close.current?.focus()}}
    document.addEventListener('keydown',key)
    return()=>{document.removeEventListener('keydown',key);previous?.focus()}
  },[opened])
  if(!photos.length)return null
  const url=(n:number)=>inputUrl(projectId,Number(photos[n].reference.split(':')[1]))
  return <div className="chat-photos">
    {photos.map((photo,n)=><div className="chat-photo" key={`${photo.reference}-${n}`}>
      <button type="button" className="chat-photo-preview" aria-label={t("사진 {0} 크게 보기",{0:n+1})} onClick={()=>setOpened(n)}><img src={url(n)} alt={t("사진 {0} · {1}",{0:n+1,1:t(roles[photo.role||'reference'])})}/></button>
      <span>{t("사진 ")}{n+1}</span>
      {onChange?<select disabled={disabled} aria-label={t("사진 {0} 역할",{0:n+1})} value={photo.role||'reference'} onChange={e=>onChange(photos.map((p,i)=>i===n?{...p,role:e.target.value as ChatPhoto['role']}:p))}>{Object.entries(roles).map(([v,label])=><option value={v} key={v}>{t(label)}</option>)}</select>:<small>{t(roles[photo.role||'reference'])}</small>}
      {onChange&&<button type="button" className="chat-photo-remove" disabled={disabled} aria-label={t("사진 {0} 첨부 제거",{0:n+1})} onClick={()=>onChange(photos.filter((_,i)=>i!==n))}><X size={13}/></button>}
    </div>)}
    {opened!==null&&photos[opened]&&<div className="chat-photo-overlay" role="dialog" aria-modal="true" aria-label={t("사진 {0} 확대",{0:opened+1})} onClick={()=>setOpened(null)}><section onClick={e=>e.stopPropagation()}><header><span>{t("사진 ")}{opened+1} · {t(roles[photos[opened].role||'reference'])}</span><button ref={close} type="button" className="icon-button" aria-label={t("사진 확대 닫기")} onClick={()=>setOpened(null)}><X size={20}/></button></header><img src={url(opened)} alt={t("사진 {0} 원본 보기",{0:opened+1})}/></section></div>}
  </div>
}
