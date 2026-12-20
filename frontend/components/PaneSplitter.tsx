import { useRef, type PointerEvent } from 'react'

export function PaneSplitter({label,value,min,max,onChange,container,unit='percent'}:{label:string;value:number;min:number;max:number;onChange:(n:number)=>void;container:()=>HTMLElement|null;unit?:'percent'|'pixels'}){
  const moving=useRef(false)
  function move(e:PointerEvent<HTMLDivElement>){
    if(!moving.current)return
    const bounds=container()?.getBoundingClientRect()
    if(!bounds?.width)return
    const offset=e.clientX-bounds.left
    const next=unit==='pixels'?Math.round(offset):offset/bounds.width*100
    onChange(Math.min(max,Math.max(min,next)))
  }
  return <div className="pane-splitter" role="separator" aria-label={label} aria-orientation="vertical" aria-valuenow={Math.round(value)} aria-valuemin={min} aria-valuemax={max} tabIndex={0}
    onPointerDown={e=>{if(e.button!==0)return;e.preventDefault();moving.current=true;e.currentTarget.setPointerCapture(e.pointerId);document.body.classList.add('resizing-panes')}} onPointerMove={move}
    onPointerUp={e=>{moving.current=false;if(e.currentTarget.hasPointerCapture(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId);document.body.classList.remove('resizing-panes')}}
    onPointerCancel={()=>{moving.current=false;document.body.classList.remove('resizing-panes')}} onLostPointerCapture={()=>{moving.current=false;document.body.classList.remove('resizing-panes')}}
    onKeyDown={e=>{const step=unit==='pixels'?12:2;let n=value;if(e.key==='ArrowLeft')n-=step;else if(e.key==='ArrowRight')n+=step;else if(e.key==='Home')n=min;else if(e.key==='End')n=max;else return;e.preventDefault();onChange(Math.min(max,Math.max(min,n)))}}><span/></div>
}
