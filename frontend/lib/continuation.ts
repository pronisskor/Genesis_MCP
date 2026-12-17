import type {ResultRecord, VideoRequest, ChatView} from './client'

export interface ContinuationContext {
  source_result_id:string; mode:'agent'|'shortcut'; duration_seconds:number
  seed?:number|null; sampler:'euler'|'heun'
}
export function shortcutContext(message:string,kind:string,source:ResultRecord|null,hasAttachments:boolean,defaults:VideoRequest|null):ContinuationContext|undefined{
  if(kind!=='video'||hasAttachments||!source||!['1','2','3'].includes(message.trim()))return undefined
  return {source_result_id:source.id,mode:'shortcut',duration_seconds:defaults?.duration_seconds??8,
    sampler:defaults?.sampler==='heun'?'heun':'euler'}
}
export function continuationReceipt(view:ChatView,requestId:string){
  const messages=view.conversation.messages.filter(m=>m.turn_id===requestId)
  const block=messages.flatMap(m=>m.prompt_blocks??[]).find(b=>b.kind==='video')
  const accepted=messages.some(m=>m.action==='continue_video'&&m.ok===true)
  return {accepted,prompt:block?.text,negative:block?.negative_prompt??'',
    error:messages.filter(m=>m.role==='error').at(-1)?.content??''}
}
