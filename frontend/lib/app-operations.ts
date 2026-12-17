import type {AppPreferences,Bridge,ProjectRecord} from './client'

export interface AgentUiContext {
  revision:number
  project_id:string|null
  tab:'home'|'image'|'video'|'upscale'|'cut'
  selection:{result_id?:string;reference_folder_id?:string;reference_ids?:string[];upscale_source_id?:string;cut_source_id?:string;cut_analysis_id?:string;cut_edit_id?:string;cut_edit_version?:number}
}
export interface DesktopCommand {command_id:string;invocation_id:string;operation_id:string;arguments:Record<string,unknown>;project_id?:string|null;expected_ui_revision?:number|null;state:string}
export type ReceiptState='completed'|'failed'|'cancelled'|'interrupted'|'waiting_user'
export interface DesktopReceipt {consumer_id:string;state:ReceiptState;result?:Record<string,unknown>;error?:string;ui_revision?:number}
export interface OperationProgress {waiting:()=>Promise<void>}
export type OperationHandler=(argumentsValue:Record<string,unknown>,progress:OperationProgress)=>Promise<Record<string,unknown>>
export type OperationHandlers=Record<string,OperationHandler>
export class OperationCancelled extends Error {constructor(message='선택을 취소했습니다.'){super(message)}}
export function chatRoute(projectId:string|null|undefined){return projectId?`/projects/${encodeURIComponent(projectId)}/chat`:'/app/chat'}
export function makeUiContext(revision:number,projectId:string|null,tab:AgentUiContext['tab'],selection:AgentUiContext['selection']):AgentUiContext {
  return {revision,project_id:projectId,tab,selection:structuredClone(selection)}
}
export function savedUiRevision(){try{const value=Number(localStorage.getItem('genesis-agent-ui-revision'));return Number.isSafeInteger(value)&&value>=0?value:0}catch{return 0}}
export function saveUiRevision(value:number){try{localStorage.setItem('genesis-agent-ui-revision',String(value))}catch{/* The command journal separately rejects effects when durable storage is unavailable. */}}
export class AppOperationDispatcher {
  private transitions=new Map<number,{revision:number;project_id:string|null;origin:string|null}>()
  constructor(private handlers:OperationHandlers,private context:()=>Pick<AgentUiContext,'revision'|'project_id'>){}
  async execute(command:DesktopCommand,waiting:()=>Promise<void>=async()=>{}){
    if(!Object.hasOwn(this.handlers,command.operation_id))throw Error('지원하지 않는 앱 기능입니다.')
    const context=this.context()
    const expected=command.expected_ui_revision,transition=expected==null?undefined:this.transitions.get(expected)
    const followed=transition?.revision===context.revision&&transition.project_id===context.project_id
    if(expected!=null&&expected!==context.revision&&!followed)throw Error('화면 선택이 변경되었습니다. 현재 대상을 다시 확인하세요.')
    const owner=command.project_id==='app-agent-workspace'?null:command.project_id
    if(command.operation_id.startsWith('ui.')&&command.operation_id!=='ui.home'&&owner!==undefined&&owner!==context.project_id&&!(followed&&transition?.origin===owner))
      throw Error('현재 화면과 다른 프로젝트의 요청입니다.')
    if(!command.arguments||typeof command.arguments!=='object'||Array.isArray(command.arguments))throw Error('앱 기능의 입력을 확인하세요.')
    const result=await this.handlers[command.operation_id](command.arguments,{waiting})
    if(expected!=null){const after=this.context();this.transitions.set(expected,{revision:after.revision,project_id:after.project_id,origin:transition?.origin??owner??null})}
    return result
  }
}
function canonical(value:unknown):string {
  if(Array.isArray(value))return '['+value.map(canonical).join(',')+']'
  if(value&&typeof value==='object')return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+canonical((value as Record<string,unknown>)[k])).join(',')+'}'
  return JSON.stringify(value)??'null'
}
export interface OwnedDesktopCommand extends DesktopCommand {consumer_id?:string|null;cancel_requested?:boolean;error?:string|null;result?:Record<string,unknown>}
export class ClaimedCommandExecutor {
  private sequence:Promise<unknown>=Promise.resolve()
  constructor(private options:{consumerId:string;read:(id:string)=>Promise<OwnedDesktopCommand>;dispatch:(command:DesktopCommand,waiting:()=>Promise<void>)=>Promise<Record<string,unknown>>}){}
  execute(command:DesktopCommand,waiting:()=>Promise<void>=async()=>{}){
    const next=this.sequence.catch(()=>undefined).then(async()=>{
      const current=await this.options.read(command.command_id)
      if(current.consumer_id!==this.options.consumerId)throw Error('이 앱 작업의 처리 권한이 변경되었습니다.')
      if(current.invocation_id!==command.invocation_id||current.operation_id!==command.operation_id||canonical(current.arguments)!==canonical(command.arguments))throw Error('대기 중인 앱 작업의 내용이 변경되었습니다.')
      if(current.state==='completed')return current.result??{}
      if(current.cancel_requested||current.state==='cancelled')throw new OperationCancelled(current.error||'후속 작업을 취소했습니다.')
      if(current.state!=='claimed'&&current.state!=='waiting_user')throw Error('앱 작업의 실행 상태를 다시 확인하세요.')
      return this.options.dispatch(command,waiting)
    })
    this.sequence=next;return next
  }
}
type Journal={fingerprint:string;receipt?:Omit<DesktopReceipt,'consumer_id'>;command?:DesktopCommand;consumer_id?:string;acknowledged?:boolean}
export class DesktopCommandRunner {
  private active=new Map<string,Promise<void>>()
  private pendingReceipts=new Map<string,DesktopCommand>()
  constructor(private options:{consumerId:string;storage:Pick<Storage,'getItem'|'setItem'>&Partial<Pick<Storage,'length'|'key'>>;execute:(command:DesktopCommand,waiting:()=>Promise<void>)=>Promise<Record<string,unknown>>;ack:(id:string,body:DesktopReceipt)=>Promise<unknown>;revision?:()=>number;onError?:(error:unknown)=>void}){}
  handle(command:DesktopCommand):Promise<void>{
    const current=this.active.get(command.command_id);if(current)return current
    const pending=this.run(command).catch(error=>this.options.onError?.(error)).finally(()=>this.active.delete(command.command_id))
    this.active.set(command.command_id,pending);return pending
  }
  async retryReceipts(){await Promise.all([...this.pendingReceipts.values()].map(command=>this.handle(command)))}
  async restorePending(){
    const storage=this.options.storage
    if(!storage.key)return
    const commands:DesktopCommand[]=[]
    for(let index=0;index<(storage.length??0);index++){
      const key=storage.key(index);if(!key?.startsWith('genesis-agent-operation:'))continue
      try{const saved:Journal=JSON.parse(storage.getItem(key)||'null');if(saved?.command&&!saved.acknowledged&&saved.consumer_id===this.options.consumerId)commands.push(saved.command)}catch{/* Corrupt records cannot authorize another execution. */}
    }
    await Promise.all(commands.map(command=>this.handle(command)))
  }
  private async run(command:DesktopCommand){
    if(!/^[a-zA-Z0-9_-]{1,160}$/.test(command.command_id))throw Error('앱 작업 번호를 확인하세요.')
    const key='genesis-agent-operation:'+command.command_id
    const fingerprint=canonical({invocation_id:command.invocation_id,operation:command.operation_id,arguments:command.arguments,project:command.project_id??null})
    const raw=this.options.storage.getItem(key),previous:Journal|null=raw?JSON.parse(raw):null
    if(previous&&previous.fingerprint!==fingerprint)throw Error('같은 작업 번호에 다른 요청이 도착했습니다.')
    let receipt=previous?.receipt
    if(previous&&!receipt)receipt={state:'interrupted',error:'이전 앱 실행에서 작업 결과가 확정되지 않았습니다. 실제 상태를 확인한 뒤 재개하세요.'}
    if(!previous){
      this.options.storage.setItem(key,JSON.stringify({fingerprint,command,consumer_id:this.options.consumerId}))
      try{
        const result=await this.options.execute(command,async()=>{
          await this.options.ack(command.command_id,{consumer_id:this.options.consumerId,state:'waiting_user',ui_revision:this.options.revision?.()})
        })
        receipt={state:'completed',result,ui_revision:this.options.revision?.()}
      }catch(error){receipt={state:error instanceof OperationCancelled?'cancelled':'failed',error:error instanceof Error?error.message:String(error),ui_revision:this.options.revision?.()}}
      this.options.storage.setItem(key,JSON.stringify({fingerprint,receipt,command,consumer_id:this.options.consumerId}))
    }
    this.pendingReceipts.set(command.command_id,command)
    await this.options.ack(command.command_id,{...receipt!,consumer_id:this.options.consumerId})
    this.pendingReceipts.delete(command.command_id)
    this.options.storage.setItem(key,JSON.stringify({fingerprint,receipt,command,consumer_id:this.options.consumerId,acknowledged:true}))
  }
}

