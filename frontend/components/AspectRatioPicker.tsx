import { t } from '../lib/i18n'
import { useState } from 'react'
import { ChevronDown, Check } from 'lucide-react'
import type { ResolutionRequest } from '../lib/client'
import {compactPhotoRatio} from '../lib/photo-size-auto'

type Ratio = ResolutionRequest['ratio']
const groups: { name: string; values: Ratio[] }[] = [
  { name: '가로', values: ['1:1', '2:1', '4:3', '5:4', '16:9'] }, { name: '세로', values: ['1:1', '1:2', '3:4', '4:5', '9:16'] },
]
export function AspectRatioPicker({ value, onChange, disabled=false,displayValue }: { value: Ratio; onChange: (ratio: Ratio) => void; disabled?: boolean;displayValue?:string }) {
  const [open, setOpen] = useState(false)
  const label=compactPhotoRatio(displayValue)??value
  return <div className="popover-host">
    <button className="field-button" disabled={disabled} aria-label={t("화면 비율")} title={displayValue?`${t('사진 비율')}: ${label}`:undefined} aria-expanded={open} onClick={() => setOpen(!open)}>{label}<ChevronDown size={14}/></button>
    {open && <><button className="popover-dismiss" aria-label={t("비율 선택 닫기")} onClick={() => setOpen(false)}/><div className="ratio-menu popover">
      {groups.map(group => <section key={group.name}><h4>{t(group.name)}</h4><div className="ratio-grid">{group.values.map(ratio => {
        const [x,y] = ratio.split(':').map(Number), scale = Math.min(48/x,38/y)
        return <button disabled={disabled} key={ratio} className={`ratio-card ${(displayValue??value)===ratio?'selected':''}`} onClick={() => { onChange(ratio); setOpen(false) }} aria-label={`${t(group.name)} ${ratio}`}>
          <span className="ratio-shape" style={{ width:x*scale, height:y*scale }}/><span>{ratio}{(displayValue??value)===ratio&&<Check size={11}/>}</span>
        </button>
      })}</div></section>)}
    </div></>}
  </div>
}
