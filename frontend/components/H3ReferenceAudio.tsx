import {useEffect,useRef,useState} from 'react'
import {ArrowLeft,ArrowRight,Plus,X} from 'lucide-react'
import {api,type VideoRequest} from '../lib/client'
import {errorText,t,useUiMessage} from '../lib/i18n'
import './h3-reference-inputs.css'

interface AudioDetails {id:string;name:string;seconds:number}
const formats=['.wav','.mp3','.m4a','.flac']
const isAudio=(file:File)=>formats.some(extension=>file.name.toLowerCase().endsWith(extension))
const limitSeconds=15
const noAudio:string[]=[]

export function H3ReferenceAudio({value,limit,disabled,onChange}:{
  value:VideoRequest;limit:number;disabled:boolean;onChange:(value:VideoRequest)=>void
}){
  const ids=value.h3_audio_reference_ids??noAudio
  const route='/projects/'+encodeURIComponent(value.project_id)+'/h3/audio-references'
  const latest=useRef({value,onChange})
  latest.current={value,onChange}
  const input=useRef<HTMLInputElement>(null)
  const section=useRef<HTMLElement>(null)
  const inFlight=useRef<AbortController|null>(null)
  const [known,setKnown]=useState<Record<string,AudioDetails|null>>({})
  const [busy,setBusy]=useState(false)
  const [error,setError]=useUiMessage()
  const total=ids.reduce((sum,id)=>sum+(known[id]?.seconds??0),0)
  const blocked=disabled||busy||ids.length>=limit||ids.some(id=>!known[id])||total>limitSeconds-2

  useEffect(()=>{
    const missing=ids.filter(id=>known[id]===undefined)
    if(!missing.length)return
    const controller=new AbortController()
    void Promise.all(missing.map(async id=>{
      try{return [id,await api<AudioDetails>(route+'/'+encodeURIComponent(id),undefined,undefined,controller.signal)] as const}
      catch{return [id,null] as const}
    })).then(found=>{
      if(!controller.signal.aborted)setKnown(current=>({...current,...Object.fromEntries(found)}))
    })
    return ()=>controller.abort()
  },[ids,known,route])
  useEffect(()=>()=>inFlight.current?.abort(),[])

  function update(next:string[]){
    const current=latest.current
    current.onChange({...current.value,h3_audio_reference_ids:next})
  }

  async function add(files:File[]){
    if(blocked||inFlight.current||!files.length)return
    if(files.some(file=>!isAudio(file)||file.size>16*1024*1024)){
      setError('16MB 이하의 WAV, MP3, M4A 또는 FLAC 음성을 선택하세요.')
      return
    }
    const controller=new AbortController()
    inFlight.current=controller
    setBusy(true)
    setError('')
    const next=[...ids], added:Record<string,AudioDetails>={}
    let seconds=total
    try{
      for(const file of files.slice(0,limit-ids.length)){
        if(seconds>limitSeconds-2){setError('참조 음성의 전체 길이는 15초 이하여야 합니다.');break}
        const details=await api<AudioDetails>(route+'?'+new URLSearchParams({name:file.name}),file,'POST',controller.signal)
        if(seconds+details.seconds>limitSeconds){setError('참조 음성의 전체 길이는 15초 이하여야 합니다.');break}
        next.push(details.id)
        added[details.id]=details
        seconds+=details.seconds
      }
    }catch(error){if(!controller.signal.aborted)setError(errorText(error))}
    finally{
      inFlight.current=null
      if(!controller.signal.aborted){
        setBusy(false)
        const current=latest.current.value
        if(next.length!==ids.length&&current.project_id===value.project_id&&current.model_id===value.model_id
          &&JSON.stringify(current.h3_audio_reference_ids??noAudio)===JSON.stringify(ids)){
          setKnown(current=>({...current,...added}))
          update(next)
        }
      }
    }
  }

  useEffect(()=>{
    const composer=section.current?.closest('.composer')
    if(!composer)return
    function allow(event:Event){
      const {dataTransfer}=event as DragEvent
      if(Array.from(dataTransfer?.items??[]).some(item=>item.kind==='file'&&item.type.startsWith('audio/')))event.preventDefault()
    }
    function attach(event:Event){
      const transfer=(event as DragEvent).dataTransfer
      const files=Array.from(transfer?.files??[])
      const overAudio=event.target instanceof Node&&section.current?.contains(event.target)
      if(!files.some(isAudio)&&!(overAudio&&files.length))return
      event.preventDefault()
      event.stopPropagation()
      void add(overAudio?files:files.filter(isAudio))
    }
    composer.addEventListener('dragover',allow,true)
    composer.addEventListener('drop',attach,true)
    return ()=>{
      composer.removeEventListener('dragover',allow,true)
      composer.removeEventListener('drop',attach,true)
    }
  })

  function move(index:number,target:number){
    const next=[...ids]
    ;[next[index],next[target]]=[next[target],next[index]]
    update(next)
  }

  return <section className="h3-reference-audio" ref={section}>
    <div className="input-heading">
      <h3>{t('참조 음성')} <small>{ids.length}/{limit}</small></h3>
      <button type="button" className="text-button reference-photo-add" disabled={blocked} onClick={()=>input.current?.click()}>
        <Plus size={14}/>{t('음성 추가')}
      </button>
      <input ref={input} type="file" hidden multiple accept={formats.join(',')} onChange={event=>{
        const files=Array.from(event.currentTarget.files??[])
        event.currentTarget.value=''
        void add(files)
      }}/>
    </div>
    {!!ids.length&&<ol className="h3-audio-files">
      {ids.map((id,index)=><li key={id}>
        <strong>{`<Audio ${index+1}>`}</strong>
        <span title={known[id]?.name}>{known[id]?.name??t(known[id]===null?'참조 음성을 찾을 수 없습니다.':'참조 음성 확인 중')}</span>
        {known[id]&&<small>{t('{0}초',{0:Number(known[id].seconds.toFixed(2))})}</small>}
        <button type="button" className="icon-button" aria-label={t('참조 음성 {0} 앞으로',{0:index+1})} disabled={disabled||busy||index===0}
          onClick={()=>move(index,index-1)}><ArrowLeft size={13}/></button>
        <button type="button" className="icon-button" aria-label={t('참조 음성 {0} 뒤로',{0:index+1})} disabled={disabled||busy||index===ids.length-1}
          onClick={()=>move(index,index+1)}><ArrowRight size={13}/></button>
        <button type="button" className="icon-button" aria-label={t('참조 음성 {0} 제거',{0:index+1})} disabled={disabled||busy}
          onClick={()=>update(ids.filter((_,position)=>position!==index))}><X size={13}/></button>
      </li>)}
    </ol>}
    <p className="hint">{t('음성 파일을 끌어놓거나 음성 추가를 누르세요. 사진과 함께 사용하세요. 음성은 파일당 2~15초, 합계 15초까지입니다. 프롬프트에서 음성 번호를 사용하세요.')}</p>
    {busy&&<p role="status" className="hint">{t('참조 음성 추가 중')}</p>}
    {error&&<p role="alert" className="photo-drop-error">{error}</p>}
  </section>
}
