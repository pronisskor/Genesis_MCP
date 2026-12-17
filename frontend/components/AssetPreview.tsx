import {useEffect,useRef} from 'react'
import {X} from 'lucide-react'
import {t} from '../lib/i18n'
import {inputUrl,type Material} from '../lib/client'
import {ChatMaterials} from './ChatMaterials'
import {mediaRegistry} from '../lib/media-registry'
import {mediaKey} from '../lib/app-operations'

export interface AssetPreviewValue {key:string;projectId:string;kind:'result'|'reference'|'input'|'material'|'upscale'|'cut_source';assetId:string;url?:string;video?:boolean;material?:Material;title?:string;info?:{width:number;height:number;duration?:number|null;fps?:number|null;has_audio?:boolean}}
export function AssetPreview({value,onReady,onError,onClose}:{value:AssetPreviewValue;onReady:(key:string)=>void;onError:(error:string)=>void;onClose:()=>void}){
  const media=useRef<HTMLVideoElement>(null),image=useRef<HTMLImageElement>(null),close=useRef<HTMLButtonElement>(null)
  useEffect(()=>{close.current?.focus();const key=(event:KeyboardEvent)=>{if(event.key==='Escape')onClose()};document.addEventListener('keydown',key);return()=>document.removeEventListener('keydown',key)},[value.key,onClose])
  useEffect(()=>{if(media.current)return mediaRegistry.register(mediaKey(value.projectId,value.kind==='upscale'?'upscale':value.kind==='cut_source'?'cut_source':'result',value.assetId),media.current)},[value.key,value.projectId])
  useEffect(()=>{
    const video=media.current,picture=image.current
    const videoReady=value.video&&video&&video.readyState>=1&&video.currentSrc===video.src
    const imageReady=!value.video&&picture?.complete&&picture.naturalWidth>0&&picture.currentSrc===picture.src
    if(value.kind==='material'||videoReady||imageReady)onReady(value.key)
  },[value.key])
  return <div className="modal-overlay"><section className="modal operation-preview" role="dialog" aria-modal="true" aria-label={t('선택한 자료 미리보기')}><header><strong>{value.material?.name||value.title||value.assetId}</strong><button ref={close} className="icon-button" aria-label={t('미리보기 닫기')} onClick={onClose}><X size={18}/></button></header>{value.info&&<p className="muted">{value.info.width} × {value.info.height}{value.info.duration!=null&&` · ${value.info.duration.toFixed(2)}${t('초')}`}{value.info.fps!=null&&` · ${value.info.fps} FPS`}</p>}{value.material?<><ChatMaterials projectId={value.projectId} ids={[value.material.id]} materials={[value.material]}/><div className="material-files">{value.material.files.filter(file=>file.kind==='image').map(file=><img key={file.id} src={inputUrl(value.projectId,Number(file.reference?.split(':')[1]))} alt={file.name}/>)}</div></>:value.video?<video ref={media} controls src={value.url} onLoadedMetadata={()=>onReady(value.key)} onError={()=>onError(t('자료를 열지 못했습니다.'))}/>:<img ref={image} src={value.url} alt={value.assetId} onLoad={()=>onReady(value.key)} onError={()=>onError(t('자료를 열지 못했습니다.'))}/>}</section></div>
}
