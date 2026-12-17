import {useRef,type ReactNode} from 'react'
import {t} from '../lib/i18n'

export function PhotoImportButton({disabled,className,label,children,onFiles}:{disabled:boolean;className:string;label:string;children:ReactNode;onFiles:(files:File[])=>Promise<void>}){
  const input=useRef<HTMLInputElement>(null),working=useRef(false)
  return <><input className="photo-file-input" ref={input} type="file" hidden multiple disabled={disabled} accept=".png,.jpg,.jpeg,.webp" aria-label={label+' · '+t('파일 선택')} onChange={async event=>{
    const element=event.currentTarget,files=Array.from(element.files??[])
    if(disabled||working.current||!files.length)return
    working.current=true
    try{await onFiles(files)}finally{working.current=false;element.value=''}
  }}/><button type="button" className={className} disabled={disabled} aria-label={label} title={label} onClick={()=>input.current?.click()}>{children}</button></>
}
