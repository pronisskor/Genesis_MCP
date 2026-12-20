import {H3QueueIdentity} from './H3ResultIdentity'
import {preserveQueueTitle} from '../lib/h3-result-identity'
import {validImageRequest} from '../lib/image-requests'
import type {ReferenceSelection} from './ReferencePicker'
import { t, errorText, useUiMessage } from '../lib/i18n'
import { useRef,useState } from 'react'
import { X,Film,Image,Plus,Check } from 'lucide-react'
import { defaultImage,defaultVideo,type H3ReferenceTag,type ImportPhotos,type ProjectRecord,type VideoRequest,type ImageRequest,type QueueItem } from '../lib/client'
import {useVideoResolution} from '../lib/use-video-resolution'
import {selectedVideoModel,validVideoInputs,type VideoModel,type VideoDraftCache} from '../lib/video-models'
import { queueInput } from '../lib/queue'
import { ImageComposer } from './ImageComposer'
import { VideoComposer } from './VideoComposer'
import { VideoSettingsControls } from './VideoSettingsControls'
import { AdvancedVideoSettings } from './AdvancedVideoSettings'
import { ReferencePicker } from './ReferencePicker'
import {PhotoImportButton} from './PhotoImportButton'
import {photoImportNotice} from '../lib/photo-import'
import {normalizePhotoSize,withPhotoSize} from '../lib/photo-size-auto'
import {projectImageDraft,projectVideoDraft} from '../lib/project-drafts'

function clearVideoInputs(request:VideoRequest):VideoRequest{
  return {...request,prompt:'',negative_prompt:'',start_image_path:null,end_image_path:null,
    reference_image_paths:[],h3_audio_reference_ids:undefined}
}

