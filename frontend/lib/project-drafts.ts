import {defaultImage,defaultVideo,type ImageRequest,type ProjectRecord,type VideoRequest} from './client'
import {ltxVideoFields,selectVideoModel,type VideoModel} from './video-models'

function fields(value:Record<string,unknown>,keys:readonly string[]){
  return Object.fromEntries(keys.filter(key=>Object.hasOwn(value,key)).map(key=>[key,value[key]]))
}
export function projectVideoDraft(project:ProjectRecord,models:VideoModel[]):VideoRequest{
  const original=project.requests.video,defaults=defaultVideo(project.id)
  const supported=models.find(model=>model.id===(original?.model_id??'ltx-2.3'))
  const model=supported??models.find(model=>model.id==='ltx-2.3')??models[0]
  if(!model)return defaults
  const stored=!supported?project.requests.model_drafts?.video?.[model.id]:undefined
  const raw=(stored??original??{}) as Record<string,unknown>
  if(model.id==='minimax-h3'){
    const workflow=model.capabilities.workflow_defaults
    const base:VideoRequest={...defaults,...workflow,duration_seconds:workflow?.duration_seconds??model.capabilities.duration.default,
      resolution:{...defaults.resolution,...workflow?.resolution},h3_refine_steps:model.capabilities.refine_steps?.default}
    if(stored||supported)return {...base,...raw,model_id:model.id,project_id:project.id} as VideoRequest
    if(original)return selectVideoModel({...base,...original} as VideoRequest,model)
    return selectVideoModel(base,model)
  }
  if(model.id!=='ltx-2.3')return {...defaults,...raw,project_id:project.id} as VideoRequest
  const value={...defaults,...fields(raw,ltxVideoFields),project_id:project.id} as VideoRequest
  value.resolution={...defaults.resolution,...fields((raw.resolution??{}) as Record<string,unknown>,Object.keys(defaults.resolution))}
  return selectVideoModel(value,model)
}
export function projectImageDraft(project:ProjectRecord):ImageRequest{
  const defaults=defaultImage(project.id),original=(project.requests.image??{}) as Record<string,unknown>
  const keys=Object.keys(defaults),compatible=Object.keys(original).every(key=>keys.includes(key))
  const identity=String((defaults as Record<string,unknown>).model_id??(defaults as Record<string,unknown>).image_model??'default')
  const raw=(!compatible?project.requests.model_drafts?.image?.[identity]:undefined)??original
  const selected=typeof raw.model_id==='string'&&raw.model_id!==defaults.model_id?{prompt:raw.prompt??''}:raw
  return {...defaults,...fields(selected,keys),project_id:project.id,model_id:defaults.model_id} as ImageRequest
}
