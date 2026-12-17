import { t } from '../lib/i18n'
import { useState } from 'react'
import { Check, ChevronDown, SlidersHorizontal } from 'lucide-react'
import { imageRatios, imagePresets, imageRatio, sizesForRatio, chooseImageRatio, validImageSize, type ImageRatio, type ImageSize } from '../lib/image-size'

export function ImageSizePicker({width,height,disabled,onChange,idPrefix='',maximum=2048,alignment=16}:ImageSize&{disabled:boolean;onChange:(size:ImageSize)=>void;idPrefix?:string;maximum?:number;alignment?:number}){
  const [ratiosOpen,setRatiosOpen]=useState(false),[editing,setEditing]=useState(false)
  const [draftWidth,setDraftWidth]=useState(''),[draftHeight,setDraftHeight]=useState('')
  const ratio=imageRatio(width,height),sizes=sizesForRatio(ratio),custom=!imagePresets.some(s=>s.width===width&&s.height===height)
  function edit(){setDraftWidth(String(width));setDraftHeight(String(height));setEditing(true);setRatiosOpen(false)}
  function applySize(size:ImageSize){onChange(size);setEditing(false);setRatiosOpen(false)}
  return <section className="image-size-picker" aria-label={t("이미지 비율과 크기")}>
    <div className="image-size-heading"><span>{t("화면 비율")}</span><span>{t("이미지 크기")}</span></div>
    <div className="image-size-selectors">
      <div className="popover-host"><button className="field-button" aria-label={t("이미지 화면 비율")} aria-expanded={ratiosOpen} disabled={disabled} onClick={()=>setRatiosOpen(!ratiosOpen)}>{sizes.length?ratio:t("자유 비율")}<ChevronDown size={14}/></button>
      </div>
      <select id={idPrefix+'image-size'} aria-label={t("이미지 크기")} disabled={disabled} value={custom?'current':`${width}x${height}`} onChange={e=>{if(e.target.value==='custom'){edit();return}if(e.target.value==='current')return;const [w,h]=e.target.value.split('x').map(Number);applySize({width:w,height:h})}}>
        {custom&&<option value="current">{width} × {height} {t(" · 직접 입력")}</option>}
        {sizes.map(s=><option value={`${s.width}x${s.height}`} key={`${s.width}x${s.height}`}>{s.width} × {s.height}</option>)}<option value="custom">{t("직접 입력…")}</option>
      </select>
    </div>
    {ratiosOpen&&<div className="image-ratio-menu">
      {imageRatios.map(group=><section key={group.name}><h4>{t(group.name)}</h4><div className="ratio-grid">{group.values.map(r=>{const [x,y]=r.split(':').map(Number),scale=Math.min(44/x,32/y);return <button key={r} disabled={disabled} className={`ratio-card ${ratio===r?'selected':''}`} aria-label={t("이미지 {0} {1}",{0:t(group.name),1:r})} onClick={()=>applySize(chooseImageRatio(r as ImageRatio,width,height))}><span className="ratio-shape" style={{width:x*scale,height:y*scale}}/><span>{r}{ratio===r&&<Check size={11}/>}</span></button>})}</div></section>)}
    </div>}
    <div className="image-size-summary"><span>{width} × {height} {t(" px · ")}{t(ratio)}</span><button className="text-button" disabled={disabled} aria-expanded={editing} onClick={()=>editing?setEditing(false):edit()}><SlidersHorizontal size={13}/>{t("직접 입력")}</button></div>
    {editing&&<div className="image-custom-size"><div className="image-size-fields"><label htmlFor={idPrefix+'image-width'}>{t("이미지 가로")}<input id={idPrefix+'image-width'} aria-label={t("이미지 가로")} type="number" min="256" max={maximum} step={alignment} disabled={disabled} value={draftWidth} onChange={e=>setDraftWidth(e.target.value)}/></label><span>×</span><label htmlFor={idPrefix+'image-height'}>{t("이미지 세로")}<input id={idPrefix+'image-height'} aria-label={t("이미지 세로")} type="number" min="256" max={maximum} step={alignment} disabled={disabled} value={draftHeight} onChange={e=>setDraftHeight(e.target.value)}/></label></div>
      <p className="hint">{`256–${maximum} 픽셀 · ${alignment} 픽셀 단위`}</p>
      {!validImageSize(draftWidth,draftHeight,maximum,alignment)&&<p className="inline-error" role="alert">{`가로와 세로를 256–${maximum} 사이의 ${alignment} 배수로 입력하세요.`}</p>}
      <div className="image-custom-actions"><button className="secondary" disabled={disabled} onClick={()=>setEditing(false)}>{t("취소")}</button><button className="primary" disabled={disabled||!validImageSize(draftWidth,draftHeight,maximum,alignment)} onClick={()=>applySize({width:Number(draftWidth),height:Number(draftHeight)})}>{t("크기 적용")}</button></div>
    </div>}
  </section>
}
