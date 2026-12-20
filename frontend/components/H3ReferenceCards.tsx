import {useEffect,useId,useRef,useState,type DragEvent,type KeyboardEvent} from 'react'
import {createPortal} from 'react-dom'
import {ArrowLeft,ArrowRight,Maximize,Minus,Plus,X} from 'lucide-react'
import {inputUrl,type ProjectRecord} from '../lib/client'
import {t,useUiMessage} from '../lib/i18n'
import {createReferenceActionHook,type ReferenceAction} from '../lib/minigene-reference-actions'
import './h3-reference-cards.css'

const useReferenceAction=createReferenceActionHook({useEffect,useRef,useState})
const dragType='application/x-genesis-h3-reference'
const fileActions: ReadonlyArray<[ReferenceAction,string]>=[
  ['reveal','파일 위치 열기'],
  ['copy-image','사진 복사'],
  ['copy-name','파일명 복사'],
  ['copy-path','전체 경로 복사'],
]
const minZoom=25,maxZoom=500,zoomStep=25
const adjustZoom=(value:number)=>Math.min(maxZoom,Math.max(minZoom,value))
const boundary=(event:DragEvent<HTMLElement>,index:number)=>{
  const {left,width}=event.currentTarget.getBoundingClientRect()
  return index+Number(event.clientX>left+width/2)
}

type Preview={path:string;position:number}
type Photo=Preview&{name:string;input:number;url:string}
type Menu=Preview&{x:number;y:number}

function ReferenceViewer({photo,multiple,onNavigate,onClose}:{photo:Photo;multiple:boolean;onNavigate:(amount:number)=>void;onClose:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null)
  const viewport=useRef<HTMLDivElement>(null)
  const [zoom,setZoom]=useState(100)

  useEffect(()=>{
    const element=dialog.current
    element?.showModal()
    return ()=>element?.close()
  },[])

  useEffect(()=>{
    const element=viewport.current
    const wheel=(event:WheelEvent)=>{
      if(!event.deltaY)return
      event.preventDefault()
      setZoom(current=>adjustZoom(current+(event.deltaY<0?zoomStep:-zoomStep)))
    }
    element?.addEventListener('wheel',wheel,{passive:false})
    return ()=>element?.removeEventListener('wheel',wheel)
  },[])

  function navigate(amount:number){
    if(!multiple)return
    setZoom(100)
    viewport.current?.scrollTo(0,0)
    onNavigate(amount)
  }

  return createPortal(<dialog ref={dialog} className="h3-reference-viewer" aria-label={t('레퍼런스 크게 보기')}
    onCancel={event=>{event.preventDefault();onClose()}}
    onClick={event=>{if(event.target===event.currentTarget)onClose()}}
    onKeyDown={event=>{
      if(event.key==='Escape'){event.stopPropagation();return}
      if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return
      event.preventDefault();event.stopPropagation()
      navigate(event.key==='ArrowLeft'?-1:1)
    }}>
    <header>
      <strong>{`<Picture ${photo.position+1}> · ${photo.name}`}</strong>
      <button type="button" className="icon-button" aria-label={t('사진 확대 닫기')} onClick={onClose}><X size={22}/></button>
    </header>
    <div ref={viewport} className="h3-reference-viewport">
      <img src={photo.url} alt={photo.name} draggable={false} style={{width:zoom+'%',height:zoom+'%'}}/>
    </div>
    <footer>
      <button type="button" className="secondary" disabled={!multiple} onClick={()=>navigate(-1)}><ArrowLeft size={16}/>{t('이전 사진')}</button>
      <div>
        <button type="button" className="icon-button" aria-label={t('사진 축소')} disabled={zoom===minZoom} onClick={()=>setZoom(adjustZoom(zoom-zoomStep))}><Minus size={18}/></button>
        <button type="button" className="text-button" title={t('화면에 맞춤')} onClick={()=>setZoom(100)}><Maximize size={16}/>{zoom}%</button>
        <button type="button" className="icon-button" aria-label={t('사진 확대')} disabled={zoom===maxZoom} onClick={()=>setZoom(adjustZoom(zoom+zoomStep))}><Plus size={18}/></button>
      </div>
      <button type="button" className="secondary" disabled={!multiple} onClick={()=>navigate(1)}>{t('다음 사진')}<ArrowRight size={16}/></button>
    </footer>
  </dialog>,document.body)
}

