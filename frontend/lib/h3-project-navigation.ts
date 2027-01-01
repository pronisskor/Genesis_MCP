import type {ProjectRecord} from './client'

export type H3View=ProjectRecord&{h3_results_total?:number;h3_results_offset?:number;h3_revision?:string}
type Request=<T>(route:string,body?:unknown,method?:string,signal?:AbortSignal,progress?:(fraction:number)=>void)=>Promise<T>
type Drafts=Record<string,unknown>
type Entry={view:H3View;baseline:Drafts;local:Drafts;saved:Drafts;queue:Promise<unknown>;scroll:number;bytes:number;loadingMore?:Promise<void>}
const clone=<T>(value:T):T=>value===undefined?value:JSON.parse(JSON.stringify(value))
function serial(value:unknown):string{return JSON.stringify(value,(_key,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.entries(v).sort(([a],[b])=>a.localeCompare(b))):v)}

export class H3ProjectNavigation {
  private entries=new Map<string,Entry>()
  private deletedResults=new Map<string,Set<string>>()
  private reads=new Map<string,{abort:AbortController;promise:Promise<H3View>}>()
  private epoch=0
  private selected:string|null=null
  private workspace=''
  get workspaceId(){return this.workspace}
  private request?:Request
  private publish?: (view:H3View)=>void
  private observed?:{id:string;drafts:Drafts}
  configure(request:Request,publish?:(view:H3View)=>void){this.request=request;if(publish)this.publish=publish}
  async list(request:Request,progress?:(fraction:number)=>void):Promise<ProjectRecord[]>{
    this.configure(request)
    const data=await request<{workspace:string;projects:H3View[]}>('/h3/projects',undefined,undefined,undefined,progress)
    if(this.workspace&&this.workspace!==data.workspace)this.reset()
    this.workspace=data.workspace
    return data.projects
  }
  private key(id:string){return `minigene.h3.draft-recovery.v1:${this.workspace}:${id}`}
  private recovered(id:string):Drafts{try{return this.workspace?JSON.parse(localStorage.getItem(this.key(id))||'{}'):{}}catch{return {}}}
  private journal(id:string,value:Drafts){try{if(this.workspace){if(Object.keys(value).length)localStorage.setItem(this.key(id),JSON.stringify(value));else localStorage.removeItem(this.key(id))}}catch{/* The in-memory write queue remains authoritative when browser storage is unavailable. */}}
  private entry(view:H3View):Entry {
    let entry=this.entries.get(view.id)
    if(!entry){entry={view:clone(view),baseline:{},local:this.recovered(view.id),saved:{},queue:Promise.resolve(),scroll:0,bytes:JSON.stringify(view).length*2};this.entries.set(view.id,entry)}
    this.entries.delete(view.id);this.entries.set(view.id,entry)
    this.prune()
    return entry
  }
  private prune(){
    let bytes=0;for(const entry of this.entries.values())bytes+=entry.bytes
    for(const [id,entry]of this.entries){if(this.entries.size<=8&&bytes<=16*1024*1024)break;if(id===this.selected||Object.entries(entry.local).some(([kind,value])=>serial(value)!==serial(entry.saved[kind])))continue;bytes-=entry.bytes;this.entries.delete(id)}
  }
  private merged(entry:Entry,view:H3View):H3View{
    const removed=this.deletedResults.get(view.id)
    return {...clone(view),results:view.results.filter(row=>!removed?.has(row.id)),requests:{...clone(view.requests),...clone(entry.local)}} as H3View
  }
  select(view:H3View){
    this.selected=view.id;const ticket=++this.epoch
    for(const [id,read]of this.reads)if(id!==view.id){read.abort.abort();this.reads.delete(id)}
    const entry=this.entry(view)
    entry.view={...entry.view,name:view.name,updated_at:view.updated_at}
    return {ticket,view:this.merged(entry,entry.view)}
  }
  current(ticket:number,id:string){return this.epoch===ticket&&this.selected===id}
  leave(){this.selected=null;this.epoch++;for(const read of this.reads.values())read.abort.abort();this.reads.clear()}
  remove(id:string){if(this.selected===id)this.leave();this.entries.delete(id);this.deletedResults.delete(id);this.journal(id,{})}
  removeResult(id:string,resultId:string){
    const removed=this.deletedResults.get(id)??new Set<string>()
    if(removed.has(resultId))return
    removed.add(resultId);this.deletedResults.set(id,removed)
    const read=this.reads.get(id);read?.abort.abort();this.reads.delete(id)
    const entry=this.entries.get(id)
    if(!entry)return
    entry.view={...entry.view,results:entry.view.results.filter(row=>row.id!==resultId),h3_revision:'',h3_results_total:Math.max(0,(entry.view.h3_results_total??entry.view.results.length)-1)}
    entry.bytes=JSON.stringify(entry.view).length*2
    if(this.selected===id)this.publish?.(entry.view)
  }
  reset(){this.leave();this.entries.clear();this.deletedResults.clear();this.observed=undefined}
  displayed(view:H3View,drafts:Drafts){
    const entry=this.entry(view);entry.view=this.merged(entry,view)
    // Seed normalized form defaults, so merely opening a project does not rewrite it.
    entry.baseline=clone(drafts)
    for(const [kind,value]of Object.entries(drafts))if(!(kind in entry.saved)&&!(kind in entry.local))entry.saved[kind]=clone(value)
  }
  observe(view:H3View|null,drafts:Drafts){
    if(!view)return
    this.observed={id:view.id,drafts:clone(drafts)}
    const entry=this.entries.get(view.id)??this.entry(view)
    if(!this.selected)this.selected=view.id
    for(const [kind,value]of Object.entries(drafts)){
      if(value!=null&&(serial(value)!==serial(entry.baseline[kind])||(kind in entry.local&&serial(value)!==serial(entry.local[kind])))){
        entry.local[kind]=clone(value);(entry.view.requests as Drafts)[kind]=clone(value)
      }
    }
  }
  async load(id:string,request:Request=this.request!,progress?:(fraction:number)=>void):Promise<H3View>{
    this.configure(request)
    const pending=this.reads.get(id);if(pending)return pending.promise
    const abort=new AbortController(),limit=Math.max(24,this.entries.get(id)?.view.results.filter(row=>row.media_type==='video/mp4'&&row.metadata?.model_id==='minimax-h3').length||0)
    const promise=request<H3View>(`/projects/${id}/h3-view?limit=${Math.min(limit,10000)}`,undefined,undefined,abort.signal,progress).then(view=>{
      if(abort.signal.aborted)throw new DOMException('Aborted','AbortError')
      const entry=this.entry(view);entry.view=this.merged(entry,view);entry.bytes=JSON.stringify(entry.view).length*2;this.prune();return entry.view
    }).finally(()=>{if(this.reads.get(id)?.abort===abort)this.reads.delete(id)})
    this.reads.set(id,{abort,promise});return promise
  }
  get(id:string){return this.entries.get(id)?.view}
  async more(id:string):Promise<void>{
    const entry=this.entries.get(id);if(!entry||!this.request)return
    if(entry.loadingMore)return entry.loadingMore
    const work=(async()=>{
      const offset=entry.view.results.filter(row=>row.media_type==='video/mp4'&&row.metadata?.model_id==='minimax-h3').length
      const page=await this.request!<H3View>(`/projects/${id}/h3-view?offset=${offset}&limit=24`)
      if(!this.entries.has(id))return
      if(page.h3_revision!==entry.view.h3_revision){const fresh=await this.load(id);if(this.selected===id)this.publish?.(fresh);return}
      const ids=new Set(entry.view.results.map(row=>row.id)),removed=this.deletedResults.get(id)
      entry.view={...entry.view,h3_results_total:page.h3_results_total,results:[...page.results.filter(row=>!ids.has(row.id)&&!removed?.has(row.id)),...entry.view.results]}
      entry.bytes=JSON.stringify(entry.view).length*2
      if(this.selected===id)this.publish?.(entry.view)
    })().finally(()=>{entry.loadingMore=undefined})
    entry.loadingMore=work;return work
  }
  async save(id:string,drafts:Drafts,write:(kind:string,value:unknown)=>Promise<unknown>,deleted:()=>boolean){
    const entry=this.entries.get(id)
    if(!entry)return
    this.observe(entry.view,drafts)
    const values=clone(drafts)
    this.journal(id,entry.local)
    const next=entry.queue.catch(()=>undefined).then(async()=>{
      for(const [kind,value]of Object.entries(values)){
        if(deleted())return
        if(value==null||serial(value)===serial(entry.saved[kind]))continue
        await write(kind,value);entry.saved[kind]=clone(value)
      }
      if(Object.entries(entry.local).every(([kind,value])=>serial(value)===serial(entry.saved[kind])))this.journal(id,{})
      this.prune()
    })
    entry.queue=next;return next
  }
  scroll(id:string,value?:number){const entry=this.entries.get(id);if(!entry)return 0;if(value!==undefined)entry.scroll=value;return entry.scroll}
  async open(view:H3View,options:{persist:boolean;save:()=>Promise<unknown>;normalize:(view:H3View)=>Drafts;apply:(view:H3View,drafts:Drafts)=>void;error:(error:unknown)=>void;source:()=>string|null;expectedSource?:string|null;progress?:(fraction:number)=>void}){
    if(options.expectedSource!==undefined&&options.source()!==options.expectedSource)throw new Error('프로젝트가 변경되었습니다.')
    if(options.persist)void options.save().catch(options.error)
    const {ticket,view:cached}=this.select(view)
    const show=(value:H3View)=>{const drafts=options.normalize(value);this.displayed(value,drafts);options.apply(value,drafts)}
    show(cached)
    try{const fresh=await this.load(view.id,this.request!,value=>{if(this.current(ticket,view.id))options.progress?.(value)});if(this.current(ticket,view.id))show(fresh)}
    catch(error){if(this.current(ticket,view.id)&&(error as Error).name!=='AbortError')options.error(error)}
  }
}

let navigator:H3ProjectNavigation|undefined
export function getProjectNavigator(){return navigator??=new H3ProjectNavigation()}
