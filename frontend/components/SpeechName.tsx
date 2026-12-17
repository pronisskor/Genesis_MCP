import {useEffect, useRef, useState} from 'react'
import {Check, Pencil, X} from 'lucide-react'
import {errorText, useUiMessage} from '../lib/i18n'
import {ApiRequestError} from '../lib/request-status'

export function SpeechName({name, label, english, disabled, onSave}: {
  name:string; label:string; english:boolean; disabled:boolean; onSave:(name:string)=>Promise<void>
}) {
  const [editing,setEditing]=useState(false), [value,setValue]=useState('')
  const [error,setError]=useUiMessage()
  const [saving,setSaving]=useState(false)
  const pending=useRef(false)
  const input=useRef<HTMLInputElement>(null)
  useEffect(()=>{if(editing)input.current?.select()},[editing])
  const cancel=()=>{if(!pending.current){setEditing(false);setError('')}}
  async function save() {
    if(pending.current || disabled || !value.trim())return
    pending.current=true;setSaving(true);setError('')
    try {await onSave(value.trim());setEditing(false)}
    catch(e) {setError(e instanceof ApiRequestError ? e.message : errorText(e))}
    finally {pending.current=false;setSaving(false)}
  }
  if(!editing)return <span className="speech-name">
    <span className="speech-name-label" title={name}>{name}</span>
    <button type="button" className="icon-button" disabled={disabled} title={english?'Rename':'이름 변경'} aria-label={`${label} ${english?'rename':'변경'}`} onClick={event=>{
      event.stopPropagation();setValue(name.slice(0,80));setEditing(true);setError('')
    }}><Pencil size={14}/></button>
  </span>
  return <span className="speech-name speech-name-edit" onClick={event=>event.stopPropagation()} onKeyDown={event=>{
    event.stopPropagation()
    if(event.key==='Escape'){event.preventDefault();cancel()}
    if(event.key==='Enter' && !event.nativeEvent.isComposing){event.preventDefault();void save()}
  }}>
    <input autoFocus ref={input} aria-label={label} maxLength={80} value={value} disabled={saving || disabled} onChange={event=>setValue(event.target.value)}/>
    <button type="button" className="icon-button" disabled={saving || disabled || !value.trim()} aria-label={`${label} ${english?'save':'저장'}`} title={english?'Save':'저장'} onClick={()=>void save()}><Check size={15}/></button>
    <button type="button" className="icon-button" disabled={saving} aria-label={`${label} ${english?'cancel':'취소'}`} title={english?'Cancel':'취소'} onClick={cancel}><X size={15}/></button>
    {error && <small className="speech-name-error" role="alert">{error}</small>}
  </span>
}
