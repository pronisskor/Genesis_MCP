export interface CompletionEvent {id:string;state:string;kind:string;project_id:string}
export class CompletionTracker {
  private done=new Set<string>()
  receive<T extends CompletionEvent>(events:T[],baseline=false):T[]{
    const ready:T[]=[]
    for(const event of events){
      if(!['completed','failed','cancelled'].includes(event.state))continue
      if(this.done.has(event.id))continue
      this.done.add(event.id)
      if(!baseline&&event.state!=='cancelled')ready.push(event)
    }
    return ready
  }
}
