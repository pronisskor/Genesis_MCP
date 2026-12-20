import type { VideoRequest, ResultRecord } from './client'

export interface VideoCapabilities {
  input_mode: string; min_reference_images?: number; max_reference_images: number; max_reference_audios?: number
  negative_prompt: boolean; samplers: string[]; duration: {min:number;max?:number;default:number}
  fps: number|null; frame_grid?: {modulus:number;remainder:number}; continuation: boolean; upscale: number
  upscale_range?: {min:number;max:number;default:number;step:number;alignment:number}
  first_pass_steps?: {min:number;max:number;default:number;refine:number}
  refine_steps?: {min:number;max:number;default:number}
  workflow_defaults?: Pick<VideoRequest,'duration_seconds'|'seed'|'h3_randomize_seed'> & {resolution:Partial<VideoRequest['resolution']>}
}
export type VideoDraftCache=Map<string,VideoRequest>
export const ltxVideoFields=['project_id','model_id','prompt','negative_prompt','duration_seconds','fps','seed','start_image_path','end_image_path','reference_image_paths','sampler','upscale_factor','resolution','image_interpolation','image_condition_strength'] as const
export function rememberedVideoModel(cache:VideoDraftCache,value:VideoRequest,model:VideoModel):VideoRequest{
  const key=(modelId:string)=>JSON.stringify([value.project_id,modelId])
  cache.set(key(value.model_id),structuredClone(value))
  const previous=cache.get(key(model.id))
  return previous?{...structuredClone(previous),prompt:value.prompt,seed:value.seed}:selectVideoModel(value,model)
}
export interface VideoModel {id:string;label:string;ready:boolean;reason:string;capabilities:VideoCapabilities}
export const builtinVideoCapabilities:VideoCapabilities={input_mode:'start_end',max_reference_images:0,negative_prompt:true,samplers:['euler','heun'],duration:{min:1,default:5},fps:null,continuation:true,upscale:2}
export function videoModels(models:VideoModel[]|undefined,ready:boolean,track?:string):VideoModel[]{
  const available=track==='base'?models?.filter(model=>model.id==='ltx-2.3'):models
  return available?.length?available:[{id:'ltx-2.3',label:'LTX',ready:models?false:ready,reason:'',capabilities:builtinVideoCapabilities}]
}
export function selectedVideoModel(models:VideoModel[],value:VideoRequest){return models.find(m=>m.id===value.model_id)}
export function selectVideoModel(value:VideoRequest,model:VideoModel):VideoRequest{
  if(model.id==='ltx-2.3')value=Object.fromEntries(ltxVideoFields.map(key=>[key,value[key]])) as Pick<VideoRequest,typeof ltxVideoFields[number]>
  const caps=model.capabilities
  return {...value,model_id:model.id,negative_prompt:caps.negative_prompt?value.negative_prompt:'',
    duration_seconds:Number.isFinite(value.duration_seconds)&&value.duration_seconds>=caps.duration.min&&value.duration_seconds<=(caps.duration.max??Infinity)?value.duration_seconds:caps.duration.default,
    fps:caps.fps??value.fps,sampler:caps.samplers.includes(value.sampler)?value.sampler:caps.samplers[0],
    start_image_path:caps.input_mode==='references'?null:(value.reference_image_paths?.[0]??value.start_image_path),
    end_image_path:caps.input_mode==='references'?null:(value.reference_image_paths?.length?null:value.end_image_path),
    reference_image_paths:caps.input_mode==='references'?(value.reference_image_paths?.length?value.reference_image_paths:[value.start_image_path,value.end_image_path].filter((v):v is string=>!!v)).slice(0,caps.max_reference_images):[],
    upscale_factor:caps.upscale_range?.default??caps.upscale,
    h3_first_pass_steps:caps.first_pass_steps?(value.h3_first_pass_steps??caps.first_pass_steps.default):null,
    resolution:{...value.resolution}}
}
export function validVideoUpscale(factor:number,caps:VideoCapabilities):boolean{
  const range=caps.upscale_range
  return Number.isFinite(factor)&&(range?factor>=range.min&&factor<=range.max:factor===caps.upscale)
}
export function parseVideoUpscale(text:string,caps:VideoCapabilities):number|null{
  if(!text.trim())return null
  const value=Number(text)
  return validVideoUpscale(value,caps)?value:null
}
export function validVideoInputs(value:VideoRequest,caps:VideoCapabilities|undefined):boolean{
  if(!caps)return false
  const refs=value.reference_image_paths??[]
  return Number.isFinite(value.duration_seconds)&&value.duration_seconds>=caps.duration.min&&value.duration_seconds<=(caps.duration.max??Infinity)&&caps.samplers.includes(value.sampler)
    &&validVideoUpscale(value.upscale_factor??caps.upscale,caps)
    &&(caps.first_pass_steps?value.h3_first_pass_steps==null||(Number.isInteger(value.h3_first_pass_steps)&&value.h3_first_pass_steps>=caps.first_pass_steps.min&&value.h3_first_pass_steps<=caps.first_pass_steps.max):value.h3_first_pass_steps==null)
    &&(caps.negative_prompt||!value.negative_prompt)&&(!caps.fps||value.fps===caps.fps)
    &&(caps.input_mode==='references'?refs.length>=(caps.min_reference_images??0)&&refs.length<=caps.max_reference_images&&!value.start_image_path&&!value.end_image_path:!refs.length&&!(value.end_image_path&&!value.start_image_path))
}
// Python round() uses ties-to-even before the provider aligns its video grid.
export function roundHalfEven(value:number):number{
  const low=Math.floor(value),fraction=value-low
  return fraction===.5?low+(low%2):Math.round(value)
}
export function videoFrameCount(seconds:number,caps:VideoCapabilities):number|null{
  if(!caps.fps||!caps.frame_grid)return null
  const {modulus,remainder}=caps.frame_grid,n=Math.max(remainder,roundHalfEven(seconds*caps.fps))
  return n+((remainder-n%modulus)+modulus)%modulus
}
export function videoFromImage(value:VideoRequest,path:string,caps:VideoCapabilities):VideoRequest{
  return caps.input_mode==='references'?{...value,start_image_path:null,end_image_path:null,reference_image_paths:[path]}:{...value,start_image_path:path,end_image_path:null,reference_image_paths:[]}
}
export function canContinueVideo(result:ResultRecord):boolean{
  const model=result.metadata?.model_id??'ltx-2.3'
  return model==='minimax-h3'||(model==='ltx-2.3'&&result.metadata?.continuation_enabled!==false)
}
