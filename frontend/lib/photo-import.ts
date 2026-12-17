import type {VideoRequest} from './client'
import type {UiText} from './i18n'

export function connectVideoPhotos(value:VideoRequest,paths:string[],mode:'start_end'|'references',maximum:number){
  const request={...value}
  let attached=0
  if(mode==='references'){
    const added=paths.slice(0,Math.max(0,maximum-(value.reference_image_paths?.length??0)))
    request.reference_image_paths=[...(value.reference_image_paths??[]),...added]
    attached=added.length
  }else{
    for(const slot of ['start_image_path','end_image_path'] as const){
      if(!request[slot]&&attached<paths.length)request[slot]=paths[attached++]
    }
  }
  return {request,attached}
}

export function photoImportNotice(total:number,attached=total):UiText{
  return attached===total?{key:'사진 {0}장을 보관했습니다.',params:{0:total}}:
    {key:'사진 {0}장을 보관하고 이 작업에 {1}장을 연결했습니다. 나머지는 레퍼런스에서 선택하세요.',params:{0:total,1:attached}}
}
