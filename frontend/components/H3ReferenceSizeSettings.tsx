import {useEffect,useState} from 'react'
import {api,type ProjectRecord,type ResolutionPlan,type VideoRequest} from '../lib/client'
import {errorText,t,useUiMessage} from '../lib/i18n'
import './h3-reference-inputs.css'

const roles=['auto','scene','character','face','prop'] as const
type ReferenceRole=(typeof roles)[number]
const roleLabels:Record<ReferenceRole,string>={
  auto:'자동', scene:'배경', character:'캐릭터＋의상', face:'얼굴', prop:'소품',
}
export type RoleByInput=Record<number,ReferenceRole>
const kinds=['general','character','background','prop'] as const
type SizeKind=(typeof kinds)[number]
const sizeLabels:Record<SizeKind,string>={
  general:'일반 사진의 짧은 변', character:'캐릭터 시트의 최대 한 변',
  background:'배경 사진의 짧은 변', prop:'소품 사진의 짧은 변',
}
const minimumPixels=128
const maximumPixels=2048
const dropdownStep=96
const pixelOptions=Array.from({length:(maximumPixels-minimumPixels)/dropdownStep+1},
  (_,index)=>minimumPixels+index*dropdownStep)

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
    <p className="hint">{t('크기는 96 px 간격으로 선택할 수 있습니다. 자동을 선택하면 해상도에 맞춰 사진을 줄입니다.')}</p>
    {kinds.map(kind=>{
      const key=preset+'/'+kind
      const automatic=plan?.h3_reference_auto?.[kind]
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
    <p className="hint">{t('CHAR_, BG_, PROP_ 표식은 해당 설정을 사용합니다. 표식과 종류가 지정되지 않은 사진은 일반 크기를 사용합니다.')}</p>
    {references.map(({index,name,position})=>{
      const original=loaded?.path===path?loaded.roles[index]:undefined
      const tagged=loaded?.path===path&&loaded.tagged.includes(index)
      return <div className="setting-row h3-reference-role" key={index+':'+position}>
        <label htmlFor={'h3-reference-role-'+position} title={name}>{`<Picture ${position+1}> ${name}`}</label>
        <select id={'h3-reference-role-'+position} value={changes[index]??original??'auto'}
          title={tagged?t('파일명 표식 적용 중'):undefined} disabled={disabled||tagged||original===undefined}
          onChange={event=>onRole(index,event.currentTarget.value as ReferenceRole,original??'auto')}>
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
  return Object.keys(inputs).find(key=>!validPixels(inputs[key]))?.split('/')[0]
}

export function referenceSizeInputs(value:VideoRequest):ReferenceSizeInputs{
  const inputs:ReferenceSizeInputs={}
  for(const [preset,sizes] of Object.entries(value.h3_reference_size_overrides??{})){
    for(const kind of kinds)if(sizes[kind]!=null)inputs[preset+'/'+kind]=String(sizes[kind])
  }
  return inputs
}

export function sizeOverrides(inputs:ReferenceSizeInputs):NonNullable<VideoRequest['h3_reference_size_overrides']>{
  return Object.fromEntries((['540p','720p','1080p'] as const).flatMap(preset=>{
    const sizes=Object.fromEntries(kinds.flatMap(kind=>{
      const text=inputs[preset+'/'+kind]
      return text&&validPixels(text)?[[kind,Number(text)]]:[]
    }))
    return Object.keys(sizes).length?[[preset,sizes]]:[]
  }))
}
