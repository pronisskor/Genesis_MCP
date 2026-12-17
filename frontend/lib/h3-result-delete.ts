import type * as ReactTypes from 'react'

export const H3_RESULT_DELETED='minigene-h3-result-deleted'
export type H3Deleted={projectId:string;resultId:string}
type Props=H3Deleted&{name:string;korean:boolean}
type Services={request:(projectId:string,resultId:string)=>Promise<unknown>;deleted:(value:H3Deleted)=>void;portal:(node:ReactTypes.ReactNode,container:Element)=>ReactTypes.ReactPortal}

export function useH3ResultDeleted(React:typeof ReactTypes,projectId:string,resultId:string){
  const [deleted,setDeleted]=React.useState(false)
  React.useEffect(()=>{const listener=(event:Event)=>{const value=(event as CustomEvent<H3Deleted>).detail;if(value.projectId===projectId&&value.resultId===resultId)setDeleted(true)};window.addEventListener(H3_RESULT_DELETED,listener);return()=>window.removeEventListener(H3_RESULT_DELETED,listener)},[projectId,resultId])
  return deleted
}

function releaseMedia(projectId:string,resultId:string){
  const values:Array<{node:HTMLVideoElement;src:string|null;playing:boolean}>=[]
  for(const card of document.querySelectorAll<HTMLElement>('[data-result-id]')){
    if(card.dataset.resultId!==resultId||card.dataset.resultProject!==projectId)continue
    for(const node of card.querySelectorAll('video')){
      values.push({node,src:node.getAttribute('src'),playing:!node.paused})
      node.pause();node.removeAttribute('src');node.load()
    }
  }
  return ()=>{for(const {node,src,playing}of values){if(!node.isConnected||src===null)continue;node.src=src;node.load();if(playing)void node.play().catch(()=>{})}}
}

// The packaged SDK calls this factory with its existing React instance.
export function createH3ResultDeleteButton(React:typeof ReactTypes,services:Services){
  const h=React.createElement
  return function H3ResultDeleteButton({projectId,resultId,name,korean:ko}:Props){
    const [open,setOpen]=React.useState(false),[busy,setBusy]=React.useState(false),[error,setError]=React.useState('')
    const pending=React.useRef(false),trigger=React.useRef<HTMLButtonElement>(null),cancel=React.useRef<HTMLButtonElement>(null),title=React.useId()
    const close=()=>{if(!pending.current){setOpen(false);trigger.current?.focus()}}
    React.useEffect(()=>{if(open)cancel.current?.focus()},[open])
    async function confirm(){
      if(pending.current)return
      pending.current=true;setBusy(true);setError('')
      const restore=releaseMedia(projectId,resultId)
      try{
        await services.request(projectId,resultId)
        services.deleted({projectId,resultId})
        window.dispatchEvent(new CustomEvent(H3_RESULT_DELETED,{detail:{projectId,resultId}}))
        setOpen(false)
      }catch(error){restore();setError(error instanceof Error?error.message:String(error))}
      finally{pending.current=false;setBusy(false)}
    }
    const label=ko?'영상 삭제':'Delete video'
    return h(React.Fragment,null,h('button',{ref:trigger,type:'button',className:'icon-button h3-result-delete',title:label,'aria-label':label,onPointerDown:(event:ReactTypes.PointerEvent)=>event.stopPropagation(),onClick:(event:ReactTypes.MouseEvent)=>{event.stopPropagation();setError('');setOpen(true)}},h('svg',{width:17,height:17,viewBox:'0 0 24 24',fill:'none',stroke:'currentColor',strokeWidth:1.7,'aria-hidden':true},h('path',{d:'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7'}))),open&&services.portal(
      h('div',{className:'modal-overlay h3-result-delete-overlay',onPointerDown:(event:ReactTypes.PointerEvent)=>event.stopPropagation(),onClick:(event:ReactTypes.MouseEvent)=>event.stopPropagation(),onKeyDown:(event:ReactTypes.KeyboardEvent)=>{
        if(event.key==='Escape'){event.stopPropagation();close()}
        if(event.key==='Tab'){
          const buttons=Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')),first=buttons[0],last=buttons[buttons.length-1]
          if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}
          else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}
        }
      }},h('section',{className:'modal small-modal h3-result-delete-dialog',role:'dialog','aria-modal':true,'aria-labelledby':title,'aria-busy':busy},
        h('h2',{id:title},ko?'이 영상을 삭제할까요?':'Delete this video?'),h('p',{className:'h3-result-delete-name'},name),
        h('p',{className:'muted'},ko?'프로젝트에 저장된 영상 파일을 삭제합니다. 삭제 후 되돌릴 수 없습니다. 별도로 저장한 사본은 유지됩니다.':'The project video file will be permanently deleted. Separately saved copies will be kept.'),
        error&&h('p',{className:'error-text',role:'alert'},error),h('footer',{className:'modal-footer'},
          h('button',{ref:cancel,type:'button',className:'secondary h3-result-delete-cancel',disabled:busy,onClick:close},ko?'취소':'Cancel'),
          h('button',{type:'button',className:'danger h3-result-delete-confirm',disabled:busy,onClick:()=>void confirm()},busy?(ko?'삭제 중…':'Deleting…'):(ko?'확인':'Confirm'))))),document.body))
  }
}
