import type {ReactNode} from 'react'
import {Sparkles} from 'lucide-react'
import {t} from '../lib/i18n'

export function GenerateButton({active,draftReady,hasCurrent=false,queueCount=0,onClick,onQueue,label='생성',icon}: {
  active:boolean;draftReady:boolean;hasCurrent?:boolean;queueCount?:number;onClick:()=>void;onQueue?:()=>void;label?:string;icon?:ReactNode
}){
  return <div className="generate-actions">
    <button className="primary generate-button generate-single" disabled={active||!draftReady} onClick={onClick}>
      {icon??<Sparkles size={17}/>} {t(label)}
    </button>
    {queueCount>0&&onQueue&&<button className="secondary generate-button generate-all" disabled={active||(hasCurrent&&!draftReady)} onClick={onQueue}>
      <Sparkles size={17}/>{t('전체 생성 ({count})',{count:queueCount+(hasCurrent?1:0)})}
    </button>}
  </div>
}
