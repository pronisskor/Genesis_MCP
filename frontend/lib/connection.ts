export const effortLabels:Record<string,string>={none:'없음',minimal:'최소',low:'낮음',medium:'보통',high:'높음',xhigh:'매우 높음',max:'최대',ultra:'울트라'}
import type { ConnectionInput } from './client'
type Effort=ConnectionInput['reasoning_effort']
export interface Choice{id:string;efforts:Effort[];default_effort?:Effort;is_default?:boolean}
export function selection(models:Choice[],model:string,effort:Effort):{model:string;reasoning_effort:Effort}{
  const choice=model?models.find(v=>v.id===model):models.find(v=>v.is_default)||models[0]
  if(!choice)return {model,reasoning_effort:effort}
  return {model:choice.id,reasoning_effort:choice.efforts.includes(effort)?effort:choice.default_effort||choice.efforts[0]||''}
}
export function connectionMatches(a:{provider:string;model:string;reasoning_effort?:string;executable?:string},b:{provider:string;model?:string;reasoning_effort?:string;executable?:string}){
  return a.provider===b.provider&&a.model===b.model&&(a.reasoning_effort||'')===(b.reasoning_effort||'')&&(a.executable||'')===(b.executable||'')
}
