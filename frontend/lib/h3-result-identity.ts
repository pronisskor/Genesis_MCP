import type * as ReactTypes from 'react'
import type {QueueItem} from './client'

type Entry={kind:string;title:string;request:unknown}
export function queueEditIdentity(item:QueueItem|null|undefined,editId:string|undefined,items:QueueItem[]=[]){
  if(!item||item.id!==editId||item.kind!=='video'||(item.request as {model_id?:string}).model_id!=='minimax-h3')return null
  const index=items.findIndex(row=>row.id===editId),current=index>=0?items[index]:item
  const prompt=(current.request as {prompt?:string}).prompt??''
  return {position:index>=0?index+1:null,title:current.title||prompt.slice(0,40)}
}
export function preserveQueueTitle<T extends Entry>(entry:T,item:QueueItem|null|undefined,editId:string|undefined,items:QueueItem[]=[]):T{
  if(entry.kind!=='video'||(entry.request as {model_id?:string}).model_id!=='minimax-h3'||!queueEditIdentity(item,editId,items))return entry
  const current=items.find(row=>row.id===editId)??item
  return current?.title?{...entry,title:current.title}:entry
}
const seconds=(value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value)&&value>0
export function savedPlaybackSeconds(metadata:Record<string,unknown>|undefined):number|null{
  if(!metadata)return null
  const validated=metadata.media_validation as Record<string,unknown>|undefined
  const continuation=metadata.continuation as Record<string,unknown>|undefined
  for(const value of [validated?.duration_seconds,continuation?.total_seconds,metadata.duration_seconds])if(seconds(value))return value
  for(const value of [validated,metadata])if(value&&seconds(value.frame_count)&&seconds(value.fps))return value.frame_count/value.fps
  return null
}
export function formatPlaybackSeconds(value:number|null):string{
  if(!seconds(value))return '—'
  const ticks=Math.round(value*100),whole=Math.floor(ticks/100),fraction=ticks%100
  const hours=Math.floor(whole/3600),minutes=Math.floor(whole/60)%60,rest=String(whole%60).padStart(2,'0')
  const time=hours?`${hours}:${String(minutes).padStart(2,'0')}:${rest}`:`${minutes}:${rest}`
  return fraction?time+'.'+String(fraction).padStart(2,'0').replace(/0$/,''):time
}
export function createH3QueueIdentity(React:typeof ReactTypes){
  return function H3QueueIdentity({item,editId,items,modelId,korean}:{item:QueueItem|null;editId?:string;items?:QueueItem[];modelId?:string;korean:boolean}){
    const value=modelId==='minimax-h3'?queueEditIdentity(item,editId,items):null
    if(!value)return null
    return React.createElement('div',{className:'h3-queue-identity','aria-label':korean?'목록 번호와 제목':'Queue number and title'},
      React.createElement('span',{className:'h3-queue-number'},value.position===null?(korean?'목록 항목':'Queue item'):(korean?`${value.position}번`:`#${value.position}`)),
      React.createElement('strong',{className:'h3-queue-title'},value.title))
  }
}
export function createH3PlaybackDuration(React:typeof ReactTypes){
  return function H3PlaybackDuration({metadata,media,korean}:{metadata?:Record<string,unknown>;media:ReactTypes.RefObject<HTMLVideoElement>;korean:boolean}){
    const [observed,setObserved]=React.useState<number|null>(null)
    React.useEffect(()=>{
      const video=media.current;if(!video)return
      const update=()=>setObserved(seconds(video.duration)?video.duration:null),empty=()=>setObserved(null)
      if(video.readyState>=1)update()
      video.addEventListener('loadedmetadata',update);video.addEventListener('durationchange',update);video.addEventListener('emptied',empty)
      return()=>{video.removeEventListener('loadedmetadata',update);video.removeEventListener('durationchange',update);video.removeEventListener('emptied',empty)}
    },[media])
    const label=(korean?'영상 길이 ':'Video length ')+formatPlaybackSeconds(observed??savedPlaybackSeconds(metadata))
    return React.createElement('span',{className:'h3-result-playback','aria-label':label,title:label},label)
  }
}