export function H3ReferenceCards({paths,project,disabled,onChange}:{paths:string[];project:ProjectRecord;disabled:boolean;onChange:(paths:string[])=>void}){
  const group=useId()
  const dragFrom=useRef<number|null>(null)
  const afterDrag=useRef(0)
  const menuElement=useRef<HTMLDivElement>(null)
  const menuTrigger=useRef<HTMLElement|null>(null)
  const [dropAt,setDropAt]=useState<number|null>(null)
  const [preview,setPreview]=useState<Preview|null>(null)
  const [menu,setMenu]=useState<Menu|null>(null)
  const [error,setError]=useUiMessage()
  const action=useReferenceAction(project.id,setError)

  const photos=paths.map((path,position)=>{
    const input=project.inputs.indexOf(path)
    return {path,position,input,name:project.input_metadata?.[path]?.name||path.split(/[\\/]/).pop()||'',
      url:input>=0?inputUrl(project.id,input):''}
  })
  const viewable=photos.filter(photo=>photo.input>=0)
  const current=viewable.findIndex(photo=>photo.position===preview?.position&&photo.path===preview.path)
  const selected=photos[menu?.position??-1]
  const openMenu=menu&&selected?.path===menu.path

  useEffect(()=>{
    if(!openMenu)return
    const element=menuElement.current
    const first=element?.querySelector<HTMLButtonElement>('button:not(:disabled)')??element
    first?.focus({preventScroll:true})
    const dismiss=(event:Event)=>{if(!element?.contains(event.target as Node))setMenu(null)}
    const resize=()=>setMenu(null)
    document.addEventListener('pointerdown',dismiss)
    window.addEventListener('wheel',dismiss,true)
    window.addEventListener('resize',resize)
    return ()=>{
      document.removeEventListener('pointerdown',dismiss)
      window.removeEventListener('wheel',dismiss,true)
      window.removeEventListener('resize',resize)
    }
  },[menu,openMenu])

  function showMenu(photo:Photo,x:number,y:number,trigger:HTMLElement|null){
    menuTrigger.current=trigger
    setMenu({path:photo.path,position:photo.position,x:Math.max(8,Math.min(x,window.innerWidth-232)),y:Math.max(8,Math.min(y,window.innerHeight-224))})
  }

  function closeMenu(restoreFocus=false){
    setMenu(null)
    if(restoreFocus)menuTrigger.current?.focus({preventScroll:true})
  }

  function menuKey(event:KeyboardEvent<HTMLDivElement>){
    if(!['Escape','ArrowDown','ArrowUp','Home','End','Tab'].includes(event.key))return
    event.stopPropagation()
    if(event.key==='Tab'){closeMenu(true);return}
    event.preventDefault()
    if(event.key==='Escape'){closeMenu(true);return}
    const buttons=Array.from(menuElement.current?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')||[])
    const index=buttons.indexOf(document.activeElement as HTMLButtonElement)
    const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(event.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length
    buttons[next]?.focus()
  }

  function reorder(from:number,to:number){
    if(disabled||to<0||to>=paths.length||from===to)return
    const reordered=[...paths]
    const [photo]=reordered.splice(from,1)
    reordered.splice(to,0,photo)
    onChange(reordered)
  }

  function finishDrag(){
    dragFrom.current=null
    setDropAt(null)
    afterDrag.current=performance.now()+250
  }

  function remove(index:number){
    if(disabled)return
    onChange(paths.filter((_,position)=>position!==index))
  }

  return <>
    <div className="video-reference-cards h3-reference-cards">{photos.map(photo=>{
      const {path,position,input,name,url}=photo
      const classes=['video-reference-card',dropAt===position?'drop-before':'',dropAt===paths.length&&position===paths.length-1?'drop-after':'']
      return <article className={classes.join(' ')} key={position+':'+path} data-reference-index={position} draggable={!disabled}
        onContextMenu={event=>{
          event.preventDefault();event.stopPropagation()
          showMenu(photo,event.clientX,event.clientY,event.currentTarget.querySelector('button:not(:disabled)'))
        }}
        onDragStart={event=>{
          if(disabled||(event.target instanceof Element&&event.target.closest('[data-no-drag]'))){event.preventDefault();return}
          dragFrom.current=position
          closeMenu()
          event.dataTransfer.setData(dragType,group)
          event.dataTransfer.effectAllowed='move'
        }}
        onDragOver={event=>{
          if(disabled||dragFrom.current===null||!event.dataTransfer.types.includes(dragType))return
          event.preventDefault();event.stopPropagation()
          event.dataTransfer.dropEffect='move'
          setDropAt(boundary(event,position))
        }}
        onDrop={event=>{
          if(!event.dataTransfer.types.includes(dragType))return
          event.preventDefault();event.stopPropagation()
          const from=dragFrom.current,to=boundary(event,position)
          finishDrag()
          if(from!==null&&event.dataTransfer.getData(dragType)===group)reorder(from,to-(to>from?1:0))
        }}
        onDragEnd={finishDrag}>
        <div className="reference-card-image">
          <button type="button" className="reference-preview-trigger" aria-label={t('레퍼런스 {0} 크게 보기',{0:position+1})} disabled={input<0}
            onClick={()=>{if(performance.now()>afterDrag.current){closeMenu();setPreview(photo)}}}
            onKeyDown={event=>{
              if(event.key!=='ContextMenu'&&!(event.shiftKey&&event.key==='F10'))return
              event.preventDefault()
              const bounds=event.currentTarget.getBoundingClientRect()
              showMenu(photo,bounds.left,bounds.bottom,event.currentTarget)
            }}>
            {input>=0?<img draggable={false} src={url} alt={name}/>:<span>{t('사진 확인 필요')}</span>}
          </button>
          <button type="button" data-no-drag className="remove-image" aria-label={t('레퍼런스 {0} 제거',{0:position+1})} disabled={disabled} onClick={()=>remove(position)}><X size={13}/></button>
        </div>
        <strong>{`<Picture ${position+1}>`}</strong>
        <small title={name}>{name}</small>
        <div data-no-drag>
          <button type="button" className="icon-button" aria-label={t('레퍼런스 {0} 앞으로',{0:position+1})} disabled={disabled||position===0} onClick={()=>reorder(position,position-1)}><ArrowLeft size={13}/></button>
          <button type="button" className="icon-button" aria-label={t('레퍼런스 {0} 뒤로',{0:position+1})} disabled={disabled||position===paths.length-1} onClick={()=>reorder(position,position+1)}><ArrowRight size={13}/></button>
        </div>
      </article>
    })}</div>
    {action.pending&&<p className="hint h3-reference-action-status" role="status">{t('사진 메뉴 처리 중…')}</p>}
    {error&&<p className="photo-drop-error" role="alert">{error}</p>}
    {action.canRetry&&<button type="button" className="text-button h3-reference-action-retry" onClick={()=>void action.retry()}>{t('다시 시도')}</button>}
    {openMenu&&createPortal(<div ref={menuElement} className="h3-reference-menu" role="menu" tabIndex={-1} aria-label={t('레퍼런스 사진 메뉴')}
      style={{left:menu.x,top:menu.y}} onContextMenu={event=>event.preventDefault()} onKeyDown={menuKey}>
      {fileActions.map(([key,label])=><button type="button" key={key} role="menuitem" disabled={action.pending||selected.input<0}
        onClick={()=>{closeMenu(true);void action.run(selected.input,key)}}>{t(label)}</button>)}
      <button type="button" role="menuitem" className="danger-text" disabled={disabled} onClick={()=>{closeMenu();remove(selected.position)}}>{t('목록에서 빼기')}</button>
    </div>,document.body)}
    {current>=0&&<ReferenceViewer photo={viewable[current]} multiple={viewable.length>1}
      onNavigate={amount=>setPreview(viewable[(current+amount+viewable.length)%viewable.length])}
      onClose={()=>setPreview(null)}/>}
  </>
}
