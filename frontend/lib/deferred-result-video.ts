import type * as ReactTypes from 'react'
import type {ResultRecord} from './client'
import {requestResultThumbnail} from './result-thumbnail'
import {getProjectNavigator} from './h3-project-navigation'
export {getProjectNavigator} from './h3-project-navigation'

// The SDK patch calls these factories with its own React instance.
export function savedResultDimensions(result:ResultRecord):[number,number]|null {
  if(result.metadata?.model_id!=='minimax-h3')return null
  const values=[result.metadata,result.metadata?.media_validation] as Array<Record<string,unknown>|undefined>
  for(const value of values){
    const width=value?.width,height=value?.height
    if(typeof width==='number'&&Number.isInteger(width)&&width>0&&typeof height==='number'&&Number.isInteger(height)&&height>0)return [width,height]
  }
  return null
}

type VideoProps=ReactTypes.VideoHTMLAttributes<HTMLVideoElement>&{selected:boolean;playLabel:string}
export function createDeferredResultVideo(React:typeof ReactTypes){
  function Thumbnail({source}:{source:string}){
    const image=React.useRef<HTMLDivElement>(null)
    const [url,setUrl]=React.useState<string>()
    React.useEffect(()=>{
      const node=image.current
      if(!node)return
      setUrl(undefined)
      let dispose:(()=>void)|undefined,objectUrl:string|undefined,live=true
      const start=()=>{
        if(dispose)return
        dispose=requestResultThumbnail(source,blob=>{
          if(!live)return
          objectUrl=URL.createObjectURL(blob);setUrl(objectUrl)
        })
      }
      let observer:IntersectionObserver|undefined
      if(typeof IntersectionObserver==='undefined')start()
      else{
        observer=new IntersectionObserver(entries=>{
          if(entries.some(entry=>entry.isIntersecting)){observer?.disconnect();start()}
        },{rootMargin:'120px'})
        observer.observe(node)
      }
      return()=>{live=false;observer?.disconnect();dispose?.();if(objectUrl)URL.revokeObjectURL(objectUrl)}
    },[source])
    return React.createElement('div',{ref:image,className:'mg-result-poster'},url&&React.createElement('img',{src:url,alt:'',decoding:'async',onError:()=>setUrl(undefined)}))
  }
  return React.forwardRef<HTMLVideoElement,VideoProps>(function DeferredResultVideo({src,selected,playLabel,poster,onPlay,...props},ref){
    const [active,setActive]=React.useState(false)
    const [scale,setScale]=React.useState(1),[box,setBox]=React.useState({width:0,height:0})
    const frame=React.useRef<HTMLDivElement>(null)
    const enabled=active||selected
    const korean=playLabel==='영상 재생'
    React.useEffect(()=>{
      if(scale!==2)return
      const outside=(event:PointerEvent)=>{if(!frame.current?.contains(event.target as Node))setScale(1)}
      const key=(event:KeyboardEvent)=>{if(event.key==='Escape')setScale(1)}
      const reset=()=>setScale(1)
      document.addEventListener('pointerdown',outside,true);document.addEventListener('keydown',key)
      window.addEventListener('minigene:h3-view-reset',reset)
      return()=>{document.removeEventListener('pointerdown',outside,true);document.removeEventListener('keydown',key);window.removeEventListener('minigene:h3-view-reset',reset)}
    },[scale])
    function zoom(value:number){
      if(value===2&&scale!==2){const rect=frame.current?.getBoundingClientRect();if(rect)setBox({width:rect.width,height:rect.height});window.dispatchEvent(new Event('minigene:h3-view-reset'))}
      setScale(value)
    }
    const style=scale===2?{'--mg-view-width':`${box.width*2}px`,'--mg-view-height':`${box.height*2}px`}:undefined
    return React.createElement('div',{className:'mg-result-viewport',style:scale===2?{height:box.height}:undefined},React.createElement('div',{ref:frame,className:'mg-result-video','data-loaded':enabled,'data-scale':scale,style:style as ReactTypes.CSSProperties},
      React.createElement('video',{...props,ref,src:enabled?src:undefined,controls:enabled,preload:enabled?'metadata':'none',autoPlay:active,
        onPlay:(event:ReactTypes.SyntheticEvent<HTMLVideoElement>)=>{setActive(true);onPlay?.(event)}}),
      !enabled&&poster&&React.createElement(Thumbnail,{source:poster}),
      React.createElement('div',{className:'mg-result-scale','aria-label':korean?'영상 보기 크기':'Video display size',onPointerDown:(event:ReactTypes.PointerEvent)=>event.stopPropagation()},
        ...[1,2].map(value=>React.createElement('button',{key:value,type:'button','aria-pressed':scale===value,title:korean?`보기 크기 ×${value}`:`View size ×${value}`,
          onClick:(event:ReactTypes.MouseEvent)=>{event.stopPropagation();zoom(value)}},`×${value}`))),
      !enabled&&React.createElement('button',{type:'button',className:'mg-result-play','aria-label':playLabel,
        onPointerDown:(event:ReactTypes.PointerEvent)=>event.stopPropagation(),
        onClick:(event:ReactTypes.MouseEvent)=>{event.stopPropagation();setActive(true)}},React.createElement('span',{'aria-hidden':true},'▶'),playLabel)))
  })
}

