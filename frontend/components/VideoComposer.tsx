import type {ReferenceSelection} from './ReferencePicker'
import { t } from '../lib/i18n'
import { type ProjectRecord, type VideoRequest } from '../lib/client'
import { VideoModelSelector } from './VideoModelSelector'
import { VideoReferenceSelection } from './VideoReferenceSelection'
import {selectedVideoModel,type VideoModel,type VideoDraftCache} from '../lib/video-models'
import { PhotoSelection } from './PhotoSelection'
import {withPhotoSize} from '../lib/photo-size-auto'
import {H3PromptInput} from './H3PromptInput'
import {H3ReferenceAudio} from './H3ReferenceAudio'

export function VideoComposer({value,project,disabled,onChange,onImage,onProject,idPrefix='',models,onImport,draftCache,onReferenceSelection}:{value:VideoRequest;project:ProjectRecord;disabled:boolean;onChange:(v:VideoRequest)=>void;onImage:(slot:'start'|'end',file?:File)=>Promise<void>;onProject?:(p:ProjectRecord)=>void;idPrefix?:string;models:VideoModel[];draftCache:VideoDraftCache;onImport:(files?:File[])=>Promise<string[]>;onReferenceSelection?:(value:ReferenceSelection)=>void}){
  const model=selectedVideoModel(models,value),caps=model?.capabilities,ltx=caps?.negative_prompt??false
  const chooseModel=models.length!==1||models[0].id!=='ltx-2.3'||value.model_id!=='ltx-2.3'
  const h3=value.model_id==='minimax-h3'
  const promptId=idPrefix+'video-prompt'
  const audioLimit=caps?.max_reference_audios??0
  return <div className="composer"><div className="composer-heading"><p className="eyebrow">{t("MAKE A SCENE")}</p></div>
    {!idPrefix&&models.length===1&&model?.id==='minimax-h3'?<div className="video-model-selector"><span>{t('영상 모델')}</span><strong>{model.label}</strong></div>
      :chooseModel&&models.length>1&&<VideoModelSelector draftCache={draftCache} value={value} models={models} disabled={disabled} onChange={onChange} idPrefix={idPrefix}/>}
    <label className="stacked-label" htmlFor={promptId}>{ltx?t("긍정 프롬프트"):t("프롬프트 작성")}</label>
    {h3?<H3PromptInput id={promptId} value={value.prompt} disabled={disabled} onChange={prompt=>onChange({...value,prompt})}/>
      :<textarea id={promptId} className="prompt-input" rows={ltx?7:9} placeholder={t("장면, 움직임, 카메라와 소리를 자세히 적어주세요.")} value={value.prompt} disabled={disabled} onChange={e=>onChange({...value,prompt:e.target.value})}/>}
    {ltx&&<div className="negative-prompt-field"><label className="stacked-label" htmlFor={idPrefix+'video-negative'}>{t("부정 프롬프트")}</label><textarea id={idPrefix+'video-negative'} className="prompt-input negative-input" rows={3} placeholder={t("피하고 싶은 움직임, 왜곡, 화질 문제를 적어주세요.")} value={value.negative_prompt} disabled={disabled} onChange={e=>onChange({...value,negative_prompt:e.target.value})}/></div>}
    {caps?.input_mode==='references'?<VideoReferenceSelection onReferenceSelection={onReferenceSelection} value={value} project={project} caps={caps} disabled={disabled} onChange={next=>onChange(withPhotoSize(value,next))} onImport={onImport} onProject={onProject}/>:caps?.input_mode==='start_end'?<PhotoSelection onReferenceSelection={onReferenceSelection} value={value} project={project} disabled={disabled} onChange={next=>onChange(withPhotoSize(value,next))} onImage={onImage} onImport={onImport} onProject={onProject}/>:null}
    {h3&&audioLimit>0&&<H3ReferenceAudio key={project.id} value={value} limit={audioLimit} disabled={disabled} onChange={onChange}/>}
  </div>
}
