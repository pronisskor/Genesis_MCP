import type {ReferenceSelection} from './ReferencePicker'
import {useRef,useState} from 'react'
import {ArrowLeft,ArrowRight,Plus,X} from 'lucide-react'
import {t,errorText,useUiMessage} from '../lib/i18n'
import {inputUrl,type H3ReferenceTag,type ImportPhotos,type ProjectRecord,type VideoRequest} from '../lib/client'
import type {VideoCapabilities} from '../lib/video-models'
import {ReferencePicker} from './ReferencePicker'
import {H3ReferenceCards} from './H3ReferenceCards'
import {PhotoImportButton} from './PhotoImportButton'
import {connectVideoPhotos,photoImportNotice} from '../lib/photo-import'
import {droppedPhoto,isFileDrag} from '../lib/photo-drop'
export function VideoReferenceSelection({value,project,caps,disabled,onChange,onImport,onProject,onReferenceSelection}:{value:VideoRequest;project:ProjectRecord;caps:VideoCapabilities;disabled:boolean;onChange:(v:VideoRequest)=>void;onImport:ImportPhotos;onProject?:(p:ProjectRecord)=>void;onReferenceSelection?:(value:ReferenceSelection)=>void}){
  const [library,setLibrary]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useUiMessage(),working=useRef(false)
  const [notice,setNotice]=useUiMessage()
  const [referenceTag,setReferenceTag]=useState<H3ReferenceTag|''>('')
  const h3=value.model_id==='minimax-h3'
  const paths=value.reference_image_paths??[],maximum=caps.max_reference_images,blocked=disabled||busy
  const latest=useRef({value,caps});latest.current={value,caps}
  function add(added:string[]){onChange({...value,reference_image_paths:[...paths,...added].slice(0,maximum)})}
  async function photo(files:File[]){
    if(blocked||working.current)return
    working.current=true
    setBusy(true);setError('');setNotice('')
    try{
      const imported=await onImport(files,(h3&&referenceTag)||undefined)
      if(imported.length&&latest.current.value.project_id===value.project_id){
        setReferenceTag('')
        const next=connectVideoPhotos(latest.current.value,imported,'references',latest.current.caps.max_reference_images)
        onChange(next.request);setNotice(photoImportNotice(imported.length,next.attached))
      }
    }catch(e){setError(errorText(e))}
    finally{working.current=false;setBusy(false)}
  }
  function move(index:number,direction:number){const next=[...paths],target=index+direction;if(target<0||target>=next.length)return;[next[index],next[target]]=[next[target],next[index]];onChange({...value,reference_image_paths:next})}
  return <section className="video-references" onDragOver={e=>{if(isFileDrag(e.dataTransfer))e.preventDefault()}} onDrop={e=>{if(!isFileDrag(e.dataTransfer))return;e.preventDefault();e.stopPropagation();try{void photo([droppedPhoto(e.dataTransfer)])}catch(error){setError(errorText(error))}}}>
    <div className="input-heading"><h3>{t('레퍼런스 사진')} <small>{paths.length}/{maximum}</small></h3>
      <div className="h3-reference-import">
        {h3&&<select className="h3-reference-import-tag" aria-label={t('추가할 사진의 표식')} value={referenceTag}
          disabled={blocked} onChange={event=>setReferenceTag(event.currentTarget.value as H3ReferenceTag|'')}>
          <option value="">{t('파일명 유지')}</option>
          <option value="CHAR">{t('캐릭터＋의상')} · CHAR_</option>
          <option value="BG">{t('배경')} · BG_</option>
          <option value="PROP">{t('소품')} · PROP_</option>
        </select>}
        <PhotoImportButton className="text-button reference-photo-add" disabled={blocked} label={t('사진 추가')} onFiles={photo}><Plus size={14}/>{t('사진 추가')}</PhotoImportButton>
      </div>
    </div>
    {h3?<H3ReferenceCards key={project.id} paths={paths} project={project} disabled={blocked}
      onChange={reference_image_paths=>onChange({...value,reference_image_paths})}/>
      :<div className="video-reference-cards">{paths.map((path,index)=>{const input=project.inputs.indexOf(path),name=project.input_metadata?.[path]?.name||path.split(/[\\/]/).pop();return <article className="video-reference-card" key={index+':'+path} data-reference-index={index}><div className="reference-card-image">{input>=0?<img draggable={false} src={inputUrl(project.id,input)} alt={name}/>:<span>{t('사진 확인 필요')}</span>}<button type="button" className="remove-image" aria-label={t('레퍼런스 {0} 제거',{0:index+1})} disabled={blocked} onClick={()=>onChange({...value,reference_image_paths:paths.filter((_,n)=>n!==index)})}><X size={13}/></button></div><strong>{`<Picture ${index+1}>`}</strong><small title={name}>{name}</small><div><button type="button" className="icon-button" aria-label={t('레퍼런스 {0} 앞으로',{0:index+1})} disabled={blocked||index===0} onClick={()=>move(index,-1)}><ArrowLeft size={13}/></button><button type="button" className="icon-button" aria-label={t('레퍼런스 {0} 뒤로',{0:index+1})} disabled={blocked||index===paths.length-1} onClick={()=>move(index,1)}><ArrowRight size={13}/></button></div></article>})}</div>}
    <button type="button" className="text-button reference-library-open" disabled={blocked||paths.length>=maximum} onClick={()=>setLibrary(true)}>{t('레퍼런스 이미지 보기')}</button><p className="hint">{t('인물·장면·스타일을 참고합니다. 프롬프트에서 사진 번호를 사용하세요.')}</p>
    {paths.length<(caps.min_reference_images??0)&&<p className="hint">{t('레퍼런스 사진을 {0}장 이상 선택하세요.',{0:caps.min_reference_images??0})}</p>}{notice&&<p role="status" className="hint">{notice}</p>}{error&&<p role="alert" className="photo-drop-error">{error}</p>}
    {library&&<ReferencePicker onSelection={onReferenceSelection} projectId={project.id} capacity={maximum-paths.length} onSelect={(selected,fresh)=>{onProject?.(fresh);add(selected)}} onDeleted={onProject} onClose={()=>setLibrary(false)}/>}
  </section>
}
