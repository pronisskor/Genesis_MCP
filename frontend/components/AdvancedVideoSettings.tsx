import { errorText, t, useUiMessage } from '../lib/i18n'
import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, X } from 'lucide-react'
import { api,type ProjectRecord,type VideoRequest,type ResolutionPlan,type ResolutionRequest } from '../lib/client'
import {useVideoResolution} from '../lib/use-video-resolution'
import { formatMP, parseMP, stepMP, MP_STEPS } from '../lib/resolution'
import { ResolutionPreview } from './ResolutionPreview'
import type {VideoCapabilities} from '../lib/video-models'
import { DurationControl } from './DurationControl'
import { AspectRatioPicker } from './AspectRatioPicker'
import { ResolutionPicker } from './ResolutionPicker'
import {VideoUpscaleControl} from './VideoUpscaleControl'
import {hasPrimaryPhoto,manualPhotoResolution,photoRatio} from '../lib/photo-size-auto'
import {H3ReferenceSizeSettings,invalidReferencePreset,referenceRolesPath,referenceSizeInputs,sizeOverrides,type RoleByInput} from './H3ReferenceSizeSettings'

export function AdvancedVideoSettings({ value, plan, project, onApply, onClose,caps }: { value: VideoRequest; plan: ResolutionPlan | null; project:ProjectRecord; onApply: (value: VideoRequest) => void; onClose: () => void;caps?:VideoCapabilities }) {
  const [draft,setDraft] = useState<VideoRequest>(() => structuredClone(value))
  const [mp,setMP] = useState(formatMP(value.resolution.target_mp ?? plan?.target_mp ?? 0.3))
  const [durationValid,setDurationValid] = useState(true)
  const [upscaleValid,setUpscaleValid] = useState(true)
  const [referenceInputs,setReferenceInputs]=useState(()=>referenceSizeInputs(value))
  const [roleChanges,setRoleChanges]=useState<RoleByInput>({})
  const [saving,setSaving]=useState(false),savingRef=useRef(false)
  const [applyError,setApplyError]=useUiMessage()
  const {plan:currentPreview,error}=useVideoResolution(draft,caps)
  const valid = parseMP(mp)!==null
  const firstPass = caps?.first_pass_steps
  const refine = caps?.refine_steps
  const h3=draft.model_id==='minimax-h3'
  const invalidPreset=h3?invalidReferencePreset(referenceInputs):undefined

  async function apply(){
    if(!h3){onApply(draft);return}
    if(savingRef.current||invalidPreset)return
    savingRef.current=true
    setSaving(true)
    setApplyError('')
    try{
      if(Object.keys(roleChanges).length)await api(referenceRolesPath(project.id),{roles:roleChanges},'PUT')
      onApply({...draft,h3_reference_size_overrides:sizeOverrides(referenceInputs)})
    }catch(error){setApplyError(errorText(error))}
    finally{savingRef.current=false;setSaving(false)}
  }
  useEffect(() => {
    if(currentPreview&&draft.resolution.target_mp==null)setMP(formatMP(currentPreview.target_mp))
  },[currentPreview,draft.resolution.target_mp])
  function changeResolution(resolution:ResolutionRequest){setDraft(previous=>({...previous,resolution}))}
  function changeMP(text: string) {
    setMP(text)
    const target=parseMP(text)
    if (target!=null) setDraft(previous=>({ ...previous,resolution:{ ...manualPhotoResolution(previous.resolution),target_mp:target } }))
  }
  const target=draft.resolution.target_mp
  // A saved exact stop survives display rounding; a manually entered value starts
  // from its actual preview area so the arrow does not repeat the same output.
  const arrowBase=target!=null&&MP_STEPS.includes(target)?target:currentPreview?.actual_stage1_mp??target??0.3
  function arrow(direction: 1 | -1) {
    if(!currentPreview)return
    const next=stepMP(arrowBase,direction)
    if(next===arrowBase)return
    setMP(formatMP(next))
    setDraft(previous=>({...previous,resolution:{...manualPhotoResolution(previous.resolution),target_mp:next}}))
  }
  return <div className="modal-overlay"><section className="modal advanced-modal" role="dialog" aria-label={t("고급설정")}>
    <button className="icon-button close" aria-label={t("고급설정 닫기")} disabled={saving} onClick={onClose}><X size={19}/></button>
    <p className="eyebrow">{t("FINE TUNE")}</p><h2>{t("고급설정")}</h2><p className="muted">{t("원하는 크기를 조절하고, 완성될 화면을 확인하세요.")}</p>
    <div className="advanced-section"><h3>{t("영상 설정")}</h3>
      <div className="setting-row advanced-duration-row"><DurationControl caps={caps} idPrefix="advanced-" ariaLabel={t("고급설정 영상 길이")} value={draft.duration_seconds} disabled={false} onChange={duration_seconds=>setDraft(previous=>({...previous,duration_seconds}))} onValidityChange={setDurationValid}/></div>
      <div className="setting-row"><span>{t("화면 비율")}</span><AspectRatioPicker value={draft.resolution.ratio} displayValue={photoRatio(currentPreview)} disabled={!!draft.resolution.source_size_auto&&!currentPreview} onChange={ratio=>changeResolution({...manualPhotoResolution(draft.resolution,currentPreview?.target_mp),ratio,ratio_basis:'video'})}/></div>
      <div className="setting-row"><span>{caps?.upscale_range?t('기준 해상도'):t("해상도")}</span><ResolutionPicker value={draft.resolution} hasPhoto={hasPrimaryPhoto(draft,caps?.input_mode)} onChange={changeResolution}/></div>
      {caps?.upscale_range&&<p className="hint">{t('프리셋은 2배 기준이며 최종 크기는 선택한 배율에 따라 달라집니다.')}</p>}
      {caps?.upscale_range&&<div className="setting-row"><VideoUpscaleControl idPrefix="advanced-" value={draft.upscale_factor??2} caps={caps} disabled={!!draft.resolution.source_size_auto&&!currentPreview} onChange={upscale_factor=>setDraft(previous=>({...previous,upscale_factor,resolution:manualPhotoResolution(previous.resolution,currentPreview?.target_mp)}))} onValidityChange={setUpscaleValid}/></div>}
    </div>
    <div className="advanced-section"><h3>{t("생성 크기")}</h3>
      <div className="setting-row"><label htmlFor="ratio-basis">{t("크기 계산 기준")}</label><select id="ratio-basis" disabled={!!draft.resolution.source_size_auto&&!currentPreview} value={draft.resolution.ratio_basis} onChange={e => setDraft({ ...draft,resolution:{ ...manualPhotoResolution(draft.resolution,currentPreview?.target_mp),ratio_basis:e.target.value as 'video'|'image' } })}>
        <option value="video">{t("선택한 영상 비율 (")}{draft.resolution.ratio})</option><option value="image">{caps?.input_mode==='references'?t('첫 레퍼런스 사진의 원본 비율'):t("시작 사진의 원본 비율")}</option>
      </select></div>
      {currentPreview?.image_basis_fallback&&<p className="hint">{caps?.input_mode==='references'?t('레퍼런스 사진이 없어 선택한 영상 비율을 사용합니다.'):t("시작 사진이 없어 선택한 영상 비율을 사용합니다.")}</p>}
      <div className="setting-row"><label htmlFor="target-mp">{t("중간 생성 크기 ")}<span className="muted">{t("MP")}</span></label>
        <div className="mp-control"><input id="target-mp" aria-label={t("중간 생성 MP")} aria-invalid={!valid} type="text" inputMode="decimal" value={mp} onChange={e => changeMP(e.target.value)} onBlur={() => { const parsed=parseMP(mp); if(parsed!=null) setMP(formatMP(parsed)) }} onKeyDown={e=>{if(e.key==='ArrowUp'||e.key==='ArrowDown'){e.preventDefault();arrow(e.key==='ArrowUp'?1:-1)}}}/>
          <div><button aria-label={t("MP 증가")} disabled={!currentPreview||stepMP(arrowBase,1)===arrowBase} onClick={() => arrow(1)}><ArrowUp size={13}/></button><button aria-label={t("MP 감소")} disabled={!currentPreview||stepMP(arrowBase,-1)===arrowBase} onClick={() => arrow(-1)}><ArrowDown size={13}/></button></div>
        </div>
      </div>
      {!valid&&<p className="error-text">{t("0.01–10 MP로 입력하세요.")}</p>}
      <div className="output-row intermediate-output"><span>{t("중간 생성 크기")}</span><strong aria-label={t("중간 생성 해상도")}>{currentPreview?`${currentPreview.stage1_width} × ${currentPreview.stage1_height}`:t("크기 확인 중")}</strong></div>
      <div className="output-row"><span>{t("최종 완성 크기")}</span><ResolutionPreview plan={currentPreview}/></div>
      {error&&<p className="error-text">{error}</p>}
    </div>
    {h3&&<H3ReferenceSizeSettings value={draft} plan={currentPreview} project={project}
      inputs={referenceInputs} changes={roleChanges} disabled={saving}
      onInput={(key,text)=>setReferenceInputs(current=>({...current,[key]:text}))}
      onRole={(index,role,original)=>setRoleChanges(current=>{
        const next={...current}
        if(role===original)delete next[index]
        else next[index]=role
        return next
      })}/>}
    <div className="advanced-section"><h3>{t("생성 설정")}</h3>
      {firstPass&&<div className="setting-row">
        <label htmlFor="h3-first-pass-steps">{t('1단계 · 확대 전 계산')}</label>
        <select id="h3-first-pass-steps" value={draft.h3_first_pass_steps??firstPass.default} onChange={event=>{
          const h3_first_pass_steps=Number(event.currentTarget.value)
          setDraft(previous=>({...previous,h3_first_pass_steps}))
        }}>
          {Array.from({length:firstPass.max-firstPass.min+1},(_,index)=>firstPass.min+index).map(count=>
            <option key={count} value={count}>{count}{t('회')}</option>)}
        </select>
      </div>}
      {refine&&<div className="setting-row">
        <label htmlFor="h3-refine-steps">{t('2단계 · 확대 후 보정')}</label>
        <select id="h3-refine-steps" value={draft.h3_refine_steps??refine.default} onChange={event=>{
          const h3_refine_steps=Number(event.currentTarget.value)
          setDraft(previous=>({...previous,h3_refine_steps}))
        }}>
          {Array.from({length:refine.max-refine.min+1},(_,index)=>refine.min+index).map(count=>
            <option key={count} value={count}>{count===0?t('0회 (보정 없음)'):`${count}${t('회')}`}</option>)}
        </select>
      </div>}
      <div className="setting-row"><label htmlFor="sampler">{t("샘플러")}</label><select id="sampler" value={draft.sampler} onChange={e => setDraft({ ...draft,sampler:e.target.value })}>{(caps?.samplers??['euler','heun']).map(s=><option value={s} key={s}>{s==='euler'?t('Euler'):s==='heun'?t('Heun'):s}</option>)}</select></div>
      {caps?.input_mode!=='references'&&<><div className="setting-row"><label htmlFor="interpolation">{t("사진 크기 변경")}</label><select id="interpolation" value={draft.image_interpolation} onChange={e => setDraft({ ...draft,image_interpolation:e.target.value as 'bicubic'|'bilinear' })}><option value="bicubic">{t("Bicubic")}</option><option value="bilinear">{t("Bilinear")}</option></select></div>
      <div className="setting-row"><label htmlFor="strength">{t("사진 반영 강도")}</label><div className="slider-row"><input id="strength" type="range" min="0" max="1" step="0.05" value={draft.image_condition_strength} onChange={e => setDraft({ ...draft,image_condition_strength:Number(e.target.value) })}/><span>{draft.image_condition_strength.toFixed(2)}</span></div></div>
      </>}<div className="setting-row"><label htmlFor="seed">{t("Seed")}</label><input id="seed" type="number" min="0" step="1" value={draft.seed} onChange={e => setDraft({ ...draft,seed:Number(e.target.value) })}/></div>
    </div>
    {invalidPreset&&<p className="error-text" role="alert">{t('{0} 레퍼런스 크기는 128~2048 사이의 32픽셀 단위로 입력하세요.',{0:invalidPreset})}</p>}
    {applyError&&<p className="error-text" role="alert">{applyError}</p>}
    <footer className="modal-footer"><button className="secondary" disabled={saving} onClick={onClose}>{t("취소")}</button><button className="primary" disabled={saving||!!invalidPreset||!currentPreview||!valid||!durationValid||!upscaleValid||!!error||!Number.isSafeInteger(draft.seed)||draft.seed<0} onClick={()=>void apply()}>{t("적용")}</button></footer>
  </section></div>
}
