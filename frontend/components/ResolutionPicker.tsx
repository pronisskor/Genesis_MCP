import { t } from '../lib/i18n'
import { SlidersHorizontal } from 'lucide-react'
import type { ResolutionRequest } from '../lib/client'
import {manualPhotoResolution} from '../lib/photo-size-auto'

export function ResolutionPicker({ value, onChange, openAdvanced,disabled=false,hasPhoto=false }: { value: ResolutionRequest; onChange: (value: ResolutionRequest) => void; openAdvanced?: () => void;disabled?:boolean;hasPhoto?:boolean }) {
  return <div className="resolution-options" aria-label={t("해상도 선택")}>{(['540p','720p','1080p'] as const).map(preset =>
    <button disabled={disabled} key={preset} className={!value.source_size_auto&&value.target_mp==null&&value.preset===preset?'selected':''} onClick={() => onChange({ ...manualPhotoResolution(value),preset,target_mp:null })}>{preset}</button>)}
    {hasPhoto&&<button disabled={disabled} className={value.source_size_auto&&value.source_size_explicit?'selected':''} onClick={()=>onChange({...value,ratio_basis:'image',target_mp:null,source_size_auto:true,source_size_explicit:true})}>{t('사진 원본 크기 사용')}</button>}
    {(value.target_mp!=null||value.source_size_auto&&!hasPhoto)&&openAdvanced&&<button disabled={disabled} className="selected custom-resolution" aria-label={t("직접 지정한 해상도")} title={t("직접 지정한 해상도")} onClick={openAdvanced}>{value.source_size_auto?t('사진 기준 자동'):<SlidersHorizontal size={15}/>}</button>}
  </div>
}
