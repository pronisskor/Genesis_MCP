import { t } from '../lib/i18n'
import { SlidersHorizontal } from 'lucide-react'
import type { VideoRequest,ResolutionPlan } from '../lib/client'
import type {VideoCapabilities} from '../lib/video-models'
import { DurationControl } from './DurationControl'
import { AspectRatioPicker } from './AspectRatioPicker'
import { ResolutionPicker } from './ResolutionPicker'
import { ResolutionPreview } from './ResolutionPreview'
import { VideoUpscaleControl } from './VideoUpscaleControl'
import {hasPrimaryPhoto,manualPhotoResolution,photoRatio} from '../lib/photo-size-auto'

export function VideoSettingsControls({value,plan,disabled,onChange,onAdvanced,onDurationValidity,onUpscaleValidity,upscaleRevision=0,idPrefix='',caps}:{value:VideoRequest;plan:ResolutionPlan|null;disabled:boolean;onChange:(request:VideoRequest)=>void;onAdvanced:()=>void;onDurationValidity:(valid:boolean)=>void;onUpscaleValidity:(valid:boolean)=>void;upscaleRevision?:number;idPrefix?:string;caps?:VideoCapabilities}){
  return <div className="video-settings-controls">
    <DurationControl caps={caps} idPrefix={idPrefix} value={value.duration_seconds} disabled={disabled} onChange={duration_seconds=>onChange({...value,duration_seconds})} onValidityChange={onDurationValidity}/>
    <div className="toolbar-divider"/>
    <div className="toolbar-field"><span>{t("화면 비율")}</span><AspectRatioPicker value={value.resolution.ratio} displayValue={photoRatio(plan)} disabled={disabled||!!value.resolution.source_size_auto&&!plan} onChange={ratio=>onChange({...value,resolution:{...manualPhotoResolution(value.resolution,plan?.target_mp),ratio,ratio_basis:'video'}})}/></div>
    <div className="toolbar-divider"/>
    <div className="toolbar-field resolution-toolbar-field"><span title={caps?.upscale_range?t('프리셋은 2배 기준이며 최종 크기는 선택한 배율에 따라 달라집니다.'):undefined}>{caps?.upscale_range?t('기준 해상도'):t("해상도")}</span><div className="resolution-settings-row">
      <ResolutionPicker value={value.resolution} disabled={disabled} hasPhoto={hasPrimaryPhoto(value,caps?.input_mode)} onChange={resolution=>onChange({...value,resolution})} openAdvanced={onAdvanced}/>
      <div className="output-resolution"><ResolutionPreview plan={plan} compact/></div>
      <VideoUpscaleControl key={value.model_id+':'+upscaleRevision} idPrefix={idPrefix} value={value.upscale_factor??2} caps={caps} disabled={disabled||!!value.resolution.source_size_auto&&!plan} onChange={upscale_factor=>onChange({...value,upscale_factor,resolution:manualPhotoResolution(value.resolution,plan?.target_mp)})} onValidityChange={onUpscaleValidity}/>
      <button className="advanced-button" disabled={disabled} onClick={onAdvanced}><SlidersHorizontal size={14}/>{t("고급설정")}</button>
    </div></div>
  </div>
}