type GalleryProps={items:ResultRecord[];projectId?:string;selectedId?:string;render:(item:ResultRecord)=>ReactTypes.ReactNode;moreLabel:string}
export function createPagedResultGallery(React:typeof ReactTypes){
  return function PagedResultGallery({items,projectId,selectedId,render,moreLabel}:GalleryProps){
    const [count,setCount]=React.useState(()=>Math.max(24,projectId?getProjectNavigator().get(projectId)?.results.length??0:0))
    const [busy,setBusy]=React.useState(false),[failed,setFailed]=React.useState(false)
    const gallery=React.useRef<HTMLDivElement>(null)
    const sentinel=React.useRef<HTMLButtonElement>(null)
    const navigator=getProjectNavigator(),total=projectId?navigator.get(projectId)?.h3_results_total:undefined
    const paged=items.every(item=>item.media_type.startsWith('video/')&&item.metadata?.model_id==='minimax-h3')
    const selectedIndex=selectedId?items.findIndex(item=>item.id===selectedId):-1
    const visible=paged?Math.max(count,selectedIndex+1):items.length
    const hasMore=paged&&(visible<items.length||(total??items.length)>items.length)
    async function more(){if(busy)return;setBusy(true);setFailed(false);try{if(projectId&&visible>=items.length)await navigator.more(projectId);setCount(value=>Math.max(value,visible)+24)}catch{setFailed(true)}finally{setBusy(false)}}
    React.useLayoutEffect(()=>{const panel=gallery.current?.closest('.results-panel');if(!panel||!projectId)return;panel.scrollTop=navigator.scroll(projectId);const save=()=>navigator.scroll(projectId,panel.scrollTop);panel.addEventListener('scroll',save);return()=>{save();panel.removeEventListener('scroll',save)}},[projectId])
    React.useEffect(()=>{
      const node=sentinel.current
      if(!hasMore||!node||busy||failed||typeof IntersectionObserver==='undefined')return
      const observer=new IntersectionObserver(entries=>{if(entries.some(entry=>entry.isIntersecting)){observer.disconnect();void more()}},{rootMargin:'120px'})
      observer.observe(node)
      return ()=>observer.disconnect()
    },[hasMore,visible,items.length,busy,failed])
    return React.createElement('div',{ref:gallery,className:'result-gallery'},items.slice(0,visible).map(render),
      hasMore&&React.createElement('button',{ref:sentinel,type:'button',className:'mg-result-more',disabled:busy,onClick:()=>void more()},failed?`${moreLabel} ↻`:moreLabel))
  }
}
