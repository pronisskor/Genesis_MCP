import {useEffect,useRef,useState} from 'react'
import {X} from 'lucide-react'
import {t,errorText,useUiMessage} from '../lib/i18n'
import type {ProjectRecord} from '../lib/client'

export function RenameProjectDialog({project,onSave,onClose}:{project:ProjectRecord;onSave:(project:ProjectRecord,name:string)=>Promise<void>;onClose:()=>void}){
  const [name,setName]=useState(project.name),[busy,setBusy]=useState(false),[error,setError]=useUiMessage()
  const saving=useRef(false),input=useRef<HTMLInputElement>(null),dialog=useRef<HTMLFormElement>(null)
  useEffect(()=>{const previous=document.activeElement as HTMLElement;input.current?.focus();input.current?.select();return()=>{if(previous?.isConnected)previous.focus()}},[])
  async function save(){
    if(saving.current)return
    const next=name.trim()
    if(!next||next.length>120){setError(t('프로젝트 이름은 1~120자로 입력하세요.'));return}
    saving.current=true;setBusy(true);setError('')
    try{await onSave(project,next)}catch(e){setError(errorText(e as Error))}finally{saving.current=false;setBusy(false)}
  }
  return <div className="modal-overlay"><form ref={dialog} className="modal small-modal project-rename-dialog" role="dialog" aria-modal="true" aria-labelledby="rename-project-title" onSubmit={e=>{e.preventDefault();void save()}} onKeyDown={e=>{
    if(e.key==='Escape'&&!saving.current){e.preventDefault();onClose()}
    if(e.key==='Tab'){const nodes=Array.from(dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled)')||[]),first=nodes[0],last=nodes.at(-1);if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus()}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus()}}
  }}><button type="button" className="icon-button close" disabled={busy} aria-label={t('이름 변경 닫기')} onClick={onClose}><X size={19}/></button><p className="eyebrow">PROJECT</p><h2 id="rename-project-title">{t('프로젝트 이름 변경')}</h2><label htmlFor="rename-project-name">{t('프로젝트 이름')}</label><input ref={input} id="rename-project-name" value={name} maxLength={120} disabled={busy} onChange={e=>{setName(e.target.value);setError('')}}/>{error&&<p className="error-text" role="alert">{error}</p>}<footer className="modal-footer"><button type="button" className="secondary" disabled={busy} onClick={onClose}>{t('취소')}</button><button type="submit" className="primary" disabled={busy||!name.trim()}>{busy?t('저장 중…'):t('저장')}</button></footer></form></div>
}
