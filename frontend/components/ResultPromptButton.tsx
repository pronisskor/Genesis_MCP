import {useState} from 'react'
import {FileText} from 'lucide-react'
import {getLanguage} from '../lib/i18n'
import '../result-prompt.css'

export function ResultPromptButton({projectId,resultId}:{projectId:string;resultId:string}){
  const [opening,setOpening]=useState(false),[error,setError]=useState('')
  const en=getLanguage()==='en'
  async function open(){
    if(opening)return
    setOpening(true);setError('')
    try{
      if(!window.genesis?.showResultPrompt)throw Error(en?'Open this feature in the Genesis desktop app.':'Genesis 앱에서 프롬프트를 확인하세요.')
      await window.genesis.showResultPrompt(projectId,resultId,getLanguage(),document.documentElement.dataset.theme==='dark'?'dark':'light')
    }catch{setError(en?'Could not open the saved prompt. Try again.':'프롬프트를 열지 못했습니다. 다시 시도하세요.')}
    finally{setOpening(false)}
  }
  return <><button type="button" className="text-button result-prompt-button" disabled={opening} onClick={()=>void open()}><FileText size={13}/>{opening?(en?'Opening…':'불러오는 중…'):(en?'View prompt':'프롬프트 보기')}</button>{error&&<span className="result-prompt-error" role="alert">{error}</span>}</>
}
