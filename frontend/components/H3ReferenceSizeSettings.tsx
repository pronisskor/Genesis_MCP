import {useEffect,useState} from 'react'
import {ArrowDown,ArrowUp} from 'lucide-react'
import {api,type ProjectRecord,type ResolutionPlan,type VideoRequest} from '../lib/client'
import {errorText,t,useUiMessage} from '../lib/i18n'
import './h3-reference-inputs.css'

const roles=['character','scene','prop'] as const
type ReferenceRole=(typeof roles)[number]
const roleLabels:Record<ReferenceRole,string>={
  character:'캐릭터＋의상', scene:'배경', prop:'소품',
}
export type RoleByInput=Record<number,ReferenceRole>
const kinds=['character','background','prop'] as const
type SizeKind=(typeof kinds)[number]
const sizeLabels:Record<SizeKind,string>={
  character:'캐릭터 시트의 짧은 변', background:'배경 사진의 짧은 변', prop:'소품 사진의 짧은 변',
}
const minimumPixels=128
const maximumPixels=2048
const dropdownStep=96
const maximumOffset=maximumPixels-minimumPixels
const pixelOptions=Array.from({length:maximumOffset/dropdownStep+1},
  (_,index)=>minimumPixels+index*dropdownStep)
const adjustedSize=(pixels:number,offset:number)=>Math.min(maximumPixels,Math.max(minimumPixels,pixels+offset))

const validPixels=(text:string)=>{
  const value=Number(text)
  return text===''||(/^\d+$/.test(text)&&value>=minimumPixels&&value<=maximumPixels&&value%32===0)
}

export type ReferenceSizeInputs=Record<string,string>

