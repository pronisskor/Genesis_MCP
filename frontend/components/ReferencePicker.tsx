import { t, uiText, errorText, useUiMessage } from '../lib/i18n'
import { useEffect, useRef, useState } from 'react'
import { Check, ChevronLeft, ChevronRight, Search, Trash2, X, ZoomIn, FolderPlus, Pencil } from 'lucide-react'
import { api, referenceUrl, type ProjectRecord } from '../lib/client'
import {PhotoImportButton} from './PhotoImportButton'
import {Plus} from 'lucide-react'
import {photoImportNotice} from '../lib/photo-import'
import '../reference-bulk-actions.css'

type Reference={id:string;source:'input'|'result'|'media';name:string;created_at:string;folder_id:string|null}
type Folder={id:string;name:string;sort:'recent'|'name_numeric'}
type Page={items:Reference[];total:number;offset:number;limit:number;folders:Folder[];sort:'recent'|'name_numeric';migration_warnings?:unknown[]}
export type ReferenceSelection={folder_id:string;reference_ids:string[]}
export interface ReferenceControl {select:(args:Record<string,unknown>)=>Promise<ReferenceSelection>;preview:(id:string)=>Promise<{reference_id:string}>}
type Props={projectId:string;capacity?:number|null;onSelect:(paths:string[],project:ProjectRecord)=>void;onDeleted?:(project:ProjectRecord)=>void;onClose:()=>void;onSelection?:(value:ReferenceSelection)=>void;onController?:(control:ReferenceControl|null)=>void}
export function ReferencePicker({projectId,capacity=2,onSelect,onDeleted,onClose,onSelection,onController}:Props){
  const [query,setQuery]=useState(''),[offset,setOffset]=useState(0),[page,setPage]=useState<Page|null>(null),[selected,setSelected]=useState<Reference[]>([])
  const [busy,setBusy]=useState(false),[error,setError]=useUiMessage(),[preview,setPreview]=useState<Reference|null>(null)
  const [pendingDelete,setPendingDelete]=useState<Reference[]|null>(null),[refresh,setRefresh]=useState(0),[notice,setNotice]=useUiMessage()
  const [folderId,setFolderId]=useState('all'),[folders,setFolders]=useState<Folder[]>([]),[moveTo,setMoveTo]=useState('')
  const [editingFolder,setEditingFolder]=useState<'new'|'rename'|null>(null),[folderName,setFolderName]=useState('')
  const dialog=useRef<HTMLElement>(null),search=useRef<HTMLInputElement>(null),confirmation=useRef<HTMLElement>(null),cancel=useRef<HTMLButtonElement>(null),previewDialog=useRef<HTMLDivElement>(null),operation=useRef(false)
  useEffect(()=>{onSelection?.({folder_id:folderId,reference_ids:selected.map(item=>item.id)})},[folderId,selected,onSelection])
  useEffect(()=>{
    onController?.({select:async args=>{
      if(operation.current)throw Error('현재 사진 작업을 처리 중입니다.')
      const target=typeof args.folder_id==='string'?args.folder_id:folderId
      if(args.mode==='none'){
        if(target!==folderId)await api(`/projects/${projectId}/references/selection?q=&folder_id=${encodeURIComponent(target==='unfiled'?'':target)}`)
        setFolderId(target);setSelected([]);return{folder_id:target,reference_ids:[]}
      }
      if(args.mode!=='all'&&args.mode!=='ids')throw Error('사진 선택 방식을 확인하세요.')
      const filter=target==='all'?'':`&folder_id=${encodeURIComponent(target==='unfiled'?'':target)}`
      const answer=await api<{items:Reference[]}>(`/projects/${projectId}/references/selection?q=${encodeURIComponent(query)}${filter}`)
      const ids=args.mode==='all'?answer.items.map(item=>item.id):args.ids
      if(!Array.isArray(ids)||ids.some(id=>typeof id!=='string'||!answer.items.some(item=>item.id===id)))throw Error('현재 폴더에서 선택할 사진을 찾을 수 없습니다.')
      const rows=[...new Set(ids)].map(id=>answer.items.find(item=>item.id===id)!)
      setFolderId(target);setOffset(0);setSelected(rows)
      return{folder_id:target,reference_ids:rows.map(item=>item.id)}
    },preview:async id=>{
      const answer=await api<{items:Reference[]}>(`/projects/${projectId}/references/selection`)
      const row=answer.items.find(item=>item.id===id);if(!row)throw Error('사진을 찾을 수 없습니다.');setPreview(row);return{reference_id:id}
    }})
    return()=>onController?.(null)
  },[onController,folderId,query,projectId])
  useEffect(()=>{const previous=document.activeElement as HTMLElement;search.current?.focus();return()=>previous?.focus()},[])
  useEffect(()=>{if(dialog.current)dialog.current.inert=!!pendingDelete;if(pendingDelete)cancel.current?.focus();else search.current?.focus()},[pendingDelete])
  useEffect(()=>{if(preview)previewDialog.current?.querySelector('button')?.focus()},[preview])
  useEffect(()=>{
    let live=true;setPage(null)
    const filter=folderId==='all'?'':`&folder_id=${encodeURIComponent(folderId==='unfiled'?'':folderId)}`
    const timer=setTimeout(()=>{void api<Page>(`/projects/${projectId}/references?q=${encodeURIComponent(query)}&offset=${offset}&limit=24${filter}`).then(p=>{if(live){setPage(p);setFolders(p.folders);setError('')}}).catch(e=>{if(live)setError(errorText(e))})},180)
    return()=>{live=false;clearTimeout(timer)}
  },[projectId,query,offset,refresh,folderId])
  async function saveFolder(){
    if(operation.current||!folderName.trim()||!editingFolder)return
    operation.current=true;setBusy(true);setError('')
    try{
      const folder=await api<Folder>(`/projects/${projectId}/reference-folders${editingFolder==='rename'?'/'+folderId:''}`,{name:folderName.trim()},editingFolder==='rename'?'PUT':'POST')
      setEditingFolder(null);setFolderId(folder.id);setOffset(0);setRefresh(n=>n+1);setNotice(uiText("폴더를 저장했습니다."))
    }catch(e){setError(errorText((e as Error)))}finally{operation.current=false;setBusy(false)}
  }
  async function movePhotos(){
    if(operation.current||!selected.length)return
    operation.current=true;setBusy(true);setError('')
    try{
      const project=await api<ProjectRecord>(`/projects/${projectId}/references/folder`,{ids:selected.map(r=>r.id),folder_id:moveTo||null},'PUT')
      onDeleted?.(project);setSelected([]);setOffset(0);setRefresh(n=>n+1);setNotice(uiText("선택한 사진을 옮겼습니다."))
    }catch(e){setError(errorText(e)||uiText("사진을 옮기지 못했습니다. 선택한 사진은 유지됩니다. 다시 시도하세요."))}finally{operation.current=false;setBusy(false)}
  }
  async function sortFolder(sort:'recent'|'name_numeric'){
    if(operation.current||!folders.some(f=>f.id===folderId))return
    operation.current=true;setBusy(true);setError('')
    try{
      await api<Folder>(`/projects/${projectId}/reference-folders/${folderId}/sort`,{sort},'PUT')
      setOffset(0);setRefresh(n=>n+1)
    }catch(e){setError(errorText((e as Error)))}finally{operation.current=false;setBusy(false)}
  }
  async function importPhotos(files:File[]){
    if(operation.current)return
    operation.current=true;setBusy(true);setError('')
    try{
      if(!window.genesis)throw Error('Genesis 앱에서 사진을 추가하세요.')
      const saved=await window.genesis.importImages(projectId,files)
      if(!saved)return
      onDeleted?.(saved.project);setQuery('');setFolderId('all');setOffset(0);setRefresh(n=>n+1);setNotice(photoImportNotice(saved.paths.length))
    }catch(e){setError(errorText(e))}finally{operation.current=false;setBusy(false)}
  }
  async function select(){
    if(operation.current||!selected.length||(capacity!==null&&selected.length>capacity))return
    operation.current=true;setBusy(true);setError('')
    try{
      const paths:string[]=[];let project:ProjectRecord|null=null
      for(const item of selected){const answer=await api<{path:string;project:ProjectRecord}>(`/projects/${projectId}/references/${item.id}/select`,{});paths.push(answer.path);project=answer.project}
      if(project)onSelect(paths,project);onClose()
    }catch(e){setError(errorText((e as Error)))}finally{operation.current=false;setBusy(false)}
  }
  async function selectAll(){
    if(operation.current||!page?.total)return
    operation.current=true;setBusy(true);setError('')
    const filter=folderId==='all'?'':`&folder_id=${encodeURIComponent(folderId==='unfiled'?'':folderId)}`
    try{
      const answer=await api<{items:Reference[]}>(`/projects/${projectId}/references/selection?q=${encodeURIComponent(query)}${filter}`)
      setSelected(current=>Array.from(new Map([...current,...answer.items].map(item=>[item.id,item] as const)).values()))
    }catch(e){setError(errorText(e)||uiText("전체 선택을 완료하지 못했습니다. 기존 선택은 유지됩니다. 다시 시도하세요."))}finally{operation.current=false;setBusy(false)}
  }
  async function remove(){
    if(operation.current||!pendingDelete)return
    const target=pendingDelete
    operation.current=true;setBusy(true);setError('')
    try{
      const answer=await api<{project:ProjectRecord}>(target.length===1?`/projects/${projectId}/references/${target[0].id}`:`/projects/${projectId}/references/remove`,target.length===1?undefined:{ids:target.map(r=>r.id)},target.length===1?'DELETE':'POST')
      const ids=new Set(target.map(r=>r.id))
      setSelected(current=>current.filter(r=>!ids.has(r.id)))
      setPreview(current=>current&&ids.has(current.id)?null:current)
      onDeleted?.(answer.project)
      setOffset(0);setRefresh(current=>current+1)
      setPendingDelete(null);setNotice(uiText("공용 레퍼런스 목록에서 삭제했습니다."))
    }catch(e){setError(errorText(e)||uiText("레퍼런스를 삭제하지 못했습니다. 선택한 사진은 유지됩니다. 다시 시도하세요."))}finally{operation.current=false;setBusy(false)}
  }
  return <div className="modal-overlay reference-overlay" onKeyDown={e=>{
    if(e.key==='Escape'){e.preventDefault();e.stopPropagation();if(busy)return;if(pendingDelete){setPendingDelete(null);setError('')}else if(preview)setPreview(null);else onClose()}
    if(e.key==='Tab'){
      const scope=pendingDelete?confirmation.current:preview?previewDialog.current:dialog.current
      const nodes=Array.from(scope?.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),select:not(:disabled)')||[]),first=nodes[0],last=nodes.at(-1)
      if(!scope?.contains(document.activeElement)){e.preventDefault();first?.focus()}
      else if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus()}
      else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus()}
      if(pendingDelete||preview)e.stopPropagation()
    }
  }}>
    <section ref={dialog} className="modal reference-modal" role="dialog" aria-modal="true" aria-label={t("공용 레퍼런스 이미지")} aria-hidden={pendingDelete?true:undefined}>
      <header className="reference-header"><div><p className="eyebrow">{t("SHARED REFERENCES")}</p><h2>{t("레퍼런스 이미지")}</h2></div><div className="reference-header-actions"><PhotoImportButton className="secondary" disabled={busy} label={t("사진 추가")} onFiles={importPhotos}><Plus size={15}/>{t("사진 추가")}</PhotoImportButton><div className="reference-add"><button type="button" className="primary" disabled={!selected.length||busy||(capacity!==null&&selected.length>capacity)} onClick={()=>void select()}>{busy?t("처리 중…"):t("선택한 사진 추가")}</button><span className="muted" aria-live="polite">{selected.length}{t("장 선택")}{capacity===null?'':t(" · 입력 최대 {0}장",{0:capacity})}</span></div><button type="button" className="icon-button close" disabled={busy} aria-label={t("레퍼런스 이미지 닫기")} onClick={onClose}><X size={19}/></button></div></header>
      <p className="muted">{page?.sort==='name_numeric'?t("모든 프로젝트에서 함께 사용하는 사진입니다. 파일 이름 번호순으로 표시합니다."):t("모든 프로젝트에서 함께 사용하는 사진입니다. 최근 순으로 표시합니다.")}</p>
      {!!page?.migration_warnings?.length&&<p className="hint" role="status">{t("불러오지 못한 사진이 있습니다. 기존 자료는 삭제하지 않고 보관된 사진만 표시합니다.")}</p>}
      <label className="reference-search"><Search size={16}/><input ref={search} disabled={busy} aria-label={t("레퍼런스 이미지 검색")} value={query} placeholder={t("파일 이름으로 검색")} onChange={e=>{setQuery(e.target.value);setOffset(0)}}/></label>
      <div className="reference-folders"><select aria-label={t("레퍼런스 폴더")} value={folderId} disabled={busy} onChange={e=>{setFolderId(e.target.value);setOffset(0);setEditingFolder(null)}}><option value="all">{t("전체 사진")}</option><option value="unfiled">{t("폴더 없는 사진")}</option>{folders.map(f=><option key={f.id} value={f.id}>{f.name}</option>)}</select><button className="secondary" disabled={busy} onClick={()=>{setEditingFolder('new');setFolderName('')}}><FolderPlus size={15}/>{t("새 폴더")}</button><button className="icon-button" aria-label={t("폴더 이름 변경")} disabled={busy||!folders.some(f=>f.id===folderId)} onClick={()=>{setEditingFolder('rename');setFolderName(folders.find(f=>f.id===folderId)?.name||'')}}><Pencil size={15}/></button></div>
      <div className="reference-folders"><label htmlFor="reference-sort">{t("정렬")}</label><select id="reference-sort" aria-label={t("레퍼런스 정렬")} value={page?.sort||'recent'} disabled={busy||!page||!folders.some(f=>f.id===folderId)} onChange={e=>void sortFolder(e.target.value as 'recent'|'name_numeric')}><option value="recent">{t("최신순")}</option><option value="name_numeric">{t("파일 이름 번호순")}</option></select></div>
      {editingFolder&&<div className="reference-folder-edit"><input aria-label={t("폴더 이름")} maxLength={80} value={folderName} disabled={busy} onChange={e=>setFolderName(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();void saveFolder()}}}/><button className="primary" disabled={busy||!folderName.trim()} onClick={()=>void saveFolder()}>{t("폴더 저장")}</button><button className="secondary" disabled={busy} onClick={()=>setEditingFolder(null)}>{t("취소")}</button></div>}
      <div className="reference-selection-tools"><button className="secondary" disabled={busy||!page?.total} onClick={()=>void selectAll()}>{t("전체 선택")}</button><button className="secondary" disabled={busy||!selected.length} onClick={()=>setSelected([])}>{t("선택 해제")}</button><span aria-live="polite">{t("총 {count}장 선택",{count:selected.length})}</span></div>
      <p className="reference-selection-hint muted">{t("전체 선택은 현재 폴더와 검색 결과의 모든 사진에 적용됩니다.")}</p>
      <div className="reference-folder-move"><select aria-label={t("사진 이동할 폴더")} value={moveTo} disabled={busy} onChange={e=>setMoveTo(e.target.value)}><option value="">{t("폴더 없는 사진")}</option>{folders.map(f=><option key={f.id} value={f.id}>{f.name}</option>)}</select><button className="secondary" disabled={busy||!selected.length} onClick={()=>void movePhotos()}>{t("선택 사진 이동")}</button><button className="secondary reference-bulk-delete" disabled={busy||!selected.length} onClick={()=>{setError('');setPendingDelete([...selected])}}><Trash2 size={14}/>{t("선택 사진 삭제")}</button></div>
      {capacity!==null&&selected.length>capacity&&<p className="reference-capacity-hint" role="status">{t("입력에 추가하려면 {count}장 이하로 선택하세요. 이동·삭제는 그대로 사용할 수 있습니다.",{count:capacity})}</p>}
      <div className="reference-grid">{page?.items.map(item=>{
        const n=selected.findIndex(r=>r.id===item.id)
        return <div className={`reference-tile ${n>=0?'selected':''}`} key={item.id}>
          <button className="reference-choice" disabled={busy} aria-pressed={n>=0} title={item.name} onClick={()=>setSelected(current=>current.some(r=>r.id===item.id)?current.filter(r=>r.id!==item.id):[...current,item])}><img loading="lazy" draggable={false} src={referenceUrl(projectId,item.id)} alt={item.name}/><span>{item.name}</span><i aria-hidden="true" className={n>=0?"checked":"unchecked"}>{n>=0?<><Check size={12}/>{n+1}</>:<span className="reference-empty-check"/>}</i></button>
          <button className="icon-button reference-delete" disabled={busy} aria-label={t("{0} 레퍼런스 삭제",{0:item.name})} title={t("레퍼런스 삭제")} onClick={()=>{setError('');setPendingDelete([item])}}><Trash2 size={14}/></button>
          <button className="icon-button reference-enlarge" disabled={busy} aria-label={t("{0} 크게 보기",{0:item.name})} onClick={()=>setPreview(item)}><ZoomIn size={15}/></button>
        </div>
      })}</div>
      {page?.total===0&&<p className="muted">{query?t("검색한 사진이 없습니다."):t("아직 보관된 사진이 없습니다. 사진 추가로 넣어주세요.")}</p>}
      {!page&&!error&&<p className="muted">{t("사진 목록을 불러오고 있습니다…")}</p>}
      {error&&!pendingDelete&&<p className="inline-error" role="alert">{error}</p>}
      {notice&&<p className="reference-notice" role="status">{notice}</p>}
      <div className="reference-pagination">
        <button className="icon-button" aria-label={t("이전 레퍼런스 페이지")} disabled={!page||offset===0||busy} onClick={()=>setOffset(n=>Math.max(0,n-24))}><ChevronLeft size={17}/></button>
        <span>{page?t("{0}장 · {1} / {2}",{0:page.total,1:Math.floor(offset/24)+1,2:Math.max(1,Math.ceil(page.total/24))}):'…'}</span>
        <button className="icon-button" aria-label={t("다음 레퍼런스 페이지")} disabled={!page||offset+24>=page.total||busy} onClick={()=>setOffset(n=>n+24)}><ChevronRight size={17}/></button>
      </div>
      <footer className="modal-footer"><button className="secondary" disabled={busy} onClick={onClose}>{t("닫기")}</button></footer>
      {preview&&<div ref={previewDialog} className="reference-preview" role="dialog" aria-label={t("레퍼런스 크게 보기")}><button className="icon-button" aria-label={t("큰 사진 닫기")} onClick={()=>setPreview(null)}><X size={20}/></button><img src={referenceUrl(projectId,preview.id,true)} alt={preview.name}/><p>{preview.name}</p></div>}
    </section>
    {pendingDelete&&<div className="reference-delete-overlay"><section ref={confirmation} className="modal reference-delete-dialog" role="alertdialog" aria-modal="true" aria-labelledby="reference-delete-title" aria-describedby="reference-delete-description">
      <h2 id="reference-delete-title">{t("레퍼런스 이미지를 삭제할까요?")}</h2>
      <p className="reference-delete-name">{pendingDelete.length===1?pendingDelete[0].name:t("선택한 사진 {count}장",{count:pendingDelete.length})}</p>{pendingDelete.length>1&&<ul className="reference-delete-names">{pendingDelete.slice(0,5).map(item=><li key={item.id}>{item.name}</li>)}{pendingDelete.length>5&&<li>{t("외 {count}장",{count:pendingDelete.length-5})}</li>}</ul>}
      <p id="reference-delete-description" className="muted">{t("모든 프로젝트의 공용 목록에서 삭제합니다. 원본 사진과 생성 결과, 이미 작업에 연결된 사진은 유지됩니다.")}</p>
      {error&&<p className="inline-error" role="alert">{error}</p>}
      <footer className="modal-footer"><button ref={cancel} className="secondary" disabled={busy} onClick={()=>{setPendingDelete(null);setError('')}}>{t("취소")}</button><button className="primary danger-button" disabled={busy} onClick={()=>void remove()}>{busy?t("삭제 중…"):t("삭제")}</button></footer>
    </section></div>}
  </div>
}
