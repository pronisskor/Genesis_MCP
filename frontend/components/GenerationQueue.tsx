import {videoFrameCount,type VideoModel} from '../lib/video-models'
import { t,getLanguage,errorText,useUiMessage } from '../lib/i18n'
import { useRef,useState } from 'react'
import { ArrowDown,ArrowUp,Film,Image,Copy,Pencil,Trash2,X,Play,Square } from 'lucide-react'
import { api,type QueueRecord,type QueueItem,type VideoRequest,type ImageRequest,type ProjectRecord,type UpscaleRequest } from '../lib/client'
import { moveWaitingIds,queueGroups } from '../lib/queue'
import { operationNames } from '../lib/upscale'
import { ResultGallery } from './ResultGallery'
import { JobElapsed } from './JobElapsed'
const labels:Record<string,string>={pending:'대기',running:'생성 중',completed:'완료',failed:'실패',cancelled:'중지됨',interrupted:'앱 종료로 중단'}
export function GenerationQueue({value,project,projects,copySupported,models=[],active,directActive,starting=false,onClose,onEdit,onAction}:{value:QueueRecord|null;project:ProjectRecord;projects:ProjectRecord[];copySupported:boolean;models?:VideoModel[];active:boolean;directActive:boolean;starting?:boolean;onClose:()=>void;onEdit:(item:QueueItem)=>void;onAction:(path:string,body?:unknown,method?:string)=>void}){
  const [tab,setTab]=useState<'waiting'|'completed'>('waiting'),items=value?.items||[],groups=queueGroups(items),visible=groups[tab]
  const [copyOpen,setCopyOpen]=useState(false)
  const [targetId,setTargetId]=useState('')
  const [position,setPosition]=useState<'front'|'back'>('back')
  const [copying,setCopying]=useState(false)
  const [copyError,setCopyError]=useUiMessage()
  const [copyResult,setCopyResult]=useState<{project:string;count:number}|null>(null)
  const copyPending=useRef(false)
  const targets=projects.filter(candidate=>candidate.id!==project.id)
  const destination=targets.find(candidate=>candidate.id===targetId)
  const copyBlocked=!targets.length?t('다른 프로젝트를 먼저 만들어 주세요.'):
    groups.waiting.some(item=>item.kind!=='video'||(item.request as VideoRequest).model_id!=='minimax-h3')?
      t('비디오 생성대기 항목만 복사할 수 있습니다.'):''
  if(starting||copying)directActive=true

  async function submitCopy(){
    if(!destination||active||directActive||copyBlocked||!groups.waiting.length||copyPending.current)return
    copyPending.current=true
    setCopying(true)
    setCopyError('')
    try{
      const result=await api<{copied:number}>(`/projects/${project.id}/queue/copy`,{target_project_id:destination.id,position})
      window.dispatchEvent(new CustomEvent('minigene-queue-updated',{detail:{projectId:destination.id}}))
      setCopyResult({project:destination.name,count:result.copied})
      setCopyOpen(false)
    }catch(error){setCopyError(errorText(error))}
    finally{copyPending.current=false;setCopying(false)}
  }

  return <div className="modal-overlay"><section className="modal queue-modal" role="dialog" aria-label={t("생성 목록")}><button className="icon-button close" aria-label={t("생성 목록 닫기")} disabled={starting||copying} onClick={onClose}><X size={19}/></button><p className="eyebrow">{t("ONE CREATIVE SEQUENCE")}</p><h2>{t("생성 목록 ")}<small>{items.length}{t("개")}</small></h2><p className="muted">{t("이미지·영상 생성과 업스케일을 순서대로 처리합니다. 저장이 끝나면 생성완료로 옮겨집니다.")}</p><div className="queue-tabs" role="tablist" aria-label={t("생성 상태")}><button role="tab" aria-selected={tab==='waiting'} className={tab==='waiting'?'selected':''} disabled={copying} onClick={()=>setTab('waiting')}>{t("생성대기 ")}<span>{groups.waiting.length}</span></button><button role="tab" aria-selected={tab==='completed'} className={tab==='completed'?'selected':''} disabled={copying} onClick={()=>{setTab('completed');setCopyOpen(false)}}>{t("생성완료 ")}<span>{groups.completed.length}</span></button></div><div className="queue-items">{!visible.length&&<div className="queue-empty">{tab==='waiting'?t("‘목록에 추가’에서 이미지와 영상을 준비해 저장하세요."):t("완성된 결과가 여기에 모입니다.")}</div>}{visible.map((item,index)=>{
    const video=item.kind==='video'?item.request as VideoRequest:null,image=item.kind==='image'?item.request as ImageRequest:null
    const upscale=item.kind==='upscale'?item.request as UpscaleRequest:null
    const prompt=upscale?`${t(operationNames[upscale.operation])} · ${upscale.operation==='interpolate'?upscale.target_fps+'fps':upscale.sizing==='scale'?upscale.scale+t("배"):upscale.width+' × '+upscale.height}`:(item.request as ImageRequest|VideoRequest).prompt
    const model=video?models.find(m=>m.id===(video.model_id??'ltx-2.3')):undefined,frames=video&&model?videoFrameCount(video.duration_seconds,model.capabilities):null
    const mode=video?(video.reference_image_paths?.length?t('레퍼런스 사진 {0}장',{0:video.reference_image_paths.length}):video.end_image_path?t("시작 → 끝 사진"):video.start_image_path?t("시작 사진"):t("텍스트 영상")):t("이미지")
    const outputs=project.results.filter(r=>item.output_ids?.includes(r.id))
    return <article className={`queue-item ${item.state}`} key={item.id}><span className="queue-number">{items.indexOf(item)+1}</span><div className="queue-kind">{video?<Film size={18}/>:<Image size={18}/>}</div><div className="queue-detail"><div><strong>{item.title||prompt.slice(0,40)}</strong><span className="queue-state">{t(labels[item.state||'pending'])}</span></div><p>{prompt}</p><small>{video&&<>{model?.label||t('지원하지 않는 저장 항목')} · </>}{upscale?t(operationNames[upscale.operation]):mode} · {upscale?t("{0} · 원본 유지",{0:t(({low:'낮음',medium:'보통',high:'높음',ultra:'최고 품질'} as const)[upscale.quality])}):video?t("{0}초 · {1} · {2}",{0:video.duration_seconds,1:video.resolution.ratio,2:video.resolution.target_mp?video.resolution.target_mp.toFixed(2)+' MP':video.resolution.preset}):t("{0} × {1} · {2}장",{0:image?.width,1:image?.height,2:image?.num_images})}{video&&(video.model_id??'ltx-2.3')!=='ltx-2.3'&&` · ${t('업스케일 {0}배',{0:video.upscale_factor??2})}`}{frames!==null&&model?.capabilities.fps&&` · ${frames} ${t('프레임')} (${Number((frames/model.capabilities.fps).toFixed(3))}${t('초')})`}</small>{item.state==='running'&&value?.current_job&&value.current_job.id===item.job_id&&<div className="queue-progress"><progress max={1} value={value.current_job.progress||0}/><small>{value.current_job.phase} · {Math.round((value.current_job.progress||0)*100)}%</small><JobElapsed job={value.current_job}/></div>}{item.error&&<p className="inline-error">{item.error}</p>}{item.state==='completed'&&(outputs.length?<ResultGallery projectId={project.id} results={outputs}/>:<small>{t("저장된 결과를 불러오는 중…")}</small>)}</div><div className="queue-actions">{tab==='waiting'&&<><button className="icon-button" aria-label={t("{0}번 위로",{0:index+1})} disabled={active||directActive||index===0} onClick={()=>onAction('/order',{ids:moveWaitingIds(items,item.id,-1)},'PUT')}><ArrowUp size={16}/></button><button className="icon-button" aria-label={t("{0}번 아래로",{0:index+1})} disabled={active||directActive||index===visible.length-1} onClick={()=>onAction('/order',{ids:moveWaitingIds(items,item.id,1)},'PUT')}><ArrowDown size={16}/></button><button className="icon-button" aria-label={t("{0}번 수정",{0:index+1})} disabled={active||directActive} onClick={()=>onEdit(item)}><Pencil size={16}/></button></>}<button className="icon-button" aria-label={t("{0}번 삭제",{0:index+1})} disabled={active||directActive} onClick={()=>onAction(`/items/${item.id}/remove`)}><Trash2 size={16}/></button></div></article>
  })}</div>{value?.error&&<p className="inline-error" role="alert">{value.error}</p>}
    {copyOpen&&tab==='waiting'&&<form className="queue-copy-form" onSubmit={e=>{e.preventDefault();void submitCopy()}}>
      <label>{t('복사할 프로젝트')}<select autoFocus value={targetId} disabled={copying} onChange={e=>setTargetId(e.target.value)}>
        <option value="">{t('프로젝트를 선택하세요')}</option>
        {targets.map(target=><option key={target.id} value={target.id}>{target.name}</option>)}
      </select></label>
      <label>{t('복사 위치')}<select value={position} disabled={copying} onChange={e=>setPosition(e.target.value==='front'?'front':'back')}>
        <option value="back">{t('목록 맨 뒤')}</option>
        <option value="front">{t('목록 맨 앞')}</option>
      </select></label>
      <button type="button" className="secondary" disabled={copying} onClick={()=>{setCopyOpen(false);setCopyError('')}}>{t('취소')}</button>
      <button type="submit" className="primary" disabled={!destination||active||directActive||!!copyBlocked}>{copying?t('복사 중…'):t('복사')}</button>
    </form>}
    {copyError&&<p className="inline-error" role="alert">{copyError}</p>}
    {copyResult&&<p className="muted queue-copy-result" role="status">{t('‘{project}’에 {count}개를 복사했습니다.',copyResult)}</p>}
    <footer className="modal-footer queue-main-footer"><span className="muted">{t("생성대기 {waiting}개 · 생성완료 {completed}개",{waiting:groups.waiting.length,completed:groups.completed.length})}</span>
      {copySupported&&tab==='waiting'&&!copyOpen&&<button type="button" className="secondary" disabled={active||directActive||!groups.waiting.length||!!copyBlocked}
        title={copyBlocked||undefined} onClick={()=>{setCopyResult(null);setCopyError('');setCopyOpen(true)}}>
        <Copy size={16}/>{t('다른 프로젝트에 복사')}
      </button>}
      {active?<button className="secondary" disabled={value?.state==='stopping'} onClick={()=>onAction('/stop')}><Square size={15}/>{value?.state==='stopping'?t("현재 작업 정리 중…"):t("목록 중지")}</button>:<button className="primary" disabled={directActive||!groups.waiting.length} onClick={()=>onAction('/start')}><Play size={16}/>{starting?(getLanguage()==='ko'?'시작 요청 중…':'Starting…'):t("순서대로 생성")}</button>}</footer></section></div>
}
