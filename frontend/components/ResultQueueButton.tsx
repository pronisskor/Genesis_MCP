import {useEffect,useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import {ListPlus} from 'lucide-react'
import {api} from '../lib/client'
import {errorText,getLanguage,useUiMessage} from '../lib/i18n'

export function ResultQueueButton({projectId,resultId,name}:{projectId:string;resultId:string;name:string}){
  const [open,setOpen]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useUiMessage()
  const pending=useRef(false),trigger=useRef<HTMLButtonElement>(null),cancel=useRef<HTMLButtonElement>(null)
  const en=getLanguage()==='en'
  function close(){if(pending.current)return;setOpen(false);trigger.current?.focus()}
  useEffect(()=>{if(open)cancel.current?.focus()},[open])
  async function add(){
    if(pending.current)return
    pending.current=true;setBusy(true);setError('')
    try{
      await api(`/projects/${projectId}/minigene/results/${resultId}/queue`,{})
      window.dispatchEvent(new CustomEvent('minigene-queue-updated',{detail:{projectId}}))
      setOpen(false);trigger.current?.focus()
    }catch(error){setError(error instanceof Error?error.message:errorText(error))}
    finally{pending.current=false;setBusy(false)}
  }
  return <><button ref={trigger} type="button" className="text-button result-queue-button" onClick={()=>{setError('');setOpen(true)}}><ListPlus size={13}/>{en?'Add to queue':'목록에 추가'}</button>{open&&createPortal(
    <div className="modal-overlay" onKeyDown={event=>{
      if(event.key==='Escape'){event.stopPropagation();close()}
      if(event.key==='Tab'){
        const buttons=Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'))
        const first=buttons[0],last=buttons[buttons.length-1]
        if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}
        else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}
      }
    }}><section className="modal small-modal result-queue-dialog" role="dialog" aria-modal="true" aria-labelledby="result-queue-title" aria-busy={busy}>
      <h2 id="result-queue-title">{en?'Add to the generation queue?':'생성대기 목록에 추가할까요?'}</h2>
      <p className="result-queue-name">{name}</p>
      <p className="muted">{en?'Start later with Generate all or Generate in order.':'나중에 ‘전체 생성’ 또는 ‘순서대로 생성’을 누르면 생성합니다.'}</p>
      {error&&<p className="error-text" role="alert">{error}</p>}
      <footer className="modal-footer"><button ref={cancel} type="button" className="secondary result-queue-cancel" disabled={busy} onClick={close}>{en?'Cancel':'취소'}</button><button type="button" className="primary result-queue-confirm" disabled={busy} onClick={()=>void add()}>{busy?(en?'Adding…':'추가 중…'):(en?'Confirm':'확인')}</button></footer>
    </section></div>,document.body)}</>
}
