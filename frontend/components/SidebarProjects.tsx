import { t } from '../lib/i18n'
import { useEffect,useRef,useState } from 'react'
import { createPortal } from 'react-dom'
import { MoreHorizontal,Trash2,Pencil } from 'lucide-react'
import type { ProjectRecord } from '../lib/client'

export function SidebarProjects({projects,activeId,disabled,onOpen,onDelete,onRename}:{projects:ProjectRecord[];activeId?:string;disabled:boolean;onOpen:(project:ProjectRecord)=>void;onDelete:(project:ProjectRecord)=>void;onRename:(project:ProjectRecord)=>void}){
  const [opened,setOpened]=useState<string|null>(null),[position,setPosition]=useState({left:0,top:0})
  const triggers=useRef(new Map<string,HTMLButtonElement>()),menu=useRef<HTMLDivElement>(null)
  const selected=projects.find(p=>p.id===opened)
  function close(restore=false){if(restore&&opened)triggers.current.get(opened)?.focus();setOpened(null)}
  function toggle(id:string){
    if(opened===id){close();return}
    const rect=triggers.current.get(id)?.getBoundingClientRect();if(!rect)return
    setPosition({left:Math.max(8,rect.right-170),top:Math.max(8,Math.min(rect.bottom+5,window.innerHeight-105))})
    setOpened(id)
  }
  useEffect(()=>{
    if(!opened)return
    menu.current?.querySelector<HTMLButtonElement>('button')?.focus()
    const outside=(e:PointerEvent)=>{if(!menu.current?.contains(e.target as Node)&&!triggers.current.get(opened)?.contains(e.target as Node))setOpened(null)}
    const scroll=(e:Event)=>{if(!menu.current?.contains(e.target as Node))setOpened(null)}
    const escape=(e:KeyboardEvent)=>{if(e.key==='Escape'){e.preventDefault();triggers.current.get(opened)?.focus();setOpened(null)}}
    const resize=()=>setOpened(null)
    document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape);document.addEventListener('scroll',scroll,true);window.addEventListener('resize',resize)
    return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape);document.removeEventListener('scroll',scroll,true);window.removeEventListener('resize',resize)}
  },[opened])
  useEffect(()=>{if(disabled)setOpened(null)},[disabled])
  return <><div className="sidebar-projects">{projects.map(p=><div className={`sidebar-project-row ${activeId===p.id?'current':''}`} key={p.id}>
    <button disabled={disabled} className="sidebar-project-open" title={p.name} onClick={()=>{close();onOpen(p)}}><span className="project-dot"/><span className="sidebar-project-name">{p.name}</span></button>
    <button disabled={disabled} className="sidebar-project-menu-trigger" ref={el=>{if(el)triggers.current.set(p.id,el);else triggers.current.delete(p.id)}} aria-label={t("{0} 프로젝트 메뉴",{0:p.name})} title={t("프로젝트 메뉴")} aria-haspopup="menu" aria-expanded={opened===p.id} aria-controls={opened===p.id?'sidebar-project-menu':undefined} onClick={()=>toggle(p.id)} onKeyDown={e=>{if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();toggle(p.id)}}}><MoreHorizontal size={16}/></button>
  </div>)}</div>{selected&&!disabled&&createPortal(<div ref={menu} id="sidebar-project-menu" className="sidebar-project-menu" role="menu" aria-label={t("{0} 프로젝트 메뉴",{0:selected.name})} style={position} onKeyDown={e=>{if(e.key==='Tab')close(true);else if(['ArrowDown','ArrowUp','Home','End'].includes(e.key)){e.preventDefault();const nodes=Array.from(menu.current?.querySelectorAll<HTMLButtonElement>('button')||[]),index=nodes.indexOf(document.activeElement as HTMLButtonElement);nodes[e.key==='Home'?0:e.key==='End'?nodes.length-1:(index+(e.key==='ArrowDown'?1:-1)+nodes.length)%nodes.length]?.focus()}}}>
    <button role="menuitem" onClick={()=>{close(true);onRename(selected)}}><Pencil size={14}/>{t('프로젝트 이름 변경')}</button>
    <button className="danger-button" role="menuitem" onClick={()=>{close();onDelete(selected)}}><Trash2 size={14}/>{t("프로젝트 삭제")}</button>
  </div>,document.body)}</>
}