export function H3ReferenceSizeSettings({value,plan,project,inputs,onInput,changes,onRole,disabled}:{
  value:VideoRequest;plan:ResolutionPlan|null;project:ProjectRecord
  inputs:ReferenceSizeInputs;onInput:(key:string,text:string)=>void
  changes:RoleByInput;onRole:(index:number,role:ReferenceRole,original:ReferenceRole)=>void;disabled:boolean
}){
  const preset=value.resolution.preset
  const offsetKey=preset+'/auto_offset'
  const offset=Number(inputs[offsetKey]??0)
  const automaticSizes=plan?.h3_reference_auto
  const autoKinds=kinds.filter(kind=>!inputs[preset+'/'+kind])
  function canAdjust(direction:1|-1){
    const next=offset+direction*dropdownStep
    if(disabled||!automaticSizes||Math.abs(next)>maximumOffset||!autoKinds.length)return false
    return direction*offset<0||autoKinds.some(kind=>adjustedSize(automaticSizes[kind],next)!==adjustedSize(automaticSizes[kind],offset))
  }
  const references=(value.reference_image_paths??[]).map((path,position)=>({
    position, index:project.inputs.indexOf(path), name:project.input_metadata?.[path]?.name??path.split(/[\\/]/).pop(),
  })).filter(photo=>photo.index>=0)
  const query=new URLSearchParams(references.map(({index})=>['input',String(index)]))
  const path=query.size?referenceRolesPath(project.id)+'?'+query:''
  const [loaded,setLoaded]=useState<{path:string;roles:RoleByInput;tagged:number[]}|null>(null)
  const [error,setError]=useUiMessage()

  useEffect(()=>{
    if(!path)return
    const controller=new AbortController()
    setError('')
    void api<{roles:RoleByInput;tagged:number[]}>(path,undefined,undefined,controller.signal)
      .then(data=>{if(!controller.signal.aborted)setLoaded({path,...data})})
      .catch(error=>{if(!controller.signal.aborted)setError(errorText(error))})
    return ()=>controller.abort()
  },[path,setError])

  return <div className="advanced-section h3-reference-sizing">
    <h3>{t('레퍼런스 사진 크기')}</h3>
    <div className="setting-row">
      <span>{t('자동 크기 전체 조절')}</span>
      <div className="h3-reference-size-adjust" role="group" aria-label={t('자동 크기 전체 조절')}>
        <button type="button" className="icon-button" aria-label={t('자동 크기 96 px 줄이기')} title={t('자동 크기 96 px 줄이기')}
          disabled={!canAdjust(-1)} onClick={()=>onInput(offsetKey,String(offset-dropdownStep))}><ArrowDown size={16}/></button>
        <output aria-live="polite">{offset>0?'+':''}{offset} px</output>
        <button type="button" className="icon-button" aria-label={t('자동 크기 96 px 늘리기')} title={t('자동 크기 96 px 늘리기')}
          disabled={!canAdjust(1)} onClick={()=>onInput(offsetKey,String(offset+dropdownStep))}><ArrowUp size={16}/></button>
      </div>
    </div>
    <p className="hint">{t('선택한 해상도에서 자동으로 설정한 항목의 짧은 변을 96 px씩 함께 조절합니다.')}</p>
    {kinds.map(kind=>{
      const key=preset+'/'+kind
      const automatic=automaticSizes&&adjustedSize(automaticSizes[kind],offset)
      const selected=inputs[key]??''
      const saved=value.h3_reference_size_overrides?.[preset]?.[kind]
      return <div className="setting-row" key={kind}>
        <label htmlFor={'h3-reference-size-'+kind}>{t(sizeLabels[kind])}</label>
        <select id={'h3-reference-size-'+kind} className="h3-reference-size-select" value={selected}
          disabled={disabled} aria-invalid={!validPixels(selected)} onChange={event=>onInput(key,event.currentTarget.value)}>
          <option value="">{automatic===undefined?t('자동'):t('자동 · {0} px',{0:automatic})}</option>
          {saved!=null&&validPixels(String(saved))&&!pixelOptions.includes(saved)&&
            <option value={saved}>{t('기존 설정 · {0} px',{0:saved})}</option>}
          {pixelOptions.map(pixels=><option key={pixels} value={pixels}>{pixels} px</option>)}
        </select>
      </div>
    })}
    <p className="hint">{t('CHAR_, BG_, PROP_ 표식에 따라 크기를 적용합니다. 표식과 종류가 없는 사진은 소품으로 처리합니다.')}</p>
    {references.map(({index,name,position})=>{
      const original=loaded?.path===path?loaded.roles[index]:undefined
      const tagged=loaded?.path===path&&loaded.tagged.includes(index)
      return <div className="setting-row h3-reference-role" key={index+':'+position}>
        <label htmlFor={'h3-reference-role-'+position} title={name}>{`<Picture ${position+1}> ${name}`}</label>
        <select id={'h3-reference-role-'+position} value={changes[index]??original??'prop'}
          title={tagged?t('파일명 표식 적용 중'):undefined} disabled={disabled||tagged||original===undefined}
          onChange={event=>onRole(index,event.currentTarget.value as ReferenceRole,original??'prop')}>
          {roles.map(role=><option key={role} value={role}>{t(roleLabels[role])}</option>)}
        </select>
      </div>
    })}
    {error&&<p className="error-text" role="alert">{error}</p>}
  </div>
}

export function referenceRolesPath(projectId:string){
  return '/projects/'+encodeURIComponent(projectId)+'/h3/reference-roles'
}

export function invalidReferencePreset(inputs:ReferenceSizeInputs){
  return Object.keys(inputs).find(key=>!key.endsWith('/auto_offset')&&!validPixels(inputs[key]))?.split('/')[0]
}

export function referenceSizeInputs(value:VideoRequest):ReferenceSizeInputs{
  const inputs:ReferenceSizeInputs={}
  for(const [preset,sizes] of Object.entries(value.h3_reference_size_overrides??{})){
    for(const kind of kinds)if(sizes[kind]!=null)inputs[preset+'/'+kind]=String(sizes[kind])
    if(sizes.auto_offset)inputs[preset+'/auto_offset']=String(sizes.auto_offset)
  }
  return inputs
}

export function sizeOverrides(inputs:ReferenceSizeInputs):NonNullable<VideoRequest['h3_reference_size_overrides']>{
  return Object.fromEntries((['540p','720p','1080p'] as const).flatMap(preset=>{
    const manual=Object.fromEntries(kinds.flatMap(kind=>{
      const text=inputs[preset+'/'+kind]
      return text&&validPixels(text)?[[kind,Number(text)]]:[]
    }))
    const offset=Number(inputs[preset+'/auto_offset']??0)
    const sizes=offset?{...manual,auto_offset:offset}:manual
    return Object.keys(sizes).length?[[preset,sizes]]:[]
  }))
}
