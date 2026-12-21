import {H3PlaybackDuration} from './H3ResultIdentity'
import * as React from 'react'
import {H3ResultDeleteButton} from './H3ResultDeleteButton'
import {useH3ResultDeleted} from '../lib/h3-result-delete'
import {DeferredResultVideo,PagedResultGallery} from './DeferredResultVideo'
import {savedResultDimensions} from '../lib/deferred-result-video'
import { getLanguage, t } from '../lib/i18n'
import {canContinueVideo} from '../lib/video-models'
import { useEffect,useRef,useState } from 'react'
import {mediaRegistry} from '../lib/media-registry'
import {mediaKey} from '../lib/app-operations'
import { Download, FolderOpen, Image as ImageIcon, Film, RotateCcw, Sparkles } from 'lucide-react'
import { resultUrl, resultThumbnailUrl, type ResultRecord } from '../lib/client'
import { formatDuration, resultDuration, resultName } from '../lib/generation-time'
import {ResultPromptButton} from './ResultPromptButton'
import {ResultQueueButton} from './ResultQueueButton'

type GalleryActions = {projectId:string; onRemake?:(result:ResultRecord)=>void; remakeDisabled?:boolean; onContinue?:(result:ResultRecord)=>void; continuationDisabled?:boolean|((result:ResultRecord)=>boolean);continuationAllowed?:(result:ResultRecord)=>boolean;selectedSourceId?:string;onSelectSource?:(result:ResultRecord)=>void; onMakeVideo?:(result:ResultRecord)=>void; makeVideoDisabled?:boolean}
export function ResultGallery({ results, ...actions }: GalleryActions & {results:ResultRecord[]}) {
  if (!results.length) return <div className="empty-results"><div className="empty-art"><span/><span/><Sparkles size={35}/></div><p className="eyebrow">{t("YOUR NEXT CREATION")}</p><h2>{t("아이디어가 시작되는 곳")}</h2><p>{t("문장을 입력하거나 사진을 더해")}<br/>{t("새로운 장면을 만들어보세요.")}</p></div>
  return <PagedResultGallery key={actions.projectId} projectId={actions.projectId} items={[...results].reverse()} selectedId={actions.selectedSourceId} moreLabel={getLanguage()==='ko'?'더 보기':'Show more'} render={result=><ResultCard key={result.id+result.path} result={result} {...actions}/>}/>
}

