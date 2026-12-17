import type * as ReactTypes from 'react'
import type {JobSnapshot,QueueRecord} from './client'

const terminal=new Set(['completed','failed','cancelled'])
const clamp=(value:number|undefined)=>Math.max(0,Math.min(1,Number.isFinite(value)?value!:0))
export type ProgressInput={projectId:string;job:JobSnapshot|null;active:boolean;queue?:QueueRecord|null}
export class H3ProgressPresentation {
  private projectId=''
  private lastJob:JobSnapshot|null=null
  private runId:string|null=null
  private seenQueue=false
  private mode=''
  observe({projectId,job,active,queue}:ProgressInput){
    if(this.projectId!==projectId){this.projectId=projectId;this.lastJob=null;this.runId=null;this.seenQueue=false;this.mode=''}
    const q=queue?.project_id===projectId?queue:null
    const qActive=!!q&&['running','stopping'].includes(q.state)
    if(q?.queue_run_id&&q.queue_run_id!==this.runId){this.runId=q.queue_run_id;this.lastJob=null;this.seenQueue=false;this.mode='queue'}
    const current=qActive?(q?.current_job??job):job
    const valid=current?.project_id===projectId?current:null
    const live=!!valid&&!terminal.has(valid.state||'')
    if(qActive)this.mode='queue'
    else if(live)this.mode='single'
    const items=q?.items??[]
    const hasH3=items.some(row=>row.kind==='video'&&(row.request as {model_id?:string}).model_id==='minimax-h3')
    const queueMode=qActive||(this.mode!=='single'&&!live&&hasH3&&(!!q?.queue_run_id||this.seenQueue))
    if(valid&&(!queueMode||qActive))this.lastJob=valid
    const counts=q?{done:items.filter(row=>row.state==='completed').length,pending:items.filter(row=>row.state==='pending').length,total:items.length}:null
    if(queueMode&&q){
      this.seenQueue=true
      if(qActive){
        const waiting=!valid||terminal.has(valid.state||'')
        return {active:true,waiting,phase:q.state==='stopping'?'cancelling':waiting?(counts?.done?'next':'preparing'):valid!.state==='cancelling'?'cancelling':valid!.phase||'generating',progress:waiting?0:clamp(valid?.progress),counts,job:waiting?null:valid,error:null,cancelDisabled:q.state==='stopping'||valid?.state==='cancelling'}
      }
      const phase=q.state==='completed'?'batch_completed':q.state==='failed'?'batch_failed':q.state==='paused'?'paused':'ready'
      return {active:false,waiting:false,phase,progress:q.state==='completed'?1:clamp(this.lastJob?.progress),counts,job:null,error:q.error??null,cancelDisabled:true}
    }
    const remembered=valid??this.lastJob
    if(!remembered)return null
    return {active:active&&live,waiting:false,phase:remembered.state==='cancelling'?'cancelling':terminal.has(remembered.state||'')?remembered.state!:remembered.phase||'generating',progress:remembered.state==='completed'?1:clamp(remembered.progress),counts:null,job:remembered,error:remembered.error??null,cancelDisabled:remembered.state==='cancelling'}
  }
}

type Props=ProgressInput&{onCancel:()=>void;korean:boolean;Elapsed:ReactTypes.ComponentType<{job:JobSnapshot}>}
export function createH3GenerationProgress(React:typeof ReactTypes){
  return function H3GenerationProgress(props:Props){
    const memory=React.useRef<H3ProgressPresentation|null>(null)
    if(!memory.current)memory.current=new H3ProgressPresentation()
    const view=memory.current.observe(props)
    if(!view)return null
    const ko=props.korean
    const names:Record<string,[string,string]>={encoding_text:['문장 처리 중','Processing prompt'],loading_image_model:['이미지 모델 준비 중','Preparing image model'],generating_image:['이미지 생성 중','Generating image'],sampling:['영상 생성 중','Generating video'],decode:['영상 복원 중','Decoding video'],saving:['결과 저장 중','Saving result'],queued:['준비 중','Preparing'],preparing:['생성 준비 중','Preparing generation'],next:['다음 영상 준비 중','Preparing next video'],cancelling:['취소 처리 중','Cancelling'],completed:['생성 완료','Generation complete'],batch_completed:['목록 생성 완료','Queue complete'],failed:['생성 실패','Generation failed'],batch_failed:['목록 생성 실패','Queue failed'],cancelled:['취소됨','Cancelled'],paused:['목록 생성 중지됨','Queue stopped'],ready:['대기 목록 준비됨','Queue ready'],generating:['생성 중','Generating']}
    const title=(names[view.phase]??names.generating)[ko?0:1],percent=Math.round(view.progress*100)
    const summary=view.counts?(ko?`목록 ${view.counts.total}개 · 완료 ${view.counts.done} · 대기 ${view.counts.pending}`:`Queue ${view.counts.total} · Completed ${view.counts.done} · Waiting ${view.counts.pending}`):null
    return React.createElement('div',{className:`job-progress h3-persistent-progress ${view.active?'active':''} ${view.waiting?'h3-progress-waiting':''}`,'data-phase':view.phase,'aria-live':'polite'},
      React.createElement('div',null,React.createElement('span',null,view.active&&React.createElement('i',{className:'h3-progress-spinner','aria-hidden':true}),title),React.createElement('strong',null,view.waiting?(view.counts?`${view.counts.done} / ${view.counts.total}`:'…'):`${percent}%`)),
      React.createElement('div',{className:'progress-track',role:'progressbar','aria-label':title,'aria-valuemin':0,'aria-valuemax':100,'aria-valuenow':view.waiting?undefined:percent,'aria-valuetext':view.waiting?title:undefined},React.createElement('i',{style:{width:view.waiting?'30%':`${percent}%`}})),
      React.createElement('div',{className:'h3-progress-meta'},summary&&React.createElement('span',null,summary),view.job&&React.createElement(props.Elapsed,{job:view.job})),
      view.error&&React.createElement('p',{className:'error-text',role:'alert'},view.error),
      React.createElement('div',{className:'h3-progress-actions'},view.active&&React.createElement('button',{type:'button',className:'text-button',disabled:view.cancelDisabled,onClick:props.onCancel},ko?'생성 취소':'Cancel generation')))
  }
}
