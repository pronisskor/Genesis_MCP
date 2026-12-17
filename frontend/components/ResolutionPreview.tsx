import { t } from '../lib/i18n'
import { useState } from 'react'
import { Maximize2, X } from 'lucide-react'
import type { ResolutionPlan } from '../lib/client'

export function ResolutionPreview({ plan, compact=false }: { plan: ResolutionPlan | null;compact?:boolean }) {
  const [open,setOpen] = useState(false)
  if (!plan) return <span className="muted">{t("크기 확인 중")}</span>
  const ratio = plan.final_width/plan.final_height
  const source=plan.ratio_basis==='image'&&plan.source_width&&plan.source_height?`${plan.source_width} × ${plan.source_height}`:null
  const output=`${plan.final_width} × ${plan.final_height}`
  const title=`${source?`${t('원본 사진')}: ${source} · `:''}${t('실제 출력')}: ${output}`
  return <>
    <button className={`size-preview ${compact?'compact-size-preview':''}`} aria-label={t("최종 해상도 미리보기")} title={title} onClick={() => setOpen(true)}>{!compact&&<Maximize2 size={14}/>}{output}</button>
    {open&&<div className="modal-overlay preview-overlay" onClick={() => setOpen(false)}><section className="modal preview-modal" role="dialog" aria-label={t("최종 해상도")} onClick={e => e.stopPropagation()}>
      <button className="icon-button close" aria-label={t("미리보기 닫기")} onClick={() => setOpen(false)}><X size={19}/></button>
      <p className="eyebrow">{t("OUTPUT SIZE")}</p><h2>{t("최종 해상도")}</h2>
      <div className="dimension-diagram"><div style={{ width:Math.min(290,240*ratio), height:Math.min(240,290/ratio) }}><Maximize2 size={24}/></div></div>
      {source&&<p className="muted">{t('원본 사진')}: {source}</p>}
      <p className="muted">{t('실제 출력')}</p>
      <strong className="final-dimensions">{plan.final_width} × {plan.final_height}</strong>
      <p className="muted">{t("중간 ")}{plan.stage1_width} × {plan.stage1_height} {t('→ {0}배 확대',{0:plan.upscale_factor??2})}</p>
    </section></div>}
  </>
}
