import { t } from '../lib/i18n'
import type { ImageRequest,ProjectRecord } from '../lib/client'
import { ImageSizePicker } from './ImageSizePicker'
export function ImageComposer({ value,disabled,onChange,idPrefix='' }: { value: ImageRequest; disabled: boolean; onChange: (value: ImageRequest) => void; idPrefix?:string;project?:ProjectRecord;onImport?:(files?:File[])=>Promise<string[]>;onProject?:(project:ProjectRecord)=>void;onReadyChange?:()=>void }) {
  return <div className="composer"><div className="composer-heading"><p className="eyebrow">{t("CREATE AN IMAGE")}</p><h2>{t("생각을 한 장으로.")}</h2><p className="muted">{t("분위기, 구도와 표현할 모습을 적어주세요.")}</p></div>
    <div className="setting-row"><label>이미지 엔진</label><span>Z-Image</span></div>
    <label className="stacked-label" htmlFor={idPrefix+'image-prompt'}>{t("프롬프트 작성")}</label><textarea id={idPrefix+'image-prompt'} className="prompt-input" rows={9} placeholder={t("예: 햇살이 들어오는 방, 창가에 놓인 꽃병, 자연스러운 사진")} disabled={disabled} value={value.prompt} onChange={e => onChange({...value,prompt:e.target.value})}/>
    <ImageSizePicker maximum={2048} alignment={16} width={value.width} height={value.height} disabled={disabled} idPrefix={idPrefix} onChange={size=>onChange({...value,width:size.width,height:size.height})}/>
    <div className="setting-row"><label htmlFor={idPrefix+'image-count'}>{t("생성 개수")}</label><select id={idPrefix+'image-count'} disabled={disabled} value={value.num_images} onChange={e=>onChange({...value,num_images:Number(e.target.value)})}>{[1,2,3,4].map(n=><option key={n}>{n}</option>)}</select></div>
    <div className="setting-row"><label htmlFor={idPrefix+'image-seed'}>{t("Seed")}</label><input id={idPrefix+'image-seed'} type="number" min="0" value={value.seed} disabled={disabled} onChange={e=>onChange({...value,seed:Number(e.target.value)})}/></div>
  </div>
}