export function QueueComposer({models,project,initialVideo,initialKind,item,queueItems=[],onSave,onImport,onImportImages,onProject,onClose,onReferenceSelection}:{models:VideoModel[];project:ProjectRecord;initialVideo?:VideoRequest|null;initialKind:'image'|'video';item:QueueItem|null;queueItems?:QueueItem[];onSave:(entry:ReturnType<typeof queueInput>,id?:string)=>Promise<void>;onImport:(file?:File)=>Promise<string|null>;onImportImages:ImportPhotos;onProject:(p:ProjectRecord)=>void;onClose:()=>void;onReferenceSelection?:(value:ReferenceSelection)=>void}){
  const draftCache=useRef<VideoDraftCache>(new Map())
  const [kind,setKind]=useState<'image'|'video'>(item?.kind==='image'?'image':item?.kind==='video'?'video':initialKind)
  const [library,setLibrary]=useState(false),[photoNotice,setPhotoNotice]=useUiMessage()
  const [image,setImage]=useState<ImageRequest>(()=>item?.kind==='image'?projectImageDraft({...project,requests:{...project.requests,image:structuredClone(item.request) as ImageRequest}}):{...projectImageDraft(project),prompt:''})
  const [video,setVideo]=useState<VideoRequest>(()=>{
    const fallback=projectVideoDraft(initialVideo?{...project,requests:{...project.requests,video:initialVideo}}:project,models)
    if(item?.kind!=='video')return clearVideoInputs(fallback)
    const request=projectVideoDraft({...project,requests:{...project.requests,model_drafts:undefined,video:structuredClone(item.request) as VideoRequest}},models)
    return {...request,resolution:normalizePhotoSize(request.resolution,fallback.resolution)}
  })
  const model=selectedVideoModel(models,video),caps=model?.capabilities
  const [busy,setBusy]=useState(false),[error,setError]=useUiMessage(),[saved,setSaved]=useState(0),[durationValid,setDurationValid]=useState(true),[upscaleValid,setUpscaleValid]=useState(true),[advanced,setAdvanced]=useState(false)
  const [upscaleRevision,setUpscaleRevision]=useState(0)
  const {plan,error:resolutionError}=useVideoResolution(video,caps)
  const [editId,setEditId]=useState(item?.id)
  const saving=useRef(false)
  const valid=kind==='image'?validImageRequest(image):durationValid&&upscaleValid&&!!video.prompt.trim()&&!!plan&&validVideoInputs(video,caps)
  async function save(){if(saving.current||busy||!valid)return;saving.current=true;setBusy(true);setError('');try{await onSave(preserveQueueTitle(queueInput(kind,kind==='image'?image:video),item,editId,queueItems),editId);setSaved(n=>n+1);setEditId(undefined);if(kind==='image')setImage(v=>({...v,prompt:''}));else setVideo(clearVideoInputs)}catch(e){setError(errorText((e as Error)))}finally{saving.current=false;setBusy(false)}}
  async function importReference(files?:File[],referenceTag?:H3ReferenceTag){if(saving.current||busy)return [];setBusy(true);try{return await onImportImages(files,referenceTag)}finally{setBusy(false)}}
  async function storePhotos(files:File[]){setError('');try{const paths=await importReference(files);if(paths.length)setPhotoNotice(photoImportNotice(paths.length))}catch(e){setError(errorText(e))}}
  async function photo(slot?:'start'|'end',file?:File){if(saving.current||busy)return;saving.current=true;setBusy(true);setError('');try{const path=await onImport(file);if(path&&slot)setVideo(v=>withPhotoSize(v,{...v,[slot==='start'?'start_image_path':'end_image_path']:path}))}catch(e){setError(errorText((e as Error)))}finally{saving.current=false;setBusy(false)}}
  return <div className="modal-overlay"><section className="modal queue-composer-modal" role="dialog" aria-label={t("목록에 추가")}><button className="icon-button close" disabled={busy} aria-label={t("목록에 추가 닫기")} onClick={onClose}><X size={19}/></button><p className="eyebrow">{t("PREPARE YOUR NEXT CREATION")}</p><h2>{editId?t("목록 항목 수정"):t("목록에 추가")}</h2><p className="muted">{t("이미지와 영상을 준비해 같은 생성대기에 저장하세요.")}</p>
    <div className="generation-tabs composer-tabs"><button disabled={busy||!!editId} className={kind==='image'?'selected':''} onClick={()=>{setKind('image');setError('')}}><Image size={16}/>{t("이미지 생성")}</button><button disabled={busy||!!editId} className={kind==='video'?'selected':''} onClick={()=>{setKind('video');setError('')}}><Film size={16}/>{t("비디오 생성")}</button></div>
    {saved>0&&<div className="composer-saved" role="status"><Check size={16}/>{t("저장했습니다. 다른 항목도 이어서 추가할 수 있습니다.")}</div>}
    <H3QueueIdentity item={item} editId={editId} items={queueItems} modelId={video.model_id} korean={document.documentElement.lang!=='en'}/>{kind==='image'?<><ImageComposer project={project} onImport={importReference} onProject={onProject} idPrefix="queue-" value={image} disabled={busy} onChange={setImage}/>{<div className="composer-references"><PhotoImportButton className="secondary" disabled={busy} label={t("참고 사진 보관")} onFiles={storePhotos}><Plus size={15}/>{t("참고 사진 보관")}</PhotoImportButton>{photoNotice&&<p className="hint" role="status">{photoNotice}</p>}<p className="hint">{t("사진은 프로젝트에 보관하며 영상의 시작·끝 사진으로 선택할 수 있습니다. 이미지는 작성한 프롬프트로 생성합니다.")}</p><button className="text-button" disabled={busy} onClick={()=>setLibrary(true)}>{t("레퍼런스 이미지 보기")}</button></div>}</>:<><VideoComposer onReferenceSelection={onReferenceSelection} draftCache={draftCache.current} models={models} onImport={importReference} idPrefix="queue-" value={video} project={project} disabled={busy} onChange={setVideo} onImage={(slot,file)=>photo(slot,file)} onProject={onProject}/><div className="queue-video-settings"><VideoSettingsControls caps={caps} idPrefix="queue-" value={video} plan={plan} disabled={busy} onChange={setVideo} onAdvanced={()=>setAdvanced(true)} onDurationValidity={setDurationValid} onUpscaleValidity={setUpscaleValid} upscaleRevision={upscaleRevision}/></div></>}
    {(error||(kind==='video'&&resolutionError))&&<p className="inline-error" role="alert">{error||resolutionError}</p>}<footer className="modal-footer"><span className="muted">{t("저장해도 이 창은 열려 있습니다.")}</span><button className="secondary" disabled={busy} onClick={onClose}>{t("닫기")}</button><button className="primary" disabled={busy||!valid} onClick={()=>void save()}>{busy?t("저장 중…"):editId?t("수정 저장"):t("목록에 저장")}</button></footer>
  </section>{library&&<ReferencePicker onSelection={onReferenceSelection} projectId={project.id} capacity={1} onSelect={(_paths,fresh)=>onProject(fresh)} onDeleted={onProject} onClose={()=>setLibrary(false)}/>} {advanced&&<AdvancedVideoSettings caps={caps} value={video} plan={plan} project={project} onClose={()=>setAdvanced(false)} onApply={next=>{setVideo(next);setUpscaleRevision(n=>n+1);setAdvanced(false)}}/>}</div>
}