export interface AppOperationAdapters {
  home:()=>Promise<Record<string,unknown>>
  openProject:(projectId:string)=>Promise<Record<string,unknown>>
  tab:(tab:string)=>Promise<Record<string,unknown>>
  panel:(args:Record<string,unknown>)=>Promise<Record<string,unknown>>
  layout:(args:Record<string,unknown>)=>Promise<Record<string,unknown>>
  selectAsset:(args:Record<string,unknown>)=>Promise<Record<string,unknown>>
  previewAsset:(args:Record<string,unknown>)=>Promise<Record<string,unknown>>
  mediaControl:(args:Record<string,unknown>)=>Promise<Record<string,unknown>>
  referenceSelection:(args:Record<string,unknown>)=>Promise<Record<string,unknown>>
  bridge:()=>Bridge
  preferencesChanged:(prefs:AppPreferences)=>void
  imported:(projectId:string,project?:ProjectRecord)=>Promise<ProjectRecord|void>
}
function stringArg(args:Record<string,unknown>,name:string){const value=args[name];if(typeof value!=='string'||!value.trim())throw Error('앱 기능의 입력을 확인하세요.');return value}
function pathsArg(args:Record<string,unknown>){if(args.paths===undefined)return undefined;if(!Array.isArray(args.paths)||!args.paths.length||args.paths.some(p=>typeof p!=='string'||!p))throw Error('가져올 파일 경로를 확인하세요.');return args.paths as string[]}
export function createAppOperationHandlers(app:AppOperationAdapters):OperationHandlers {
  async function imported(projectId:string,value:unknown,type='input'){
    if(value==null)throw new OperationCancelled()
    const result=value as Record<string,unknown>,fresh=await app.imported(projectId,result.project as ProjectRecord|undefined)
    const project=(result.project??fresh) as ProjectRecord|undefined
    const references=Array.isArray(result.paths)&&project?.inputs?result.paths.map(path=>'input:'+project.inputs.indexOf(String(path))):[]
    if(references.some(reference=>reference==='input:-1'))throw Error('가져온 사진의 등록 결과를 확인하지 못했습니다.')
    const outputs:Record<string,unknown>={project:{type:'project',id:projectId,project_id:projectId},references,
      inputs:references.map(reference=>({type:'input',id:reference,reference,project_id:projectId}))}
    if(typeof result.id==='string'){outputs.source_id=result.id;outputs.sources=[{type,id:result.id,project_id:projectId}]}
    return {...result,outputs}
  }
  return {
    'ui.home':()=>app.home(),
    'projects.open':args=>app.openProject(stringArg(args,'project_id')),
    'ui.tab':args=>app.tab(stringArg(args,'tab')),
    'ui.panel':args=>app.panel(args),
    'ui.layout':args=>app.layout(args),
    'ui.select_asset':args=>app.selectAsset(args),
    'ui.preview_asset':args=>app.previewAsset(args),
    'ui.media_control':args=>app.mediaControl(args),
    'ui.reference_selection':args=>app.referenceSelection(args),
    'files.import_images':async(args,progress)=>{const id=stringArg(args,'project_id'),paths=pathsArg(args);if(!paths)await progress.waiting();return imported(id,await app.bridge().importImages(id,paths))},
    'files.import_materials':async(args,progress)=>{const id=stringArg(args,'project_id'),paths=pathsArg(args);if(!paths)await progress.waiting();const value=await app.bridge().importMaterials(id,paths);if(value==null)throw new OperationCancelled();await app.imported(id);return {materials:value,imported_count:value.length,outputs:{material_ids:value.map(item=>item.id),references:value.flatMap(item=>item.files.flatMap(file=>file.reference?[file.reference]:[]))}}},
    'files.import_upscale':async(args,progress)=>{const id=stringArg(args,'project_id');if(args.path===undefined)await progress.waiting();return imported(id,await app.bridge().importUpscaleMedia(id,args.path===undefined?undefined:stringArg(args,'path')),'upscale')},
    'files.import_cut_source':async(args,progress)=>{const id=stringArg(args,'project_id');if(args.path===undefined)await progress.waiting();return imported(id,await app.bridge().importCutSource(id,args.path===undefined?undefined:stringArg(args,'path')),'cut_source')},
    'files.import_cut_script':async(args,progress)=>{const id=stringArg(args,'project_id');if(args.path===undefined)await progress.waiting();return imported(id,await app.bridge().importCutScript(id,args.path===undefined?undefined:stringArg(args,'path')),'cut_script')},
    'files.import_image_folder':async(args,progress)=>{const id=stringArg(args,'project_id');if(args.recursive!==undefined&&typeof args.recursive!=='boolean')throw Error('하위 폴더 포함 여부를 확인하세요.');if(args.path===undefined)await progress.waiting();return imported(id,await app.bridge().importImageFolder(id,args.path===undefined?undefined:stringArg(args,'path'),args.recursive===true))},
    'preferences.get':async()=>({preferences:await app.bridge().preferences()}),
    'preferences.set':async args=>{if(!args.patch||typeof args.patch!=='object'||Array.isArray(args.patch))throw Error('설정 값을 확인하세요.');const prefs=await app.bridge().setPreferences(args.patch as Partial<AppPreferences>);app.preferencesChanged(prefs);return {preferences:prefs}},
    'output.choose_folder':async(_args,progress)=>{await progress.waiting();const directory=await app.bridge().chooseOutputFolder();if(directory==null)throw new OperationCancelled();return {directory}},
    'results.save_as':async(args,progress)=>{await progress.waiting();const saved=await app.bridge().saveResult(stringArg(args,'project_id'),stringArg(args,'result_id'),true);if(!saved)throw new OperationCancelled();return {saved:true,project_id:args.project_id,result_id:args.result_id,...(typeof saved==='object'?saved:{})}},
    'results.reveal':async args=>{await app.bridge().showResult(stringArg(args,'project_id'),stringArg(args,'result_id'));return {revealed:true,project_id:args.project_id,result_id:args.result_id}},
    'app.about':async()=>({about:await app.bridge().about()}),
    'app.open_folder':async args=>{if(args.target!=='logs'&&args.target!=='output')throw Error('지원하지 않는 폴더입니다.');await app.bridge().openAppFolder(args.target);return {opened:args.target}},
    'app.notification_test':async()=>{const value=await app.bridge().notificationTest();if(!value.supported||value.delivery==='failed')throw Error('시스템 알림을 사용할 수 없습니다.');return value},
    'clipboard.copy_prompt':async args=>{const text=stringArg(args,'text');await app.bridge().copyPrompt(text);return {copied:true,characters:text.length}},
  }
}

