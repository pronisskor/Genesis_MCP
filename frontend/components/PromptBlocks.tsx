import { t, uiText, useUiMessage } from '../lib/i18n'
import { useState } from 'react'
import { Copy,Check } from 'lucide-react'
import type { ChatView } from '../lib/client'

type Message=ChatView['conversation']['messages'][number]
export function PromptBlocks({message}:{message:Message}){
  const [copied,setCopied]=useState<string|null>(null),[error,setError]=useUiMessage(),[copying,setCopying]=useState(false)
  async function copy(text:string,key:string){
    setCopied(null);setError('');setCopying(true)
    try{
      if(window.genesis)await window.genesis.copyPrompt(text)
      else await navigator.clipboard.writeText(text)
      setCopied(key)
    }catch{setError(uiText("복사하지 못했습니다. 프롬프트를 선택해 직접 복사해 주세요."))}
    finally{setCopying(false)}
  }
  const copiedIndex=copied===null?null:Number(copied.split(':')[0])+1
  const copiedLabel=copied===null?'':t(copied.endsWith(':negative')?'부정 프롬프트 {index} 복사됨':'프롬프트 {index} 복사됨',{index:copiedIndex})
  return <>{message.prompt_blocks?.map((block,index)=>{
    const target=message.generation_targets?.find(t=>t.kind===block.kind)
    const label=`${block.kind==='image'?'Image':'Video'}${target?` ${target.model_label}`:''}`
    const cards=[{text:block.text,negative:false},...(block.negative_prompt?[{text:block.negative_prompt,negative:true}]:[])]
    return cards.map(card=>{
      const copyLabel=t("{0}프롬프트 {1}",{0:card.negative?t("부정 "):'',1:index+1}),key=`${index}:${card.negative?'negative':'positive'}`
      return <section className="prompt-block" key={key} aria-label={`${label} ${copyLabel}`}>
        <header><div><small title={target?.model_id}>{label}{block.kind==='video'?` · ${card.negative?t("부정"):t("긍정")}`:''}</small><strong>{block.title||t("프롬프트 {0}",{0:index+1})}</strong></div><button type="button" disabled={copying} aria-label={t("{0} 복사",{0:copyLabel})} onClick={()=>void copy(card.text,key)}>{copied===key?<Check size={13}/>:<Copy size={13}/>}<span>{copied===key?t("복사됨"):t("복사")}</span></button></header>
        <p className="prompt-text">{card.text}</p>
      </section>
    })
  })}{copied!==null&&<span className="prompt-copy-status" role="status">{copiedLabel}</span>}{error&&<p className="prompt-copy-error" role="alert">{error}</p>}</>
}
