import type {ReferenceSelection} from './ReferencePicker'
import { t, errorText, useUiMessage } from '../lib/i18n'
import { useEffect, useRef, useState, type DragEvent } from 'react'
import { ArrowLeftRight, ImagePlus, Plus, X } from 'lucide-react'
import { inputUrl, type ProjectRecord, type VideoRequest } from '../lib/client'
import { droppedPhoto, isFileDrag } from '../lib/photo-drop'
import { ReferencePicker } from './ReferencePicker'
import {PhotoImportButton} from './PhotoImportButton'
import {connectVideoPhotos,photoImportNotice} from '../lib/photo-import'

const ORDER='application/x-genesis-photo-slot'
export function PhotoSelection({value,project,disabled,onChange,onImage,onImport,onProject,onReferenceSelection}:{value:VideoRequest;project:ProjectRecord;disabled:boolean;onChange:(v:VideoRequest)=>void;onImage:(slot:'start'|'end',file?:File)=>Promise<void>;onImport:(files?:File[])=>Promise<string[]>;onProject?:(p:ProjectRecord)=>void;onReferenceSelection?:(value:ReferenceSelection)=>void}){
  const [busy,setBusy]=useState(false),[error,setError]=useUiMessage(),[hover,setHover]=useState<'start'|'end'|null>(null),[library,setLibrary]=useState(false)
  const [notice,setNotice]=useUiMessage()
  const importing=useRef(false),blocked=disabled||busy
  const latest=useRef(value);latest.current=value
  useEffect(()=>{if(blocked)setHover(null)},[blocked])
  async function photo(slot:'start'|'end',file?:File){if(blocked||importing.current)return;importing.current=true;setBusy(true);setError('');try{await onImage(slot,file)}catch(e){setError(errorText((e as Error)))}finally{importing.current=false;setBusy(false)}}
  async function photos(files:File[]){
    if(blocked||importing.current)return
    importing.current=true;setBusy(true);setError('');setNotice('')
    try{const paths=await onImport(files);if(paths.length&&latest.current.project_id===value.project_id){const next=connectVideoPhotos(latest.current,paths,'start_end',2);onChange(next.request);setNotice(photoImportNotice(paths.length,next.attached))}}
    catch(e){setError(errorText(e))}finally{importing.current=false;setBusy(false)}
  }
  function drag(event:DragEvent,slot:'start'|'end'){if(!isFileDrag(event.dataTransfer)&&!event.dataTransfer.types.includes(ORDER))return;event.preventDefault();event.stopPropagation();event.dataTransfer.dropEffect=blocked?'none':isFileDrag(event.dataTransfer)?'copy':'move';if(!blocked)setHover(slot)}
  function drop(event:DragEvent,slot:'start'|'end'){drag(event,slot);setHover(null);if(blocked)return;if(event.dataTransfer.types.includes(ORDER)){const from=event.dataTransfer.getData(ORDER);if((from==='start'||from==='end')&&from!==slot)swap();return}if(isFileDrag(event.dataTransfer))try{void photo(slot,droppedPhoto(event.dataTransfer))}catch(e){setError(errorText((e as Error)))}}
  function swap(){onChange({...value,start_image_path:value.end_image_path,end_image_path:value.start_image_path})}
  function add(paths:string[],fresh:ProjectRecord){onProject?.(fresh);const next={...value};if(paths.length===2){next.start_image_path=paths[0];next.end_image_path=paths[1]}else if(!next.start_image_path)next.start_image_path=paths[0];else next.end_image_path=paths[0];onChange(next)}
  return <><div className="input-heading"><h3>{t("참고 사진")}</h3><PhotoImportButton className="text-button photo-add" disabled={blocked} label={t("사진 추가")} onFiles={photos}><Plus size={14}/>{t("사진 추가")}</PhotoImportButton></div><div className="selected-photos"><div className="image-slots">{(['start','end'] as const).map(slot=>{const path=slot==='start'?value.start_image_path:value.end_image_path,index=path?project.inputs.indexOf(path):-1,name=path?project.input_metadata?.[path]?.name||t("{0} 사진",{0:slot==='start'?t("시작"):t("끝")}):'';return <div key={slot} className={`image-slot ${hover===slot?'drag-over':''}`} data-slot={slot} draggable={!!path&&!blocked} onDragStart={e=>{if(!path||blocked){e.preventDefault();return}e.dataTransfer.setData(ORDER,slot);e.dataTransfer.effectAllowed='move'}} onDragEnd={()=>setHover(null)} onDragOver={e=>drag(e,slot)} onDrop={e=>drop(e,slot)} onDragLeave={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node|null))setHover(null)}}><button type="button" className={path?'image-choice filled':'image-choice'} disabled={blocked} aria-label={slot==='start'?t("시작 사진 선택"):t("끝 사진 선택")} onClick={()=>void photo(slot)}>{index>=0?<img draggable={false} src={inputUrl(project.id,index)} alt={name}/>:<ImagePlus size={24}/>}<span>{slot==='start'?t("시작"):t("끝")}</span>{!path&&<small>{t("끌어놓거나 클릭하세요")}</small>}</button>{path&&<button type="button" className="remove-image" disabled={blocked} aria-label={t("{0} 사진 제거",{0:slot==='start'?t("시작"):t("끝")})} onClick={()=>onChange({...value,[slot==='start'?'start_image_path':'end_image_path']:null})}><X size={13}/></button>}{path&&<small className="photo-name" title={name}>{name}</small>}</div>})}</div><div className="photo-selection-tools"><button type="button" className="text-button" disabled={blocked||(!value.start_image_path&&!value.end_image_path)} onClick={swap} aria-label={t("시작과 끝 사진 순서 바꾸기")}><ArrowLeftRight size={14}/>{t("순서 바꾸기")}</button><button type="button" className="text-button" disabled={blocked} onClick={()=>setLibrary(true)}><ImagePlus size={14}/>{t("레퍼런스 추가")}</button></div></div><p className="hint">{busy?t("사진을 가져오고 있습니다…"):t("사진을 끌어서 시작·끝 순서를 바꿀 수 있습니다.")}</p>{value.end_image_path&&!value.start_image_path&&<p className="photo-drop-error" role="alert">{t("끝 사진은 보관되어 있습니다. 생성하려면 시작 사진을 추가하거나 끝 사진을 빼주세요.")}</p>}{notice&&<p className="hint" role="status">{notice}</p>}{error&&<p className="photo-drop-error" role="alert">{error}</p>}{library&&<ReferencePicker onSelection={onReferenceSelection} projectId={project.id} onSelect={add} onDeleted={onProject} onClose={()=>setLibrary(false)}/>}</>
}
