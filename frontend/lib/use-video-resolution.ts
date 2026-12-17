import {useEffect,useState} from 'react'
import {api,type VideoRequest,type ResolutionPlan} from './client'
import {errorText,displayText,useLanguage,type UiText} from './i18n'
import type {VideoCapabilities} from './video-models'

// All editors use the same preview inputs and hide responses for an older value.
export function useVideoResolution(value:VideoRequest,caps?:VideoCapabilities){
  useLanguage()
  const image=caps?.input_mode==='references'?value.reference_image_paths?.[0]??null:value.start_image_path
  const key=JSON.stringify({resolution:value.resolution,start_image_path:image,model_id:value.model_id,upscale_factor:value.upscale_factor??2})
  const [response,setResponse]=useState<{key:string;plan:ResolutionPlan|null;error:UiText}|null>(null)
  useEffect(()=>{
    let live=true
    void api<ResolutionPlan>('/resolution/preview',JSON.parse(key)).then(plan=>{
      if(live)setResponse({key,plan,error:''})
    }).catch(error=>{if(live)setResponse({key,plan:null,error:errorText(error)})})
    return()=>{live=false}
  },[key])
  const current=response?.key===key?response:null
  return {plan:current?.plan??null,error:displayText(current?.error??''),loading:!current}
}
