import type {QueueRecord,VideoRequest} from './client'
import type {UiText} from './i18n'

export function isH3QueueStart(track:string|undefined,queue:QueueRecord|null):boolean {
  if(track!=='minimax-h3-16gb')return false
  const waiting=queue?.items?.filter(item=>item.state!=='completed')??[]
  return waiting.length>0&&waiting.every(item=>item.kind==='video'&&(item.request as VideoRequest).model_id==='minimax-h3')
}

export function queueStartNotice(current:UiText,previous:string,display:(value:UiText)=>string):UiText {
  const key=typeof current==='string'?current:current.key
  return key==='현재 목록 작업을 처리 중입니다.'||display(current)===previous?'':current
}
