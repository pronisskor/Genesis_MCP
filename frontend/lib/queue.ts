export function queueInput<T extends {prompt:string}>(kind:'image'|'video', request:T) {
  return {kind,title:request.prompt.trim().slice(0,40),request:structuredClone(request)}
}

export function moveQueueIds(items:{id:string}[], index:number, direction:number):string[] {
  const ids=items.map(i=>i.id), next=index+direction
  if(index<0||index>=ids.length||next<0||next>=ids.length)return ids
  const [id]=ids.splice(index,1);ids.splice(next,0,id)
  return ids
}

export function queueGroups<T extends {state?:string}>(items:T[]):{waiting:T[];completed:T[]} {
  return {waiting:items.filter(i=>i.state!=='completed'),completed:items.filter(i=>i.state==='completed')}
}

export function moveWaitingIds(items:{id:string;state?:string}[],id:string,direction:number):string[]{
  const waiting=items.filter(i=>i.state!=='completed'),index=waiting.findIndex(i=>i.id===id),target=waiting[index+direction]
  const ids=items.map(i=>i.id)
  if(index<0||!target)return ids
  const from=ids.indexOf(id),to=ids.indexOf(target.id)
  ids.splice(from,1);ids.splice(to,0,id)
  return ids
}
