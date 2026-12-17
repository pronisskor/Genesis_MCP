import type {VideoRequest,ResolutionRequest,ResolutionPlan} from './client'

export function hasPrimaryPhoto(value:VideoRequest,inputMode='start_end'):boolean{
  return inputMode==='references'?!!value.reference_image_paths?.[0]:inputMode==='start_end'&&!!value.start_image_path
}
// Old automatic drafts did not record a deliberate photo-size choice.
export function normalizePhotoSize(value:ResolutionRequest,fallback:ResolutionRequest):ResolutionRequest{
  return value.source_size_auto&&!value.source_size_explicit?manualPhotoResolution(fallback):value
}
export function withPhotoSize(previous:VideoRequest,next:VideoRequest):VideoRequest{
  if(previous.project_id!==next.project_id)return next
  const resolution=normalizePhotoSize(next.resolution,previous.resolution)
  return resolution===next.resolution?next:{...next,resolution}
}
export function manualPhotoResolution(value:ResolutionRequest,previewMP?:number):ResolutionRequest{
  return {...value,source_size_auto:false,source_size_explicit:false,ratio_basis:value.source_size_auto?'video':value.ratio_basis,target_mp:value.source_size_auto?previewMP??value.target_mp:value.target_mp}
}
export function photoRatio(plan:ResolutionPlan|null):string|undefined{
  const width=plan?.source_width,height=plan?.source_height
  if(plan?.ratio_basis!=='image'||!width||!height)return undefined
  let a=width,b=height;while(b)[a,b]=[b,a%b]
  return `${width/a}:${height/a}`
}
// Display a familiar ratio without changing the exact source ratio or selection.
export function compactPhotoRatio(ratio:string|undefined):string|undefined{
  if(!ratio)return undefined
  const [width,height]=ratio.split(':').map(Number)
  if(!Number.isFinite(width)||!Number.isFinite(height)||width<=0||height<=0)return undefined
  const actual=width/height
  const familiar=['1:1','16:9','9:16','4:3','3:4','3:2','2:3','2:1','1:2']
    .map(label=>{const [x,y]=label.split(':').map(Number);return {label,error:Math.abs(Math.log(actual/(x/y)))}})
    .sort((a,b)=>a.error-b.error)[0]
  if(familiar.error<=Math.log(1.01))return familiar.label
  return width>=height?`${Number((width/height).toFixed(2))}:1`:`1:${Number((height/width).toFixed(2))}`
}