function ResultCard({result,projectId,selectedSourceId,onSelectSource,onRemake,remakeDisabled=false,onContinue,continuationDisabled=false,continuationAllowed=canContinueVideo,onMakeVideo,makeVideoDisabled=false}:GalleryActions & {result:ResultRecord}) {
  const deleted=useH3ResultDeleted(React,projectId,result.id)
  const [dimensions,setDimensions]=useState<[number,number]|null>(()=>savedResultDimensions(result)),[failed,setFailed]=useState(false)
  const media=useRef<HTMLVideoElement>(null)
  useEffect(()=>{if(media.current)return mediaRegistry.register(mediaKey(projectId,'result',result.id),media.current)},[projectId,result.id])
  function loaded(width:number,height:number){if(Number.isInteger(width)&&width>0&&Number.isInteger(height)&&height>0){setDimensions([width,height]);setFailed(false)}}
  const duration=formatDuration(resultDuration(result.metadata))
  const continueDisabled=typeof continuationDisabled==='function'?continuationDisabled(result):continuationDisabled
  const canRequeue=((result.media_type==='video/mp4'&&result.metadata?.model_id==='minimax-h3'))&&!result.metadata?.operation
  if(deleted)return null
  return <article onPointerDown={event=>{
    if(result.metadata?.model_id==='minimax-h3'&&event.target instanceof Element&&event.target.closest('footer button'))return
    onSelectSource?.(result)
  }} data-result-id={result.id} data-result-project={projectId} className={`result-card ${selectedSourceId===result.id?'continuation-selected':''}`}>
    <div className="media-frame">{result.media_type.startsWith('video')?(result.metadata?.model_id==='minimax-h3'?<DeferredResultVideo selected={selectedSourceId===result.id} playLabel={getLanguage()==='ko'?'영상 재생':'Play video'} poster={resultThumbnailUrl(projectId,result)} ref={media} onPointerDown={()=>{onSelectSource?.(result)}} onPlay={()=>{onSelectSource?.(result)}} controls preload="metadata" src={resultUrl(projectId,result.id)} onLoadedMetadata={e=>loaded(e.currentTarget.videoWidth,e.currentTarget.videoHeight)} onResize={e=>loaded(e.currentTarget.videoWidth,e.currentTarget.videoHeight)} onError={()=>{setDimensions(null);setFailed(true)}}/>:<video ref={media} onPointerDown={()=>{onSelectSource?.(result)}} onPlay={()=>{onSelectSource?.(result)}} controls preload="metadata" src={resultUrl(projectId,result.id)} onLoadedMetadata={e=>loaded(e.currentTarget.videoWidth,e.currentTarget.videoHeight)} onResize={e=>loaded(e.currentTarget.videoWidth,e.currentTarget.videoHeight)} onError={()=>{setDimensions(null);setFailed(true)}}/>):<img src={resultUrl(projectId,result.id)} alt={String(result.metadata?.prompt||t("생성된 이미지"))} onLoad={e=>loaded(e.currentTarget.naturalWidth,e.currentTarget.naturalHeight)} onError={()=>{setDimensions(null);setFailed(true)}}/>}</div>
    <div className="result-details"><strong className="result-name">{resultName(result.path,result.metadata)}</strong>{result.media_type.startsWith('video/')&&result.metadata?.model_id==='minimax-h3'&&<H3PlaybackDuration metadata={result.metadata} media={media} korean={getLanguage()==='ko'}/>}<div className="result-meta"><span className="result-resolution" aria-label={t('결과 해상도')}>{dimensions?`${dimensions[0]} × ${dimensions[1]}`:result.metadata?.model_id==='minimax-h3'&&!failed?'—':t(failed?'해상도 확인 불가':'해상도 확인 중')}</span>{typeof result.metadata?.video_latent_upscale==='number'&&<span className="result-upscale">{t('업스케일 {0}배',{0:result.metadata.video_latent_upscale})}</span>}<span className="result-duration">{duration===null?t('시간 기록 없음'):`${t('총 생성시간')} ${duration}`}</span></div></div>
    <footer><span>{result.media_type.startsWith('video')?<Film size={14}/>:<ImageIcon size={14}/>} {new Date(result.created_at).toLocaleTimeString(getLanguage()==='ko'?'ko-KR':'en-US',{hour:'2-digit',minute:'2-digit'})}</span><div>
      {result.media_type.startsWith('video/')&&<div className="result-video-actions"><div className="result-prompt-actions"><ResultPromptButton projectId={projectId} resultId={result.id} video/>{onRemake&&result.media_type==='video/mp4'&&result.metadata?.model_id==='minimax-h3'&&<button type="button" className="text-button result-prompt-button remake-video-button" disabled={remakeDisabled} onClick={()=>onRemake(result)}><RotateCcw size={14}/>{t('다시 만들기')}</button>}</div>{canRequeue&&<ResultQueueButton projectId={projectId} resultId={result.id} name={resultName(result.path,result.metadata)}/>}{onContinue&&result.media_type==='video/mp4'&&continuationAllowed(result)&&<button className="text-button continue-video-button" disabled={continueDisabled} onClick={()=>onContinue(result)}><Film size={14}/>{t('이어서 만들기')}</button>}</div>}
      {canRequeue&&result.media_type.startsWith('image/')&&<div className="result-queue-actions"><ResultPromptButton projectId={projectId} resultId={result.id}/><ResultQueueButton projectId={projectId} resultId={result.id} name={resultName(result.path,result.metadata)}/></div>}
      {onMakeVideo&&result.media_type.startsWith('image/')&&<button className="text-button make-video-button" disabled={makeVideoDisabled} onClick={()=>onMakeVideo(result)}><Film size={14}/>{t('영상 만들기')}</button>}
      <button className="icon-button" title={t("결과 저장")} aria-label={t("결과 저장")} onClick={() => void window.genesis?.saveResult(projectId,result.id)}><Download size={17}/></button>
      <button className="icon-button" title={t("저장된 폴더 열기")} aria-label={t("저장된 폴더 열기")} onClick={() => void window.genesis?.showResult(projectId,result.id)}><FolderOpen size={17}/></button>
      {result.media_type==='video/mp4'&&result.metadata?.model_id==='minimax-h3'&&(!result.metadata?.operation||result.metadata.operation==='continue')&&<H3ResultDeleteButton projectId={projectId} resultId={result.id} name={resultName(result.path,result.metadata)} korean={getLanguage()==='ko'}/>}
    </div></footer>
  </article>
}