export async function waitForUi(check:()=>boolean,timeout=4000){
  const end=Date.now()+timeout
  while(!check()){if(Date.now()>end)throw Error('화면 작업 결과를 확인하지 못했습니다.');await new Promise(resolve=>setTimeout(resolve,20))}
}
export function mediaKey(projectId:string,kind:'result'|'upscale'|'cut_source',assetId:string){return `${encodeURIComponent(projectId)}:${kind}:${assetId}`}

export class MediaRegistry {
  private elements=new Map<string,Set<HTMLVideoElement>>()
  register(id:string,node:HTMLVideoElement){let nodes=this.elements.get(id);if(!nodes)this.elements.set(id,nodes=new Set());nodes.add(node);return()=>{nodes!.delete(node);if(!nodes!.size)this.elements.delete(id)}}
  has(id:string){return [...(this.elements.get(id)??[])].some(value=>value.isConnected)}
  async control(id:string,args:Record<string,unknown>){
    const node=[...(this.elements.get(id)??[])].reverse().find(value=>value.isConnected)
    if(!node)throw Error('화면에 표시된 영상을 찾을 수 없습니다.')
    if(args.action==='seek')await waitForUi(()=>Number.isFinite(node.duration)||!!node.error)
    if(args.action==='play')await node.play()
    else if(args.action==='pause')node.pause()
    else if(args.action==='seek'){const time=args.time;if(typeof time!=='number'||!Number.isFinite(time)||time<0||!Number.isFinite(node.duration)||time>node.duration)throw Error('영상 재생 위치를 확인하세요.');node.currentTime=time;await waitForUi(()=>!node.seeking&&Math.abs(node.currentTime-time)<.15)}
    else if(args.action==='volume'){const volume=args.volume;if(typeof volume!=='number'||!Number.isFinite(volume)||volume<0||volume>1)throw Error('음량을 확인하세요.');node.volume=volume}
    else if(args.action==='fullscreen'){await node.requestFullscreen();if(document.fullscreenElement!==node)throw Error('전체 화면으로 전환하지 못했습니다.')}
    else throw Error('지원하지 않는 영상 제어입니다.')
    return {asset_id:id,paused:node.paused,time:node.currentTime,volume:node.volume,fullscreen:document.fullscreenElement===node}
  }
}
