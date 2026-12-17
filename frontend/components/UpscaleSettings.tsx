import type {ReferenceSelection} from './ReferencePicker'
import { t, errorText, useUiMessage } from '../lib/i18n'
import { useEffect, useRef, useState } from 'react'
import {mediaRegistry} from '../lib/media-registry'
import {mediaKey} from '../lib/app-operations'
import { Expand, Film, Image as ImageIcon, Upload, ImagePlus, Images, ChevronUp, ChevronDown, X } from 'lucide-react'
import { upscaleMediaUrl, type MediaInfo, type UpscaleRequest, type ProjectRecord } from '../lib/client'
import { operationNames, upscaleSize, stepFps } from '../lib/upscale'
import { ReferencePicker } from './ReferencePicker'
import {PhotoImportButton} from './PhotoImportButton'

export type UpscaleSourcesProps={onReferenceSelection?:(value:ReferenceSelection)=>void;onPhotoImport:(files?:File[])=>Promise<MediaInfo|null>;onReference:(paths:string[],project:ProjectRecord)=>Promise<MediaInfo|null>}
export function UpscaleSettings({ value, sources, disabled, onChange, onImport, onPhotoImport, onReference,onReferenceSelection }: { value: UpscaleRequest; sources: MediaInfo[]; disabled: boolean; onChange: (value: UpscaleRequest) => void; onImport: (file?: File) => Promise<MediaInfo | null> } & UpscaleSourcesProps) {
  const [error, setError]=useUiMessage(), [importing, setImporting] = useState(false), [dragging, setDragging] = useState(false)
  const [referencesOpen,setReferencesOpen]=useState(false),[latest,setLatest]=useState<MediaInfo|null>(null)
  const sourceSelect=useRef<HTMLSelectElement>(null),mediaElement=useRef<HTMLVideoElement>(null)
  useEffect(()=>{setLatest(null);setReferencesOpen(false)},[value.project_id])
  const available=latest&&!sources.some(s=>s.id===latest.id)?[...sources,latest]:sources
  const source = available.find(s => s.id === value.source_id)
  const compatible = available.filter(s => s.media_type === (value.operation === 'image' ? 'image' : 'video'))
  useEffect(()=>{if(source&&mediaElement.current)return mediaRegistry.register(mediaKey(value.project_id,'upscale',source.id),mediaElement.current)},[value.project_id,source?.id])
  const size = source ? upscaleSize(value, source) : null
  const locked = disabled || importing
  function patch(changes: Partial<UpscaleRequest>) { onChange({ ...value, ...changes }) }
  function operation(operation: UpscaleRequest['operation']) {
    patch({ operation, quality:operation==='interpolate'&&value.quality==='ultra'?'high':value.quality, source_id: source?.media_type === (operation === 'image' ? 'image' : 'video') ? source.id : '' })
  }
  function choose(media:MediaInfo){setLatest(media);patch({source_id:media.id,operation:media.media_type==='image'?'image':value.operation==='interpolate'?'interpolate':'video'})}
  function removeSource(){if(locked)return;patch({source_id:''});setLatest(null);setError('');sourceSelect.current?.focus()}
  async function bring(file?: File|File[]) {
    if (locked) return
    setImporting(true); setError('')
    try {
      const media = await (Array.isArray(file)?onPhotoImport(file):onImport(file))
      if (media) choose(media)
    } catch (e) { setError(errorText((e as Error))) } finally { setImporting(false) }
  }
  return <div className="upscale-settings">
    <div className="upscale-operations" role="group" aria-label={t("업스케일 작업 선택")}>{(['image', 'interpolate', 'video'] as const).map(kind => <button key={kind} type="button" disabled={locked} aria-label={t(operationNames[kind])} title={t(operationNames[kind])} aria-pressed={value.operation === kind} onClick={() => operation(kind)}>{kind === 'image' ? <ImageIcon size={18}/> : kind === 'video' ? <Expand size={18}/> : <Film size={18}/>}<span>{{image:t("이미지"),interpolate:t("프레임"),video:t("영상")}[kind]}</span></button>)}</div>
    <div className={`upscale-source ${dragging ? 'dragging' : ''}`} onDragOver={e => { e.preventDefault(); if (!locked) setDragging(true) }} onDragLeave={() => setDragging(false)} onDrop={e => { e.preventDefault(); setDragging(false); const file = e.dataTransfer.files[0]; if (file) void bring(file) }}>
      <div className="input-heading"><h3>{t("원본 파일")}</h3><div className="upscale-source-actions"><PhotoImportButton className="icon-button" label={t("업스케일 사진 추가")} disabled={locked} onFiles={bring}><ImagePlus size={18}/></PhotoImportButton><button className="icon-button" aria-label={t("업스케일 레퍼런스 추가")} title={t("레퍼런스 추가")} disabled={locked} onClick={()=>setReferencesOpen(true)}><Images size={18}/></button></div></div>
      <button className="secondary upscale-import" disabled={locked} onClick={() => void bring()}><Upload size={16}/>{importing ? t("가져오는 중…") : t("이미지·영상 가져오기")}</button>
      <label className="stacked-label" htmlFor="upscale-source">{t("프로젝트 원본 또는 생성 결과")}</label>
      <select ref={sourceSelect} id="upscale-source" disabled={locked} value={value.source_id} onChange={e => patch({ source_id: e.target.value })}><option value="">{t("원본 선택")}</option>{compatible.map(media => <option key={media.id} value={media.id}>{media.id.startsWith('result:') ? t("결과 · ") : ''}{media.name} · {media.width} × {media.height}</option>)}</select>
      {source ? <><div className="upscale-preview">{source.media_type === 'image' ? <img src={upscaleMediaUrl(value.project_id, source.id)} alt={t("업스케일 원본")}/> : <video ref={mediaElement} controls preload="metadata" src={upscaleMediaUrl(value.project_id, source.id)}/>}<button type="button" className="icon-button upscale-source-remove" aria-label={t("업스케일 원본 제거")} title={source.media_type==='image'?t("사진 제거"):t("영상 제거")} disabled={locked} onClick={removeSource}><X size={16}/></button></div><p className="upscale-source-info">{source.width} × {source.height}{source.fps ? t(" · {0}fps · {1}초",{0:Number(source.fps.toFixed(3)),1:source.duration?.toFixed(2)}) : ''}{source.has_audio ? t(" · 음성 포함") : ''}</p></> : <p className="hint">{t("파일을 여기로 끌어놓거나 가져오기를 누르세요.")}<br/>{t("프로젝트에서 만든 이미지와 영상도 선택할 수 있습니다.")}</p>}
    </div>
    <div className="upscale-controls">
      {value.operation === 'interpolate' ? <><label htmlFor="upscale-fps">{t("목표 FPS")}</label><div className="upscale-fps-input"><input id="upscale-fps" type="number" min="1" max="240" step="any" value={value.target_fps || ''} disabled={locked} onChange={e => patch({ target_fps: Number(e.target.value) })} onKeyDown={e=>{if(e.key==='ArrowUp'||e.key==='ArrowDown'){e.preventDefault();patch({target_fps:stepFps(value.target_fps,e.key==='ArrowUp'?1:-1)})}}}/><div><button aria-label={t("목표 FPS 30 증가")} disabled={locked||value.target_fps>=240} onClick={()=>patch({target_fps:stepFps(value.target_fps,1)})}><ChevronUp size={14}/></button><button aria-label={t("목표 FPS 30 감소")} disabled={locked||value.target_fps<=1} onClick={()=>patch({target_fps:stepFps(value.target_fps,-1)})}><ChevronDown size={14}/></button></div></div><p className="hint">{t("화살표로 30씩 조절하거나 직접 입력하세요. 영상 길이와 음성을 유지합니다.")}</p></> : <>
        <label htmlFor="upscale-sizing">{t("크기 설정")}</label><select id="upscale-sizing" disabled={locked} value={value.sizing} onChange={e => patch({ sizing: e.target.value as 'scale' | 'size' })}><option value="scale">{t("확대 배율")}</option><option value="size">{t("목표 해상도")}</option></select>
        {value.sizing === 'scale' ? <><label htmlFor="upscale-scale">{t("확대 배율")}</label><select id="upscale-scale" value={value.scale} disabled={locked} onChange={e => patch({ scale: Number(e.target.value) })}>{[1.5, 2, 3, 4].map(n => <option key={n} value={n}>{n}{t("배")}</option>)}</select></> : <><label>{t("목표 크기")}</label><div className="upscale-dimensions"><input type="number" aria-label={t("업스케일 가로")} min="16" max="16384" disabled={locked} value={value.width || ''} onChange={e => patch({ width: Number(e.target.value) })}/><span>×</span><input type="number" aria-label={t("업스케일 세로")} min="16" max="16384" disabled={locked} value={value.height || ''} onChange={e => patch({ height: Number(e.target.value) })}/></div><label className="upscale-aspect"><input type="checkbox" checked={value.keep_aspect} disabled={locked} onChange={e => patch({ keep_aspect: e.target.checked })}/>{t("원본 화면 비율 유지")}</label></>}
      </>}
      <label htmlFor="upscale-quality">{t("처리 품질")}</label><select id="upscale-quality" value={value.operation==='interpolate'&&value.quality==='ultra'?'high':value.quality} disabled={locked} onChange={e => patch({ quality: e.target.value as UpscaleRequest['quality'] })}><option value="low">{t("빠르게")}</option><option value="medium">{t("균형")}</option><option value="high">{value.operation==='interpolate'?t("높음 (최고)"):t("높음")}</option>{value.operation !== 'interpolate' && <option value="ultra">{t("최고 품질")}</option>}</select>
      {value.operation==='interpolate'&&<p className="hint">{t("프레임 보간에서 지원하는 최고 품질은 ‘높음’입니다.")}</p>}
    </div>
    <div className="upscale-target" aria-label={t("업스케일 최종 설정")}><span>{value.operation === 'interpolate' ? t("최종 FPS") : t("최종 해상도")}</span><strong>{source ? value.operation === 'interpolate' ? `${source.fps?.toFixed(3).replace(/\.?0+$/, '')} → ${value.target_fps}fps` : `${size?.[0]} × ${size?.[1]}` : t("원본을 선택하세요")}</strong>{source?.media_type === 'video' && <small>{source.duration?.toFixed(2)}{t("초 · ")}{source.has_audio ? t("원본 음성 유지") : t("음성 없음")}</small>}</div>
    {error && <p className="inline-error" role="alert">{error}</p>}
    {referencesOpen&&<ReferencePicker onSelection={onReferenceSelection} projectId={value.project_id} capacity={null} onSelect={(paths,project)=>{void onReference(paths,project).then(media=>{if(media)choose(media)}).catch(e=>setError(errorText(e)))}} onClose={()=>setReferencesOpen(false)}/>}
  </div>
}
