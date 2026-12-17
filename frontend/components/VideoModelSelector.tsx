import {t} from '../lib/i18n'
import type {VideoRequest} from '../lib/client'
import {rememberedVideoModel,selectedVideoModel,type VideoModel,type VideoDraftCache} from '../lib/video-models'
export function VideoModelSelector({value,models,draftCache,disabled,onChange,idPrefix=''}:{value:VideoRequest;models:VideoModel[];draftCache:VideoDraftCache;disabled:boolean;onChange:(v:VideoRequest)=>void;idPrefix?:string}){
  const selected=selectedVideoModel(models,value)
  function select(identity:string){const model=models.find(m=>m.id===identity);if(!model)return;onChange(rememberedVideoModel(draftCache,value,model))}
  return <div className="video-model-selector"><label htmlFor={idPrefix+'video-model'}>{t('영상 모델')}</label><select id={idPrefix+'video-model'} value={value.model_id} disabled={disabled} onChange={e=>select(e.target.value)}>
    {!selected&&<option value={value.model_id}>{value.model_id} · {t('설치되지 않음')}</option>}{models.map(model=><option key={model.id} value={model.id}>{model.label}{model.ready?'':' · '+t('준비 필요')}</option>)}</select>
    {!selected?<small role="alert">{t('선택한 영상 모델이 없습니다. 사용할 모델을 선택하세요.')}</small>:!selected.ready&&<small role="status">{selected.reason||t('앱의 생성 모델이 준비되지 않았습니다.')}</small>}
  </div>
}
