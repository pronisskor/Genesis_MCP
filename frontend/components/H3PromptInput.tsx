import {useRef,useState} from 'react'
import {t} from '../lib/i18n'
import './h3-reference-inputs.css'

const minimumHeight=160, maximumHeight=720
const bound=(height:number)=>Math.min(maximumHeight,Math.max(minimumHeight,height))

export function H3PromptInput({id,value,disabled,onChange}:{
  id:string;value:string;disabled:boolean;onChange:(value:string)=>void
}){
  const storageKey='genesis.h3.prompt-height.'+id
  const textarea=useRef<HTMLTextAreaElement>(null)
  const drag=useRef<{y:number;height:number}|null>(null)
  const [height,setHeight]=useState<number>()
  const [savedHeight,setSavedHeight]=useState(()=>{
    const saved=Number(localStorage.getItem(storageKey))
    return Number.isFinite(saved)&&saved>0?bound(saved):undefined
  })

  function save(next:number){
    const adjusted=bound(next)
    setSavedHeight(adjusted)
    setHeight(undefined)
    localStorage.setItem(storageKey,String(adjusted))
  }

  function finish(clientY?:number){
    if(!drag.current)return
    const next=clientY===undefined?textarea.current?.offsetHeight:drag.current.height+clientY-drag.current.y
    drag.current=null
    if(next!==undefined)save(next)
  }

  return <>
    <textarea ref={textarea} id={id} className="prompt-input h3-prompt-input" rows={9}
      style={{height:height??savedHeight}} placeholder={t('장면, 움직임, 카메라와 소리를 자세히 적어주세요.')}
      value={value} disabled={disabled} onChange={event=>onChange(event.currentTarget.value)}/>
    <button type="button" className="h3-prompt-height-handle" aria-controls={id}
      aria-label={t('프롬프트 입력창 높이 조절')} title={t('프롬프트 입력창 높이 조절')}
      onPointerDown={event=>{
        if(event.button!==0||!textarea.current)return
        drag.current={y:event.clientY,height:textarea.current.offsetHeight}
        event.currentTarget.setPointerCapture(event.pointerId)
      }}
      onPointerMove={event=>{if(drag.current)setHeight(bound(drag.current.height+event.clientY-drag.current.y))}}
      onPointerUp={event=>finish(event.clientY)} onLostPointerCapture={()=>finish()}
      onKeyDown={event=>{
        if(!textarea.current||!['ArrowUp','ArrowDown'].includes(event.key))return
        event.preventDefault()
        save(textarea.current.offsetHeight+(event.key==='ArrowDown'?24:-24))
      }}>
      <span/>
    </button>
  </>
}
