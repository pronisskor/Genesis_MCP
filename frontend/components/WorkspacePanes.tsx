import { t } from '../lib/i18n'
import { createContext, useContext, useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { PaneSplitter } from './PaneSplitter'

const PaneContext=createContext({share:43,setShare:(_n:number)=>{}})
function saved(name:string,fallback:number,min:number,max:number){try{const n=Number(localStorage.getItem(name));return Number.isFinite(n)&&n>=min&&n<=max?n:fallback}catch{return fallback}}
const sidebarKey='genesis-sidebar-width'
const minSidebarWidth=135,maxSidebarWidth=400

export function SidebarPane({children}:{children:ReactNode}){
  const sidebar=useRef<HTMLElement>(null)
  const [customWidth,setCustomWidth]=useState(()=>saved(sidebarKey,0,minSidebarWidth,maxSidebarWidth))
  const [width,setWidth]=useState(224)

  useEffect(()=>{
    const element=sidebar.current
    if(!element)return
    const measure=()=>setWidth(Math.round(element.getBoundingClientRect().width))
    const observer=new ResizeObserver(measure)
    observer.observe(element)
    measure()
    return ()=>observer.disconnect()
  },[])

  useEffect(()=>{
    if(customWidth)try{localStorage.setItem(sidebarKey,String(customWidth))}catch{}
  },[customWidth])

  return <><aside ref={sidebar} className="sidebar" style={customWidth?{width:customWidth}:undefined}>{children}</aside>
    <PaneSplitter label={t('프로젝트 목록 폭 조절')} value={width} min={minSidebarWidth} max={maxSidebarWidth} unit="pixels"
      onChange={setCustomWidth} container={()=>sidebar.current?.parentElement??null}/></>
}

export interface LayoutControl {apply:(value:{composer_share?:number;agent_boundary?:number})=>void}
export function WorkspacePanes({children,agent,onController,onLayout}:{children:ReactNode;agent:ReactNode;onController?:(value:LayoutControl|null)=>void;onLayout?:(value:{composer_share:number;agent_boundary:number})=>void}){
  const container=useRef<HTMLDivElement>(null)
  const [share,setShare]=useState(()=>saved('genesis-composer-share',43,25,70)),[boundary,setBoundary]=useState(()=>saved('genesis-agent-boundary',72,50,78))
  useEffect(()=>{onController?.({apply:value=>{if(value.composer_share!==undefined)setShare(value.composer_share);if(value.agent_boundary!==undefined)setBoundary(value.agent_boundary)}});return()=>onController?.(null)},[onController])
  useEffect(()=>{onLayout?.({composer_share:share,agent_boundary:boundary})},[share,boundary,onLayout])
  useEffect(()=>{try{localStorage.setItem('genesis-composer-share',String(share));localStorage.setItem('genesis-agent-boundary',String(boundary))}catch{}},[share,boundary])
  const style={'--composer-share':share+'%','--agent-share':(100-boundary)+'%'} as CSSProperties
  return <PaneContext.Provider value={{share,setShare}}><div ref={container} style={style} className={`creation-workspace ${agent?'with-agent':''}`}><div className="generation-area">{children}</div>{agent&&<><PaneSplitter label={t("미리보기와 에이전트 폭 조절")} value={boundary} min={50} max={78} onChange={setBoundary} container={()=>container.current}/>{agent}</>}</div></PaneContext.Provider>
}
export function ComposerSplit({label=t("프롬프트와 미리보기 폭 조절")}:{label?:string}){const {share,setShare}=useContext(PaneContext);const bar=useRef<HTMLDivElement>(null);return <div ref={bar} className="composer-split"><PaneSplitter label={label} value={share} min={25} max={70} onChange={setShare} container={()=>bar.current?.parentElement||null}/></div>}
