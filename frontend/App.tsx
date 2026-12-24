import './music-entry'
import {McpEditingPanel} from './components/McpEditingPanel'
import {FeaturePreparation,featureInstalledEvent,type SetupFeature} from './components/FeaturePreparation'
import {appReady,waitForAppHealth} from './lib/mcp-readiness'
import {selectedImageReady,validImageDraft} from './lib/image-requests'
import { t, uiText, UiError, errorText, useUiMessage, displayText } from './lib/i18n'
import { useCallback, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { flushSync } from 'react-dom'
import { Home as HomeIcon, Settings as SettingsIcon, Plus, Image as ImageIcon, Film, X, ArrowLeft, ChevronRight, ListOrdered, Bot, Trash2, Expand, Scissors, Mic, Music2 } from 'lucide-react'
import { api, connect, markProjectDeleted, defaultVideo, defaultImage, type ProjectRecord, type Health, type VideoRequest, type ImageRequest, type QueueItem, type Theme, type UpscaleRequest, type MediaInfo } from './lib/client'
import { loadPreferences, savePreferences, applyPreferences, watchSystemTheme } from './lib/preferences'
import { useLanguage } from './lib/i18n'
import type { AppPreferences, H3ReferenceTag, ResultRecord } from './lib/client'
import { useJob } from './hooks/useJob'
import { useQueue } from './hooks/useQueue'
import { useResources } from './hooks/useResources'
import { ResourceStatus } from './components/ResourceStatus'
import {rememberedVideoModel,selectedVideoModel,videoFromImage,ltxVideoFields,type VideoDraftCache} from './lib/video-models'
import {projectImageDraft,projectVideoDraft} from './lib/project-drafts'
import {getProjectNavigator} from './lib/h3-project-navigation'
import {clearSubmittedVideo} from './lib/submitted-video'
import {withPhotoSize} from './lib/photo-size-auto'
import { queueInput } from './lib/queue'
import { isFileDrag } from './lib/photo-drop'
import { AppSettings } from './components/AppSettings'
import {ProjectLoading} from './components/ProjectLoading'
import {ReferencePicker,type ReferenceControl,type ReferenceSelection} from './components/ReferencePicker'
import {AssetPreview,type AssetPreviewValue} from './components/AssetPreview'
import {WorkflowMonitor} from './components/WorkflowMonitor'
import {useAppOperations} from './hooks/useAppOperations'
import {createAppOperationHandlers,makeUiContext,waitForUi,savedUiRevision,saveUiRevision,mediaKey} from './lib/app-operations'
import {mediaRegistry} from './lib/media-registry'
import {resultUrl,inputUrl,referenceUrl,upscaleMediaUrl,cutMediaUrl,type Material} from './lib/client'
import { DeleteProjectDialog } from './components/DeleteProjectDialog'
import { SidebarProjects } from './components/SidebarProjects'
import { RenameProjectDialog } from './components/RenameProjectDialog'
import { QueueComposer } from './components/QueueComposer'
import { GenerationQueue } from './components/GenerationQueue'
import {isH3QueueStart,queueStartNotice} from './lib/minigene-queue-start'
import { queueGroups } from './lib/queue'
import {GenesisLogo} from './components/GenesisLogo'
import { Home } from './views/Home'
import { VideoGeneration } from './views/VideoGeneration'
import { ImageGeneration } from './views/ImageGeneration'
import { Speech } from './views/Speech'
import { Upscale } from './views/Upscale'
import { UpscaleComposer } from './components/UpscaleComposer'
import { defaultUpscale, upscaleEntry, validUpscaleSettings } from './lib/upscale'
import { SidebarPane,WorkspacePanes,type LayoutControl } from './components/WorkspacePanes'
import {CutEdit} from './components/CutEdit'
import {CutEditComposer} from './components/CutEditComposer'
import {CutEditQueue} from './components/CutEditQueue'
import {defaultCut,cutEntry,type CutRequest} from './lib/cut-edit'
import {RequestNotice} from './components/RequestNotice'
import './agent-operations.css'
import './request-status.css'
import './styles.css'
import './dark-mode.css'
import './generation-observability.css'
import './compact-monitor.css'
import './continuation.css'
import './video-models.css'

function keepsGenerationQueue(item:QueueItem|null){
  return item?.kind==='video'&&(item.request as VideoRequest).model_id==='minimax-h3'

}

function waitForProjectLoadingPaint(){
  if(document.hidden)return Promise.resolve()
  return new Promise<void>(resolve=>{
    const fallback=window.setTimeout(resolve,100)
    window.requestAnimationFrame(()=>window.setTimeout(()=>{window.clearTimeout(fallback);resolve()},0))
  })
}

function App({initialPrefs}:{initialPrefs:AppPreferences}) {
  const language=useLanguage()
  const [prefs,setPrefs]=useState(initialPrefs)
  async function changePreferences(patch:Partial<AppPreferences>){setPrefs(await savePreferences(patch,prefs))}
  useEffect(()=>window.genesis?.onPreferences(value=>{setPrefs(value);applyPreferences(value)}),[])
  useEffect(()=>watchSystemTheme(prefs),[prefs])
  const [ready,setReady]=useState(false),[connected,setConnected]=useState(false),[fatal,setFatal]=useState(''),[projects,setProjects]=useState<ProjectRecord[]>([])
  const resources = useResources(ready)
  const [project,setProject]=useState<ProjectRecord|null>(null),[tab,selectLegacyTab]=useState<'image'|'video'|'upscale'|'cut'>('video')
  const [openingProject,setOpeningProject]=useState<ProjectRecord|null>(null)
  const [projectListLoading,setProjectListLoading]=useState(true),[projectListProgress,setProjectListProgress]=useState(0),[projectOpenProgress,setProjectOpenProgress]=useState(0)
  const projectListLoaded=useRef(false),readinessTicket=useRef(0)
  const projectOpenTicket=useRef(0)
  const [speechOpen,setSpeechOpen]=useState(false),[speechBusy,setSpeechBusy]=useState(false)
  const [mcpEditingOpen,setMcpEditingOpen]=useState(false)
  const [speechReady,setSpeechReady]=useState<boolean|null>(null)
  const [homeFeature,setHomeFeature]=useState<SetupFeature|null>(null)
  const openNewProject=()=>{if(ready)setNewOpen(true);else setHomeFeature('common-runtime')}
  function setTab(value: typeof tab){setMcpEditingOpen(false);setSpeechOpen(false);selectLegacyTab(value)}
  function chooseFeature(feature: SetupFeature){
    if(!project){setHomeFeature(feature);return}
    if(feature==='voice'){setSpeechOpen(true);setMcpEditingOpen(false);return}
    if(feature==='hyperframes'){setSpeechOpen(false);setMcpEditingOpen(true);return}
    if(feature==='image'||feature==='video'||feature==='upscale'||feature==='cut')setTab(feature)
  }
  const currentProjectId=useRef(project?.id);currentProjectId.current=project?.id
  const deletedProjectIds=useRef(new Set<string>())
  function updateProject(fresh:ProjectRecord){setProject(current=>current?.id===fresh.id?fresh:current)}
  const [video,setVideo]=useState<VideoRequest|null>(null),[image,setImage]=useState<ImageRequest|null>(null)
  const currentVideo=useRef(video);currentVideo.current=video
  const userDraftEpoch=useRef(0),operationDraftEpoch=useRef(0),operationRequestEpochs=useRef(new Map<string,number>())
  function changeVideo(value:VideoRequest){++userDraftEpoch.current;setVideo(current=>current?.project_id===value.project_id?value:current)}
  function changeImage(value:ImageRequest){++userDraftEpoch.current;setImage(current=>current?.project_id===value.project_id?value:current)}
  const [cut,setCut]=useState<CutRequest|null>(null)
  const [upscale,setUpscale]=useState<UpscaleRequest|null>(null),[sources,setSources]=useState<MediaInfo[]>([]),[upscaleReady,setUpscaleReady]=useState(false)
  const [health,setHealth]=useState<Health>({status:'ready',image_ready:false,video_ready:false}),[settingsOpen,setSettingsOpen]=useState(false)
  const [newOpen,setNewOpen]=useState(false),[name,setName]=useState(''),[notice,setNotice]=useUiMessage()
  const [queueOpen,setQueueOpen]=useState(false),[composerOpen,setComposerOpen]=useState(false),[editing,setEditing]=useState<QueueItem|null>(null)
  const [continuationSelection,setContinuationSelection]=useState<{projectId:string;resultId:string}|null>(null)
  const continuationSource=project&&continuationSelection?.projectId===project.id?project.results.find(r=>r.id===continuationSelection.resultId)??null:null
  const selectContinuation=(result:ResultRecord)=>{if(project)setContinuationSelection({projectId:project.id,resultId:result.id})}
  const [referencesOpen,setReferencesOpen]=useState(false),[advancedOpen,setAdvancedOpen]=useState(false),[settingsTab,setSettingsTab]=useState<'general'|'agent'|'about'>('general')
  const [referenceSelection,setReferenceSelection]=useState<ReferenceSelection>({folder_id:'all',reference_ids:[]})
  const [cutSelection,setCutSelection]=useState<{analysis_id?:string;edit_id?:string;edit_version?:number}>({}),[selectedCutAnalysis,setSelectedCutAnalysis]=useState<string>()
  const [preview,setPreview]=useState<AssetPreviewValue|null>(null),previewReady=useRef(''),previewError=useRef('')
  const previewDismissed=useRef(0)
  const closePreview=useCallback(()=>{++previewDismissed.current;setPreview(null)},[])
  const referenceControl=useRef<ReferenceControl|null>(null),layoutControl=useRef<LayoutControl|null>(null)
  const layoutValue=useRef({composer_share:43,agent_boundary:72})
  const registerReferences=useCallback((value:ReferenceControl|null)=>{referenceControl.current=value},[])
  const registerLayout=useCallback((value:LayoutControl|null)=>{layoutControl.current=value},[])
  const observeLayout=useCallback((value:{composer_share:number;agent_boundary:number})=>{layoutValue.current=value},[])
  const [settingsRevision,setSettingsRevision]=useState(0)
  const [acceptingGeneration,setAcceptingGeneration]=useState(false),generationAcceptance=useRef(false)
  const [importBusy,setImportBusy]=useState(false),importing=useRef(false)
  const videoDraftCache=useRef<VideoDraftCache>(new Map())
  const draftWrites=useRef<Promise<unknown>>(Promise.resolve())
  const projectNavigator=getProjectNavigator()
  projectNavigator.configure(api,fresh=>setProject(current=>current?.id===fresh.id?fresh:current))
  useEffect(()=>{
    const deleted=(event:Event)=>{const {projectId,resultId}=(event as CustomEvent<{projectId:string;resultId:string}>).detail;setProject(current=>current?.id===projectId?{...current,results:current.results.filter(row=>row.id!==resultId)}:current);setContinuationSelection(current=>current?.projectId===projectId&&current.resultId===resultId?null:current)}
    window.addEventListener('minigene-h3-result-deleted',deleted)
    return()=>window.removeEventListener('minigene-h3-result-deleted',deleted)
  },[])
  projectNavigator.observe(project,{video,image,upscale,cut})
  const writeVideoDraft=useCallback((request:VideoRequest)=>{
    const body=request.model_id==='ltx-2.3'?Object.fromEntries(ltxVideoFields.map(key=>[key,request[key]])):request
    const next=draftWrites.current.catch(()=>undefined).then(()=>deletedProjectIds.current.has(request.project_id)?undefined:api(`/projects/${request.project_id}/draft/video`,body,'PUT'))
    draftWrites.current=next;return next
  },[])
  const [deleteTarget,setDeleteTarget]=useState<ProjectRecord|null>(null),[deleting,setDeleting]=useState(false)
  const [renameTarget,setRenameTarget]=useState<ProjectRecord|null>(null),[renaming,setRenaming]=useState(false)
  const refresh=useCallback(()=>{void refreshProjectSnapshot(project?.id??null).then(fresh=>{if(fresh)setProject(current=>current?.id===fresh.id?fresh:current)}).catch(()=>{})},[project?.id])
  const job=useJob(refresh),queue=useQueue(project?.id,refresh)
  const active=job.active||queue.active,currentJob=queue.active?queue.value?.current_job||null:job.job
  const otherLocked=active||importBusy||deleting||renaming||acceptingGeneration
  const locked=otherLocked||speechBusy
  const navigationLocked=(locked&&!currentJob?.edit_id?.startsWith('mcp-'))||importBusy||deleting||renaming||acceptingGeneration||speechBusy
  const models=health.video_models?.filter(model=>model.id==='minimax-h3')??[],selectedModel=video?selectedVideoModel(models,video):undefined
  useEffect(()=>{if(!ready)return;let live=true;void api<Health>('/health').then(value=>{if(live)setHealth(value)}).catch(()=>{});return()=>{live=false}},[ready,settingsRevision,project?.id])
  useEffect(()=>{
    const preventFileNavigation=(event:DragEvent)=>{if(event.dataTransfer&&isFileDrag(event.dataTransfer))event.preventDefault()}
    window.addEventListener('dragover',preventFileNavigation)
    window.addEventListener('drop',preventFileNavigation)
    return()=>{window.removeEventListener('dragover',preventFileNavigation);window.removeEventListener('drop',preventFileNavigation)}
  },[])
  useEffect(()=>{setEditing(null);setComposerOpen(false);setQueueOpen(false);setReferencesOpen(false);setAdvancedOpen(false);setPreview(null);setReferenceSelection({folder_id:'all',reference_ids:[]});setCutSelection({});setSelectedCutAnalysis(undefined);job.observe(null)},[project?.id])
  useEffect(()=>{
    const controller=new AbortController()
    async function refreshReadiness(){
      const ticket=++readinessTicket.current,initial=!projectListLoaded.current
      const current=()=>!controller.signal.aborted&&ticket===readinessTicket.current
      const progress=(value:number)=>{if(initial&&current())setProjectListProgress(value)}
      if(initial){setProjectListLoading(true);progress(10)}
      try{
        const s=await waitForAppHealth(api,controller.signal)
        if(!current())return
        setHealth(s)
        if(!appReady(s)){if(initial)setProjectListLoading(false);return}
        progress(30)
        const [p,upscaleStatus]=await Promise.all([projectNavigator.list(api,value=>progress(30+Math.round(60*value))),api<{ready:boolean}>('/upscale/health')])
        if(!current())return
        setProjects(p);setUpscaleReady(upscaleStatus.ready);setReady(true)
        projectListLoaded.current=true;progress(100)
        await waitForProjectLoadingPaint()
        if(current())setProjectListLoading(false)
      }catch(e){if(current()){setProjectListLoading(false);setFatal(displayText(errorText(e)));setNotice(errorText(e))}}
    }
    void connect().then(()=>{
      if(controller.signal.aborted)return
      setConnected(true)
      return refreshReadiness()
    },e=>{if(!controller.signal.aborted)setFatal(displayText(errorText(e)))})
    const onInstall=(event:Event)=>{if((event as CustomEvent<SetupFeature>).detail!=='mcp-node')void refreshReadiness()}
    window.addEventListener(featureInstalledEvent,onInstall)
    return()=>{controller.abort();window.removeEventListener(featureInstalledEvent,onInstall)}
  },[projectNavigator])
  useEffect(()=>{let live=true;if(!ready||!project||(video?.model_id==='minimax-h3'&&tab!=='upscale')){setSources([]);return}void api<MediaInfo[]>(`/projects/${project.id}/upscale/media`).then(v=>{if(live)setSources(v)}).catch(e=>{if(live)setNotice(errorText(e))});return()=>{live=false}},[ready,project?.id,project?.results.length,project?.inputs.length,tab,video?.model_id])
  const saveDrafts=useCallback(async()=>{
    if(importing.current)throw new UiError("사진을 가져온 뒤 다시 진행해 주세요.")
    if(!project||!video||!image||currentProjectId.current!==project.id||deletedProjectIds.current.has(project.id)) return
    const id=project.id
    await projectNavigator.save(id,{video,...validImageDraft(image)?{image}:{},...cut?.source_id?{cut}:{},...upscale&&validUpscaleSettings(upscale)?{upscale}:{}},
      (kind,value)=>kind==='video'?writeVideoDraft(value as VideoRequest):api(`/projects/${id}/draft/${kind}`,value,'PUT'),()=>deletedProjectIds.current.has(id))
  },[project?.id,video,image,upscale,cut,writeVideoDraft])
  useEffect(()=>{if(!project||locked)return;const id=project.id,timer=setTimeout(()=>{void saveDrafts().catch(e=>{if(currentProjectId.current===id&&!deletedProjectIds.current.has(id))setNotice(errorText(e))})},500);return()=>clearTimeout(timer)},[saveDrafts,locked])
  function clearProjectWorkspace(expectedId:string|null){
    if((currentProjectId.current??null)!==expectedId)return false
    ++projectOpenTicket.current;setOpeningProject(null)
    projectNavigator.leave()
    currentProjectId.current=undefined;currentVideo.current=null
    setProject(null);setVideo(null);setImage(null);setUpscale(null);setCut(null);setSources([])
    setContinuationSelection(null);setEditing(null);setComposerOpen(false);setQueueOpen(false)
    setReferencesOpen(false);setAdvancedOpen(false);setPreview(null)
    setReferenceSelection({folder_id:'all',reference_ids:[]});setCutSelection({});setSelectedCutAnalysis(undefined)
    referenceControl.current=null;layoutControl.current=null
    setDeleteTarget(current=>current?.id===expectedId?null:current);setRenameTarget(current=>current?.id===expectedId?null:current)
    job.observe(null);job.setError('');setNotice('')
    return true
  }
  function reconcileProjectList(latest:ProjectRecord[],expectedId:string|null){
    setProjects(latest)
    if((currentProjectId.current??null)!==expectedId)return false
    if(expectedId&&!latest.some(value=>value.id===expectedId)){
      deletedProjectIds.current.add(expectedId);markProjectDeleted(expectedId);clearProjectWorkspace(expectedId);return false
    }
    return true
  }
  async function refreshProjectSnapshot(expectedId:string|null){
    if((currentProjectId.current??null)!==expectedId)return
    const latest=await projectNavigator.list(api)
    if(!reconcileProjectList(latest,expectedId)||!expectedId)return
    try{
      const fresh=await projectNavigator.load(expectedId,api)
      if(currentProjectId.current===expectedId)return fresh
    }catch(error){
      // Deletion may finish between the list response and the project lookup.
      const latest=await projectNavigator.list(api)
      if(!reconcileProjectList(latest,expectedId))return
      throw error
    }
  }
  async function openProject(p:ProjectRecord,persistCurrent=true,expectedSource?:string|null){
    const ticket=++projectOpenTicket.current
    const current=()=>projectOpenTicket.current===ticket
    let openingFailed=false
    const report=(error:unknown)=>{openingFailed=true;if(current())setNotice(errorText(error))}
    flushSync(()=>{setOpeningProject(p);setProjectOpenProgress(10)})
    try{
      await waitForProjectLoadingPaint()
      if(!current()||deletedProjectIds.current.has(p.id))return
      await projectNavigator.open(p,{persist:persistCurrent,save:saveDrafts,source:()=>currentProjectId.current??null,expectedSource,
        progress:value=>{if(current())setProjectOpenProgress(15+Math.round(80*value))},
        normalize:fresh=>({video:projectVideoDraft(fresh,models),image:projectImageDraft(fresh),upscale:{...defaultUpscale(fresh.id),...fresh.requests.upscale},cut:{...defaultCut(fresh.id),...fresh.requests.cut}}),
        apply:(fresh,drafts)=>{if(!current())return;currentProjectId.current=fresh.id;setProject(fresh);setVideo(drafts.video as VideoRequest);setImage(drafts.image as ImageRequest);setUpscale(drafts.upscale as UpscaleRequest);setCut(drafts.cut as CutRequest);setNotice('');job.setError('')},error:report})
      if(current()&&!openingFailed){setProjectOpenProgress(100);await waitForProjectLoadingPaint()}
    }catch(error){report(error)}
    finally{if(current())setOpeningProject(null)}
  }
  async function goHome(persistCurrent=true){
    setHomeFeature(null)
    const origin=currentProjectId.current??null
    try{if(persistCurrent)void saveDrafts().catch(e=>setNotice(errorText(e)));if(clearProjectWorkspace(origin))setProjects(await projectNavigator.list(api))}
    catch(error){
      try{if(!reconcileProjectList(await projectNavigator.list(api),origin))return}catch{/* Keep the original save failure visible when membership is unknown. */}
      setNotice(errorText(error))
    }
  }
  async function deleteProject(target:ProjectRecord){
    if(locked)throw new UiError("현재 작업이 끝난 뒤 프로젝트를 삭제하세요.")
    setDeleting(true)
    try{
      await api(`/projects/${target.id}`,undefined,'DELETE')
      deletedProjectIds.current.add(target.id)
      projectNavigator.remove(target.id)
      clearProjectWorkspace(target.id)
      setProjects(await projectNavigator.list(api));setDeleteTarget(null);setNotice('')
    }finally{setDeleting(false)}
  }
  async function renameProject(target:ProjectRecord,name:string){
    if(locked)throw new UiError('현재 작업이 끝난 뒤 프로젝트 이름을 변경하세요.')
    setRenaming(true)
    try{
      const fresh=await api<ProjectRecord>(`/projects/${target.id}/name`,{name},'PUT')
      const renamed=(p:ProjectRecord)=>p.id===fresh.id?{...p,name:fresh.name,updated_at:fresh.updated_at}:p
      setProjects(current=>current.map(renamed).sort((a,b)=>b.updated_at.localeCompare(a.updated_at)))
      setProject(current=>current?renamed(current):current);setRenameTarget(null);setNotice('')
    }finally{setRenaming(false)}
  }
  async function createProject(){try{await saveDrafts();const p=await api<ProjectRecord>('/projects',{name:name.trim()||'새 프로젝트'});++projectOpenTicket.current;setOpeningProject(null);projectNavigator.leave();setNewOpen(false);setName('');setProjects([p,...projects]);setProject(p);setVideo(projectVideoDraft(p,models));setImage(projectImageDraft(p));setUpscale(defaultUpscale(p.id));setCut(defaultCut(p.id));setNotice('');job.setError('')}catch(e){setNotice(errorText((e as Error)))}}
  async function importImage(file?:File){
    if(!project||!window.genesis)return null
    if(active||importing.current)throw new UiError("현재 작업이 끝난 뒤 사진을 넣어주세요.")
    const id=project.id;importing.current=true;setImportBusy(true)
    try{const path=await window.genesis.importImage(id,file);if(!path)return null
      const fresh=await api<ProjectRecord>(`/projects/${id}`)
      setProject(current=>current?.id===id?fresh:current);return path
    }finally{importing.current=false;setImportBusy(false)}
  }
  async function importImages(files?:File[],referenceTag?:H3ReferenceTag){
    if(!project||!window.genesis)return []
    if(active||importing.current)throw new UiError("현재 작업이 끝난 뒤 사진을 넣어주세요.")
    const id=project.id;importing.current=true;setImportBusy(true)
    try{
      const saved=await window.genesis.importImages(id,files,referenceTag)
      if(!saved)return []
      if(saved.project.id!==id||saved.paths.some(path=>!saved.project.inputs.includes(path)))throw new UiError('사진을 확인할 수 없습니다.')
      if(currentProjectId.current!==id)return []
      setProject(current=>current?.id===id?saved.project:current)
      return saved.paths
    }finally{importing.current=false;setImportBusy(false)}
  }
  async function chooseImage(slot:'start'|'end',file?:File){
    if(!video)return
    const id=video.project_id,path=await importImage(file)
    if(path){++userDraftEpoch.current;setVideo(current=>current?.project_id===id?withPhotoSize(current,{...current,[slot==='start'?'start_image_path':'end_image_path']:path}):current)}
  }
  async function remakeVideo(result:ResultRecord){
    if(!project||!video||locked||importing.current||result.metadata?.model_id!=='minimax-h3'||!project.results.some(row=>row.id===result.id))return
    const id=project.id,model=models.find(option=>option.id==='minimax-h3')
    if(!model){setNotice(uiText('사용 가능한 영상 제작 방식을 선택하세요.'));return}
    importing.current=true;setImportBusy(true);++userDraftEpoch.current
    try{
      const restored=await api<{project:ProjectRecord;inputs:Pick<VideoRequest,'prompt'|'reference_image_paths'|'h3_audio_reference_ids'>}>(`/projects/${id}/h3/remake/${result.id}`,{})
      if(currentProjectId.current!==id||deletedProjectIds.current.has(id))return
      const {prompt,reference_image_paths,h3_audio_reference_ids=[]}=restored.inputs
      if(restored.project.id!==id||reference_image_paths.some(photo=>!restored.project.inputs.includes(photo)))throw new UiError('사진을 확인할 수 없습니다.')
      const draft=video.model_id===model.id?video:rememberedVideoModel(videoDraftCache.current,video,model)
      const next={...draft,prompt,reference_image_paths,h3_audio_reference_ids,start_image_path:null,end_image_path:null}
      await writeVideoDraft(next)
      if(currentProjectId.current!==id||deletedProjectIds.current.has(id))return
      setProject(current=>current?.id===id?{...restored.project,requests:{...restored.project.requests,video:next}}:current)
      setVideo(current=>current?.project_id===id?next:current)
      setNotice('');job.setError('')
      requestAnimationFrame(()=>{if(currentProjectId.current===id)document.getElementById('video-prompt')?.focus()})
    }catch(error){if(currentProjectId.current===id)setNotice(errorText(error))}
    finally{importing.current=false;setImportBusy(false)}
  }
  async function makeVideoFromImage(result:ResultRecord){
    if(!project||!video||locked||importing.current||!result.media_type.startsWith('image/')||!project.results.some(r=>r.id===result.id))return
    const id=project.id;importing.current=true;setImportBusy(true)
    try{
      const selected=await api<{path:string;project:ProjectRecord}>(`/projects/${id}/references/result-${result.id}/select`,{})
      if(selected.project.id!==id||!selected.project.inputs.includes(selected.path))throw new UiError('사진을 확인할 수 없습니다.')
      if(!selectedModel)throw new UiError('선택한 영상 모델이 없습니다. 사용할 모델을 선택하세요.')
      const next=withPhotoSize(video,videoFromImage(video,selected.path,selectedModel.capabilities))
      await writeVideoDraft(next)
      setProject(current=>current?.id===id?{...selected.project,requests:{...selected.project.requests,video:next}}:current)
      setVideo(current=>current?.project_id===id?next:current);setTab('video');setNotice('');job.setError('')
    }catch(error){setNotice(errorText(error))}
    finally{importing.current=false;setImportBusy(false)}
  }
  async function importUpscaleMedia(file?:File){
    if(!project||!window.genesis)return null
    if(locked||importing.current)throw new UiError("현재 작업이 끝난 뒤 원본을 가져오세요.")
    importing.current=true;setImportBusy(true)
    try{const value=await window.genesis.importUpscaleMedia(project.id,file);if(value){setSources(current=>[...current.filter(s=>s.id!==value.id),value]);const fresh=await api<ProjectRecord>(`/projects/${project.id}`);setProject(current=>current?.id===fresh.id?fresh:current)}return value}finally{importing.current=false;setImportBusy(false)}
  }
  async function referenceForUpscale(paths:string[],next:ProjectRecord){
    if(!project||next.id!==currentProjectId.current)return null
    setProject(next)
    const values=await api<MediaInfo[]>(`/projects/${next.id}/upscale/media`)
    if(currentProjectId.current!==next.id)return null
    setSources(values)
    const index=next.inputs.indexOf(paths[0])
    return values.find(s=>s.id==='input:'+index)||null
  }
  async function importUpscalePhoto(files?:File[]){
    if(!project)return null
    const id=project.id,paths=await importImages(files)
    if(!paths.length)return null
    return referenceForUpscale(paths,await api<ProjectRecord>(`/projects/${id}`))
  }
  async function generate(mode:'single'|'queue'='single'){
    if(!project||speechOpen||speechBusy||tab==='cut'||generationAcceptance.current||active||importing.current||deleting||renaming)return
    const id=project.id
    generationAcceptance.current=true;setAcceptingGeneration(true)
    try{
      let submitted:VideoRequest|null=null
      if(mode==='queue'){
        const current=tab==='video'&&video?.prompt.trim()?queueInput('video',video)
          :tab==='image'&&image?.prompt.trim()?queueInput('image',image)
          :tab==='upscale'&&upscale?.source_id?upscaleEntry(upscale,sources.find(s=>s.id===upscale.source_id)):null
        if(current&&!(tab==='upscale'?upscaleReady:tab==='image'?selectedImageReady(health,image):!!selectedModel?.ready)){setNotice(uiText("앱의 생성 모델이 준비되지 않았습니다."));setSettingsOpen(true);return}
        submitted=current?.kind==='video'?current.request as VideoRequest:null
        const latestQueue=await queue.refresh()
        if(currentProjectId.current!==id)return
        if(!latestQueue)throw new UiError('생성 목록을 불러오지 못했습니다.')
        if(!queueGroups(latestQueue.items||[]).waiting.length){setNotice(uiText('대기 목록에 생성할 작업이 없습니다.'));return}
        await queue.mutate('/start',current?{current}:{})
        setNotice('')
      }else{
        if(tab==='upscale'){if(upscaleReady&&upscale)await job.start('upscale',upscale);return}
        if(!(tab==='image'?selectedImageReady(health,image):!!selectedModel?.ready)){setNotice(uiText("앱의 생성 모델이 준비되지 않았습니다."));setSettingsOpen(true);return}
        submitted=tab==='video'?video:null
        const accepted=await job.start(tab,submitted??image)
        if(!accepted)return
      }
      if(!submitted)return
      const latest=currentVideo.current,next=clearSubmittedVideo(latest,submitted)
      if(!next||next===latest)return
      setVideo(current=>clearSubmittedVideo(current,submitted))
      try{await writeVideoDraft(next)}catch(error){setNotice(errorText(error))}
    }catch(error){setNotice(errorText(error))}
    finally{generationAcceptance.current=false;setAcceptingGeneration(false)}
  }
  const h3QueueStart=isH3QueueStart(health.release_track,queue.value)
  async function queueAction(path:string,body?:unknown,method?:string){
    if(path!=='/start'||!h3QueueStart){try{await queue.mutate(path,body,method)}catch(e){setNotice(errorText((e as Error)))}return}
    if(generationAcceptance.current)return
    const previousNotice=notice
    generationAcceptance.current=true;setAcceptingGeneration(true)
    try{
      await queue.mutate(path,body,method)
      setNotice(current=>queueStartNotice(current,previousNotice,displayText))
    }catch(e){setNotice(errorText(e))}
    finally{generationAcceptance.current=false;setAcceptingGeneration(false)}
  }
  async function saveQueue(entry:ReturnType<typeof queueInput>|ReturnType<typeof upscaleEntry>|ReturnType<typeof cutEntry>,id?:string){await queue.mutate(id?`/items/${id}`:'/items',entry,id?'PUT':'POST');setNotice('')}
  function editItem(item:QueueItem){setEditing(item);if(!keepsGenerationQueue(item))setQueueOpen(false);setComposerOpen(true);setNotice('')}
  const cancel=()=>queue.active?void queueAction('/stop'):void job.cancel().catch(e=>setNotice(errorText(e)))
  const selection={...(continuationSource?{result_id:continuationSource.id}:{}),reference_folder_id:referenceSelection.folder_id,reference_ids:referenceSelection.reference_ids,...(upscale?.source_id?{upscale_source_id:upscale.source_id}:{}),...(cut?.source_id?{cut_source_id:cut.source_id}:{}),...(cutSelection.analysis_id?{cut_analysis_id:cutSelection.analysis_id}:{}),...(cutSelection.edit_id?{cut_edit_id:cutSelection.edit_id,cut_edit_version:cutSelection.edit_version}:{})}
  const contextVersion=useRef({signature:'',revision:savedUiRevision()}),contextSignature=JSON.stringify({project:project?.id??null,tab:project?tab:'home',selection,draft_epoch:userDraftEpoch.current})
  if(contextVersion.current.signature!==contextSignature){contextVersion.current={signature:contextSignature,revision:contextVersion.current.revision+1};saveUiRevision(contextVersion.current.revision)}
  const uiContext=makeUiContext(contextVersion.current.revision,project?.id??null,project?tab:'home',selection)
  const latestUiContext=useRef(uiContext);latestUiContext.current=uiContext
  const getUiContext=useCallback(()=>structuredClone(latestUiContext.current),[])
  const uiState=useRef({project,tab,queueOpen,composerOpen,settingsOpen,referencesOpen,advancedOpen,settingsTab,referenceSelection,continuationSelection,upscale,cut,cutSelection,preview})
  uiState.current={project,tab,queueOpen,composerOpen,settingsOpen,referencesOpen,advancedOpen,settingsTab,referenceSelection,continuationSelection,upscale,cut,cutSelection,preview}
  function requireProject(){const value=uiState.current.project;if(!value)throw new UiError('프로젝트를 먼저 열어주세요.');return value}
  async function showReferences(){requireProject();setReferencesOpen(true);await waitForUi(()=>!!referenceControl.current);return referenceControl.current!}
  async function ownedResult(owner:ProjectRecord,id:string){
    const fresh=await api<ProjectRecord>(`/projects/${owner.id}`)
    if(currentProjectId.current!==owner.id)throw new UiError('프로젝트가 변경되었습니다.')
    const result=fresh.results.find(value=>value.id===id)
    if(!result)throw new UiError('결과를 찾을 수 없습니다.')
    updateProject(fresh);return result
  }
  async function ownedSourcePreview(owner:ProjectRecord,kind:'upscale'|'cut_source',id:string):Promise<AssetPreviewValue>{
    if(!id)throw new UiError('원본을 찾을 수 없습니다.')
    let value:AssetPreviewValue
    if(kind==='upscale'){
      const sources=await api<MediaInfo[]>(`/projects/${owner.id}/upscale/media`),source=sources.find(item=>item.id===id)
      if(!source)throw new UiError('원본을 찾을 수 없습니다.')
      value={key:crypto.randomUUID(),projectId:owner.id,kind,assetId:id,title:source.name,url:upscaleMediaUrl(owner.id,id),video:source.media_type==='video',info:{width:source.width,height:source.height,duration:source.duration,fps:source.fps,has_audio:source.has_audio}}
    }else{
      const inventory=await api<import('./lib/cut-edit').CutInventory>(`/projects/${owner.id}/cut`),source=inventory.sources.find(item=>item.id===id)
      if(!source)throw new UiError('원본을 찾을 수 없습니다.')
      value={key:crypto.randomUUID(),projectId:owner.id,kind,assetId:id,title:source.name,url:cutMediaUrl(owner.id,id),video:true,info:{width:source.width,height:source.height,duration:source.duration,has_audio:source.has_audio}}
    }
    if(currentProjectId.current!==owner.id)throw new UiError('프로젝트가 변경되었습니다.')
    return value
  }
  async function showPreview(value:AssetPreviewValue){
    if(currentProjectId.current!==value.projectId)throw new UiError('프로젝트가 변경되었습니다.')
    const dismissed=previewDismissed.current
    previewReady.current='';previewError.current='';setPreview(value)
    await waitForUi(()=>uiState.current.preview?.key===value.key||currentProjectId.current!==value.projectId||previewDismissed.current!==dismissed)
    await waitForUi(()=>previewReady.current===value.key||!!previewError.current||uiState.current.preview?.key!==value.key||previewDismissed.current!==dismissed)
    if(currentProjectId.current!==value.projectId)throw new UiError('프로젝트가 변경되었습니다.')
    if(uiState.current.preview?.key!==value.key||previewDismissed.current!==dismissed)throw new UiError('미리보기가 닫혔습니다.')
    if(previewError.current)throw new UiError(previewError.current)
    return {kind:value.kind,asset_id:value.assetId,project_id:value.projectId,opened:true,...(value.info?{media:value.info}:{})}
  }
  async function selectAsset(args:Record<string,unknown>){
    const owner=requireProject(),id=String(args.asset_id||'')
    if(!id)throw new UiError('선택할 자료를 확인하세요.')
    if(args.kind==='reference'){
      const control=await showReferences(),value=await control.select({mode:'ids',ids:[id]})
      if(currentProjectId.current!==owner.id)throw new UiError('프로젝트가 변경되었습니다.')
      await waitForUi(()=>uiState.current.referenceSelection.reference_ids.includes(id));return value
    }
    if(args.kind==='result'){
      const result=await ownedResult(owner,id)
      setContinuationSelection({projectId:owner.id,resultId:id});setTab(result.media_type.startsWith('video')?'video':'image')
      await waitForUi(()=>uiState.current.continuationSelection?.resultId===id);return {result_id:id,media_type:result.media_type}
    }
    if(args.kind==='upscale'){
      const values=await api<MediaInfo[]>(`/projects/${owner.id}/upscale/media`),source=values.find(value=>value.id===id)
      if(!source)throw new UiError('원본을 찾을 수 없습니다.')
      if(currentProjectId.current!==owner.id)throw new UiError('프로젝트가 변경되었습니다.')
      setSources(values);setUpscale(current=>current?.project_id===owner.id?{...current,source_id:id,operation:source.media_type==='image'?'image':current.operation==='interpolate'?'interpolate':'video'}:current);setTab('upscale')
      await waitForUi(()=>uiState.current.upscale?.source_id===id);return {source_id:id}
    }
    if(['cut_source','cut_analysis','cut_edit'].includes(String(args.kind))){
      const values=await api<import('./lib/cut-edit').CutInventory>(`/projects/${owner.id}/cut`)
      const source=args.kind==='cut_source'?values.sources.find(value=>value.id===id):null
      const edit=args.kind==='cut_edit'?values.edits.find(value=>value.id===id):null
      const analysis=args.kind==='cut_analysis'?values.analyses.find(value=>value.id===id):edit?values.analyses.find(value=>value.id===edit.analysis_id):null
      if(!source&&!analysis)throw new UiError('컷 자료를 찾을 수 없습니다.')
      if(analysis&&analysis.state!=='completed')throw new UiError('완료된 컷 분석을 선택하세요.')
      if(args.version!==undefined&&edit?.version!==args.version)throw new UiError('최신 편집 버전을 다시 확인하세요.')
      if(currentProjectId.current!==owner.id)throw new UiError('프로젝트가 변경되었습니다.')
      setCut(current=>current?.project_id===owner.id?{...current,source_id:source?.id||analysis!.source_id,analysis_id:analysis?.id??null,edit_id:edit?.id??null,edit_version:edit?.version??null}:current)
      setSelectedCutAnalysis(analysis?.id);setTab('cut');await waitForUi(()=>uiState.current.tab==='cut'&&uiState.current.cut?.source_id===(source?.id||analysis?.source_id))
      if(analysis)await waitForUi(()=>uiState.current.cutSelection.analysis_id===analysis.id)
      return {source_id:source?.id||analysis?.source_id,analysis_id:analysis?.id,edit_id:edit?.id,edit_version:edit?.version}
    }
    throw new UiError('선택할 자료 종류를 확인하세요.')
  }
  async function previewAsset(args:Record<string,unknown>){
    const owner=requireProject(),id=typeof args.asset_id==='string'?args.asset_id:'',key=crypto.randomUUID()
    let value:AssetPreviewValue
    if(args.kind==='result'){const result=await ownedResult(owner,id);value={key,projectId:owner.id,kind:'result',assetId:id,url:resultUrl(owner.id,id),video:result.media_type.startsWith('video')}}
    else if(args.kind==='input'){if(args.index===undefined&&!id)throw new UiError('미리 볼 사진을 지정하세요.');const index=typeof args.index==='number'?args.index:Number(id.replace(/^input:/,''));if(!Number.isInteger(index)||!owner.inputs[index])throw new UiError('사진을 찾을 수 없습니다.');value={key,projectId:owner.id,kind:'input',assetId:'input:'+index,url:inputUrl(owner.id,index)}}
    else if(args.kind==='reference'){const rows=await api<{items:{id:string}[]}>(`/projects/${owner.id}/references/selection`);if(!rows.items.some(row=>row.id===id))throw new UiError('사진을 찾을 수 없습니다.');value={key,projectId:owner.id,kind:'reference',assetId:id,url:referenceUrl(owner.id,id,true)}}
    else if(args.kind==='material'){const rows=await api<Material[]>(`/projects/${owner.id}/materials`),material=rows.find(row=>row.id===id);if(!material)throw new UiError('제작 자료를 찾을 수 없습니다.');value={key,projectId:owner.id,kind:'material',assetId:id,material}}
    else if(args.kind==='upscale'||args.kind==='cut_source')value=await ownedSourcePreview(owner,args.kind,id)
    else throw new UiError('자료 종류를 확인하세요.')
    return showPreview(value)
  }
  const operationHandlers=createAppOperationHandlers({
    home:async()=>{if(active||importBusy)throw new UiError('현재 작업이 끝난 뒤 홈으로 이동하세요.');await goHome(false);await waitForUi(()=>!currentProjectId.current);return {home:true}},
    openProject:async id=>{if(active||importBusy)throw new UiError('현재 작업이 끝난 뒤 프로젝트를 여세요.');const previous=currentProjectId.current??null,value=await api<ProjectRecord>(`/projects/${encodeURIComponent(id)}`);if((currentProjectId.current??null)!==previous)throw new UiError('프로젝트가 변경되었습니다.');await openProject(value,false,previous);await waitForUi(()=>currentProjectId.current===id);return {project_id:id,name:value.name}},
    tab:async value=>{requireProject();if(!['image','video','upscale','cut'].includes(value))throw new UiError('탭을 확인하세요.');setTab(value as typeof tab);await waitForUi(()=>uiState.current.tab===value);return {tab:value}},
    panel:async args=>{
      if(typeof args.open!=='boolean')throw new UiError('화면 열기 여부를 확인하세요.')
      const open=args.open
      if(args.panel==='settings'){if(args.settings_tab!==undefined&&!['general','agent','about'].includes(String(args.settings_tab)))throw new UiError('설정 탭을 확인하세요.');setSettingsTab((args.settings_tab??'general') as typeof settingsTab);setSettingsOpen(open);await waitForUi(()=>uiState.current.settingsOpen===open&&(!open||uiState.current.settingsTab===(args.settings_tab??'general')))}
      else if(args.panel==='preview'){if(open&&!uiState.current.preview)throw new UiError('열린 미리보기가 없습니다.');if(!open)closePreview();await waitForUi(()=>Boolean(uiState.current.preview)===open)}
      else{requireProject();if(args.panel==='queue'){setQueueOpen(open);await waitForUi(()=>uiState.current.queueOpen===open)}else if(args.panel==='composer'){setEditing(null);setComposerOpen(open);await waitForUi(()=>uiState.current.composerOpen===open)}else if(args.panel==='references'){setReferencesOpen(open);await waitForUi(()=>uiState.current.referencesOpen===open&&(!open||!!referenceControl.current))}else if(args.panel==='advanced'){setTab('video');setAdvancedOpen(open);await waitForUi(()=>uiState.current.tab==='video'&&uiState.current.advancedOpen===open)}else throw new UiError('화면 종류를 확인하세요.')}
      return {panel:args.panel,open,settings_tab:args.settings_tab}
    },
    layout:async args=>{const owner=requireProject();for(const [name,min,max] of [['composer_share',25,70],['agent_boundary',50,78]] as const){const value=args[name];if(value!==undefined&&(typeof value!=='number'||!Number.isFinite(value)||value<min||value>max))throw new UiError('패널 너비를 확인하세요.')}await waitForUi(()=>!!layoutControl.current);if(currentProjectId.current!==owner.id)throw new UiError('프로젝트가 변경되었습니다.');layoutControl.current!.apply(args);await waitForUi(()=>Object.entries(args).every(([name,value])=>layoutValue.current[name as keyof typeof layoutValue.current]===value));return {...layoutValue.current}},
    selectAsset,previewAsset,
    mediaControl:async args=>{
      const owner=requireProject(),kind=args.kind??'result'
      if(kind!=='result'&&kind!=='upscale'&&kind!=='cut_source')throw new UiError('영상 종류를 확인하세요.')
      const id=typeof args.asset_id==='string'?args.asset_id:kind==='result'&&typeof args.result_id==='string'?args.result_id:''
      if(kind==='result'&&args.asset_id&&args.result_id&&args.asset_id!==args.result_id)throw new UiError('영상 대상을 하나로 지정하세요.')
      if(kind==='result'){
        const result=await ownedResult(owner,id)
        if(!result.media_type.startsWith('video'))throw new UiError('영상 결과를 찾을 수 없습니다.')
        await selectAsset({kind:'result',asset_id:id})
      }else{
        const value=await ownedSourcePreview(owner,kind,id)
        if(!value.video)throw new UiError('영상 원본을 선택하세요.')
        await selectAsset({kind,asset_id:id});await showPreview(value)
      }
      const key=mediaKey(owner.id,kind,id)
      await waitForUi(()=>mediaRegistry.has(key)||currentProjectId.current!==owner.id)
      if(currentProjectId.current!==owner.id)throw new UiError('프로젝트가 변경되었습니다.')
      return {...await mediaRegistry.control(key,args),kind,asset_id:id,project_id:owner.id}
    },
    referenceSelection:async args=>{const owner=requireProject(),control=await showReferences(),value=await control.select(args);if(currentProjectId.current!==owner.id)throw new UiError('프로젝트가 변경되었습니다.');await waitForUi(()=>JSON.stringify(uiState.current.referenceSelection.reference_ids)===JSON.stringify(value.reference_ids));return value},
    bridge:()=>{if(!window.genesis)throw new UiError('Genesis 앱에서 실행하세요.');return window.genesis},
    preferencesChanged:value=>{setPrefs(value);applyPreferences(value)},
    imported:async(id,value)=>{const fresh=value??await api<ProjectRecord>(`/projects/${id}`);if(currentProjectId.current===id)updateProject(fresh);setProjects(await projectNavigator.list(api));return fresh},
  })
  async function prepareOperation(requestId?:string){await saveDrafts();operationDraftEpoch.current=userDraftEpoch.current;if(requestId)operationRequestEpochs.current.set(requestId,userDraftEpoch.current)}
  async function refreshWorkflowResults(requestId?:string){
    const id=currentProjectId.current,epoch=userDraftEpoch.current
    const fresh=await refreshProjectSnapshot(id??null)
    if(!id||!fresh||currentProjectId.current!==id)return
    setProject(current=>current?.id===id?fresh:current)
    const baseline=requestId?(operationRequestEpochs.current.get(requestId)??0):operationDraftEpoch.current
    if(epoch!==userDraftEpoch.current||epoch!==baseline)return
    setVideo(projectVideoDraft(fresh,models));setImage(projectImageDraft(fresh))
    setUpscale({...defaultUpscale(id),...fresh.requests.upscale});setCut({...defaultCut(id),...fresh.requests.cut})
  }
  const operations=useAppOperations(ready&&health.status==='ready',operationHandlers,uiContext)
  const readyLabel=active||speechBusy?t("생성 중"):speechOpen?(speechReady===null?(language==='ko'?'확인 중':'Checking'):speechReady?t("준비됨"):t("모델 준비 필요")):tab==='cut'?t("준비됨"):(tab==='upscale'?upscaleReady:tab==='image'?selectedImageReady(health,image):!!selectedModel?.ready)?t("준비됨"):tab==='upscale'?t("실행환경 준비 필요"):t("모델 준비 필요")
  if(!connected)return <div className="startup"><GenesisLogo/><h2>{fatal?t("시작할 수 없습니다"):t("Genesis를 준비하고 있습니다")}</h2><p>{fatal||t("잠시만 기다려주세요.")}</p></div>
  return <div className="app-shell"><SidebarPane><button className="brand" onClick={()=>void goHome()} disabled={locked}><GenesisLogo decorative/><span>{t("Genesis")}<small>{t("CREATIVE STUDIO")}</small></span></button><div className="sidebar-label">{t("WORKSPACE")}</div><button className={`nav-button ${!project?'current':''}`} disabled={locked} onClick={()=>void goHome()}><HomeIcon size={18}/>{t("홈")}</button><button className="nav-button" disabled={locked} onClick={openNewProject}><Plus size={18}/>{t("새 프로젝트")}</button><div className="sidebar-label projects-label">{t("PROJECTS")}</div><SidebarProjects projects={projects} activeId={project?.id} disabled={navigationLocked} onOpen={p=>void openProject(p)} onDelete={setDeleteTarget} onRename={setRenameTarget}/><button className="nav-button settings-nav" disabled={locked} onClick={()=>setSettingsOpen(true)}><SettingsIcon size={17}/>{t("설정")}</button><div className="local-badge"><i/>{t("내 컴퓨터에서 생성")}</div></SidebarPane>
    <main className="main-workspace" data-music-project={project?.id??""} data-speech={!!project&&speechOpen}><header className="app-header"><div className="breadcrumb">{project?<><button disabled={locked} aria-label={t("홈으로")} onClick={()=>void goHome()}><ArrowLeft size={16}/></button><span>{t("프로젝트")}</span><ChevronRight size={13}/><strong>{project.name}</strong><button className="icon-button project-delete-current" disabled={locked} aria-label={t("현재 프로젝트 삭제")} title={t("프로젝트 삭제")} onClick={()=>setDeleteTarget(project)}><Trash2 size={15}/></button></>:<><span>{t("나의 스튜디오")}</span><ChevronRight size={13}/><strong>{t("홈")}</strong></>}</div>{<div className="generation-tabs" onClickCapture={event=>{if(!(event.target as HTMLElement).closest('[data-mcp-edit-tab]'))setMcpEditingOpen(false)}}><button className={(project?!mcpEditingOpen&&!speechOpen&&tab==='image':homeFeature==='image')?'selected':''} disabled={navigationLocked} onClick={()=>chooseFeature('image')}><ImageIcon size={16}/>{t("이미지 생성")}</button><button className={(project?!mcpEditingOpen&&!speechOpen&&tab==='video':homeFeature==='video')?'selected':''} disabled={navigationLocked} onClick={()=>chooseFeature('video')}><Film size={16}/>{t("비디오 생성")}</button><button className={(project?speechOpen:homeFeature==='voice')?'selected':''} aria-pressed={project?speechOpen:homeFeature==='voice'} disabled={navigationLocked} onClick={()=>chooseFeature('voice')}><Mic size={16}/>{language==='ko'?'음성 생성':'Speech generation'}</button><button className={(project?!mcpEditingOpen&&!speechOpen&&tab==='upscale':homeFeature==='upscale')?'selected':''} disabled={navigationLocked} onClick={()=>chooseFeature('upscale')}><Expand size={16}/>{t("업스케일")}</button><button className={(project?!mcpEditingOpen&&!speechOpen&&tab==='cut':homeFeature==='cut')?'selected':''} disabled={navigationLocked} onClick={()=>chooseFeature('cut')}><Scissors size={16}/>{t("컷 편집")}</button><button data-mcp-edit-tab className={(project?mcpEditingOpen:homeFeature==='hyperframes')?'selected':''} disabled={navigationLocked} onClick={()=>chooseFeature('hyperframes')}><Scissors size={16}/>편집</button>{!project&&<button className={homeFeature==='music'?'selected':''} onClick={()=>chooseFeature('music')}><Music2 size={16}/>노래 생성</button>}</div>}<span className="header-status"><span className="header-status-label" aria-hidden="true"><i/>{readyLabel}</span><ResourceStatus value={resources} readyLabel={readyLabel}/></span></header>
      {(openingProject||projectListLoading)&&<ProjectLoading percent={openingProject?projectOpenProgress:projectListProgress} name={openingProject?.name}/>}
      <RequestNotice/>
      {ready&&<WorkflowMonitor projectId={project?.id??null} getUiContext={getUiContext} onJob={job.observe} onResults={workflow=>refreshWorkflowResults(workflow?.request_id).catch(value=>setNotice(errorText(value)))}/>}
      {operations.error&&<div className="operation-error" role="status">{t(operations.error)}<button className="text-button" onClick={operations.clearError}>{t("닫기")}</button></div>}
      {(notice||job.error)&&<div className="app-error" role="alert"><span>{notice||job.error}</span><button className="icon-button" aria-label={t("알림 닫기")} onClick={()=>{setNotice('');job.setError('')}}><X size={16}/></button></div>}
      {project&&!speechOpen&&!mcpEditingOpen&&tab==='video'&&!selectedModel?.ready&&<FeaturePreparation key="video" feature="video" recheck disabled={locked}/>}
      {project&&!speechOpen&&!mcpEditingOpen&&tab==='image'&&!selectedImageReady(health,image)&&<FeaturePreparation key="image" feature="image" recheck disabled={locked}/>}
      {project&&<Speech key={project.id} projectId={project.id} visible={speechOpen} disabled={otherLocked} onBusy={setSpeechBusy} onReady={setSpeechReady}/>}
      {project&&<div className="creation-tools"><button className="secondary" disabled={locked} onClick={()=>{setEditing(null);setComposerOpen(true)}}><Plus size={16}/>{t("목록에 추가")}</button><button className="secondary queue-open-button" disabled={!queue.value} onClick={()=>setQueueOpen(true)}><ListOrdered size={17}/>{t("생성 목록 ")}<span>{t("생성대기 ")}{queueGroups(queue.value?.items||[]).waiting.length}</span><span>{t("생성완료 ")}{queueGroups(queue.value?.items||[]).completed.length}</span>{queue.active&&<i className="queue-active-dot"/>}</button><button className="secondary mcp-connect-button" onClick={()=>{setSettingsTab('agent');setSettingsOpen(true)}}><Bot size={17}/>MCP 연결</button></div>}
      {!project?<div className="home-agent-workspace"><div>{homeFeature&&<FeaturePreparation key={homeFeature} feature={homeFeature} showReady/>}<Home loading={projectListLoading} projects={projects} onOpen={p=>void openProject(p)} onNew={openNewProject} onDelete={setDeleteTarget} disabled={locked}/></div></div>:mcpEditingOpen?<McpEditingPanel key={project.id} projectId={project.id}/>:<WorkspacePanes onController={registerLayout} onLayout={observeLayout} agent={null}>{tab==='cut'&&cut?<CutEdit key={project.id} selectedAnalysisId={selectedCutAnalysis} onSelection={setCutSelection} project={project} value={cut} onChange={value=>{++userDraftEpoch.current;setCut(value)}} active={locked} job={currentJob} onRun={async request=>{await job.start('cut',request)}} onCancel={cancel}/>:tab==='video'&&video?<VideoGeneration onReferenceSelection={setReferenceSelection} advancedOpen={advancedOpen} onAdvancedOpen={setAdvancedOpen} queueCount={queueGroups(queue.value?.items||[]).waiting.length} draftCache={videoDraftCache.current} models={models} onImport={importImages} modelReady={!!selectedModel?.ready} project={project} value={video} onChange={changeVideo} active={locked} job={currentJob} h3Queue={video.model_id==='minimax-h3'?queue.value:null} onImage={chooseImage} onProject={updateProject} onContinue={job.continueVideo} onRemake={remakeVideo} selectedSourceId={continuationSource?.id} onSelectSource={selectContinuation} onGenerate={()=>void generate('single')} onGenerateQueue={()=>void generate('queue')} onCancel={cancel}/>:tab==='upscale'&&upscale?<Upscale onReferenceSelection={setReferenceSelection} queueCount={queueGroups(queue.value?.items||[]).waiting.length} project={project} value={upscale} sources={sources} ready={upscaleReady} active={locked} job={currentJob} onChange={value=>{++userDraftEpoch.current;setUpscale(value)}} onImport={importUpscaleMedia} onPhotoImport={importUpscalePhoto} onReference={referenceForUpscale} onGenerate={()=>void generate('single')} onGenerateQueue={()=>void generate('queue')} onCancel={cancel}/>:image&&<ImageGeneration key={project.id} selectedSourceId={continuationSource?.id} onSelectSource={selectContinuation} queueCount={queueGroups(queue.value?.items||[]).waiting.length} onMakeVideo={result=>void makeVideoFromImage(result)} modelReady={health.image_ready} onReadyChange={()=>{void api<Health>('/health').then(setHealth).catch(error=>setNotice(errorText(error)))}} onImport={importImages} onProject={updateProject} project={project} value={image} onChange={changeImage} active={locked} job={currentJob} onGenerate={()=>void generate('single')} onGenerateQueue={()=>void generate('queue')} onCancel={cancel}/>}</WorkspacePanes>}</main>
    {referencesOpen&&project&&<ReferencePicker projectId={project.id} capacity={null} onController={registerReferences} onSelection={setReferenceSelection} onDeleted={updateProject} onSelect={(_paths,value)=>updateProject(value)} onClose={()=>setReferencesOpen(false)}/>}
    {preview&&<AssetPreview value={preview} onReady={key=>{previewReady.current=key}} onError={value=>{previewError.current=value}} onClose={closePreview}/>}
    {newOpen&&<div className="modal-overlay"><form className="modal small-modal" onSubmit={e=>{e.preventDefault();void createProject()}}><button type="button" className="icon-button close" aria-label={t("새 프로젝트 닫기")} onClick={()=>setNewOpen(false)}><X size={19}/></button><p className="eyebrow">{t("A NEW BEGINNING")}</p><h2>{t("새 프로젝트")}</h2><p className="muted">{t("만들 이미지와 영상을 한곳에 모아두세요.")}</p><label className="stacked-label" htmlFor="project-name">{t("프로젝트 이름")}</label><input autoFocus id="project-name" placeholder={t("새 프로젝트")} maxLength={120} value={name} onChange={e=>setName(e.target.value)}/><footer className="modal-footer"><button type="button" className="secondary" onClick={()=>setNewOpen(false)}>{t("취소")}</button><button className="primary" type="submit">{t("만들기")}</button></footer></form></div>}
    {settingsOpen&&<AppSettings initialTab={settingsTab} onTabChange={setSettingsTab} health={health} prefs={prefs} onChange={changePreferences} onClose={()=>{setSettingsOpen(false);setSettingsRevision(n=>n+1)}}/>}
    {deleteTarget&&<DeleteProjectDialog project={deleteTarget} onDelete={deleteProject} onClose={()=>{if(!deleting)setDeleteTarget(null)}}/>}
    {renameTarget&&<RenameProjectDialog project={renameTarget} onSave={renameProject} onClose={()=>{if(!renaming)setRenameTarget(null)}}/>}
    {composerOpen&&project&&(editing?.kind==='cut'||(!editing&&tab==='cut')?<CutEditComposer project={project} item={editing} initialValue={cut} onSave={saveQueue} onClose={()=>{setComposerOpen(false);setEditing(null)}}/>:editing?.kind==='upscale'||(!editing&&tab==='upscale')?<UpscaleComposer onReferenceSelection={setReferenceSelection} project={project} item={editing} initialValue={upscale} sources={sources} onImport={importUpscaleMedia} onPhotoImport={importUpscalePhoto} onReference={referenceForUpscale} onSave={saveQueue} onClose={()=>{setComposerOpen(false);setEditing(null)}}/>:<QueueComposer onReferenceSelection={setReferenceSelection} key={project.id} models={models} project={project} initialVideo={video} initialKind={tab==='image'?'image':'video'} item={editing} queueItems={queue.value?.items??[]} onSave={saveQueue} onImport={importImage} onImportImages={importImages} onProject={updateProject} onClose={()=>{setComposerOpen(false);setEditing(null)}}/>)}
    {queueOpen&&project&&<div hidden={composerOpen&&keepsGenerationQueue(editing)}>{(queue.value?.items?.some(i=>i.kind==='cut')?<CutEditQueue project={project} value={queue.value} active={queue.active} directActive={job.active||speechBusy} onClose={()=>setQueueOpen(false)} onEdit={editItem} onAction={(p,b,m)=>void queueAction(p,b,m)}/>:<GenerationQueue key={project.id} projects={projects} copySupported={health.release_track==='minimax-h3-16gb'} starting={h3QueueStart&&acceptingGeneration} models={models} project={project} value={queue.value} active={queue.active} directActive={job.active||speechBusy} onClose={()=>setQueueOpen(false)} onEdit={editItem} onAction={(p,b,m)=>void queueAction(p,b,m)}/>)}</div>}

  </div>
}
void loadPreferences().then(prefs=>createRoot(document.getElementById('root')!).render(<App initialPrefs={prefs}/>))



