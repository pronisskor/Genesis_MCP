import {createRoot,type Root} from 'react-dom/client'
import {Music} from './views/Music'
import './music.css'

let workspace:HTMLElement|null=null,host:HTMLElement|null=null,button:HTMLButtonElement|null=null,root:Root|null=null,project='',active=false,musicBusy=false
const inertBefore=new Map<HTMLElement,boolean>()
function updateBusy(value:boolean){musicBusy=value;applyBusy()}
function applyBusy(){
 for(const element of document.querySelectorAll<HTMLElement>('.generation-page,.queue-overlay,.speech-page,.sidebar,.app-header .breadcrumb,.generation-tabs button:not([data-music-tab])')){
  if(musicBusy){if(!inertBefore.has(element))inertBefore.set(element,element.inert);if(!element.inert)element.inert=true}
 }
 if(!musicBusy){for(const [element,value] of inertBefore)if(element.isConnected)element.inert=value;inertBefore.clear()}
 if(button)button.dataset.busy=String(musicBusy)
}
function show(value:boolean){
 active=value
 if(workspace&&workspace.dataset.musicActive!==String(value))workspace.dataset.musicActive=String(value)
 if(host)host.hidden=!value
 if(button){button.classList.toggle('selected',value);button.setAttribute('aria-pressed',String(value))}
 if(root&&project)root.render(<Music key={project} projectId={project} visible={active} onBusy={updateBusy}/>)
}
function reset(){root?.unmount();root=null;host?.remove();button?.remove();host=null;button=null;workspace=null;project='';active=false;updateBusy(false)}
function sync(){
 const next=document.querySelector<HTMLElement>('main.main-workspace[data-music-project]'),id=next?.dataset.musicProject??'',nav=next?.querySelector('.generation-tabs')
 if(!id||!next||!nav){if(root)reset();return}
 if(next!==workspace||id!==project||!host?.isConnected){
  reset();workspace=next;project=id
  button=document.createElement('button');button.type='button';button.dataset.musicTab='';button.innerHTML='<span aria-hidden="true">♫</span> 노래 생성'
  button.addEventListener('click',()=>show(true));nav.append(button)
  nav.addEventListener('click',event=>{if((event.target as HTMLElement).closest('button')!==button)show(false)})
  host=document.createElement('section');host.className='music-root';host.hidden=true;next.append(host);root=createRoot(host);show(false)
 }
 applyBusy()
}
function start(){new MutationObserver(sync).observe(document.documentElement,{subtree:true,childList:true,attributes:true,attributeFilter:['data-music-project']});sync()}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});else start()
