import {useEffect,useRef,useState} from 'react'
import {Play,Square} from 'lucide-react'
import {api,type JobSnapshot} from '../lib/client'
import {t,useLanguage} from '../lib/i18n'
import type {AgentUiContext} from '../lib/app-operations'

interface WorkflowStep {id:string;operation:string;state:string;job_id?:string;error?:string}
export interface Workflow {id:string;request_id?:string;project_id:string;state:string;current_step_id?:string;steps:WorkflowStep[];error?:string;updated_at?:string}
const activeStates=new Set(['queued','running','awaiting_job','awaiting_desktop','awaiting_queue'])
function operationCaption(name:string){
  if(name.startsWith('files.')||name.startsWith('inputs.'))return t('자료 가져오기')
  if(name.startsWith('ui.')||name==='projects.open')return t('화면 작업')
  if(name.startsWith('preferences.')||name.startsWith('settings.'))return t('설정 변경')
  if(name.startsWith('results.'))return t('결과 저장')
  if(name.startsWith('cut.'))return t('컷 편집')
  if(name.startsWith('queue.'))return t('생성 목록 처리')
  if(name.startsWith('video.'))return t('영상 처리')
  if(name.startsWith('image.'))return t('이미지 처리')
  return t('앱 작업 처리 중')
}
export function WorkflowMonitor({projectId,getUiContext,onJob,onResults}:{projectId:string|null;getUiContext:()=>AgentUiContext;onJob:(job:JobSnapshot)=>void;onResults:(workflow?:Workflow)=>void}){
  useLanguage()
  const [workflows,setWorkflows]=useState<Workflow[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState<string|null>(null)
  const callbacks=useRef({onJob,onResults,getUiContext});callbacks.current={onJob,onResults,getUiContext}
  const terminal=useRef(new Set<string>())
  const epoch=useRef(0)
  async function refresh(){
    const version=epoch.current
    const scopes=[...new Set(['app-agent-workspace',...(projectId?[projectId]:[])])]
    const pages=await Promise.all(scopes.map(id=>api<Workflow[]>(`/projects/${id}/workflows`)))
    if(version!==epoch.current)return
    const values=pages.flat();setWorkflows(values)
    for(const workflow of values){
      if(workflow.state==='completed'&&!terminal.current.has(workflow.id)){terminal.current.add(workflow.id);callbacks.current.onResults(workflow)}
      if(activeStates.has(workflow.state)){
        const step=workflow.steps.find(value=>value.id===workflow.current_step_id)
        if(step?.job_id){const job=await api<JobSnapshot>(`/jobs/${step.job_id}`);if(version===epoch.current&&job.project_id===projectId)callbacks.current.onJob(job)}
      }
    }
  }
  useEffect(()=>{
    ++epoch.current
    let live=true,timer:ReturnType<typeof setTimeout>;setWorkflows([]);setError('')
    async function poll(){try{if(live)await refresh()}catch(value){if(live)setError((value as Error).message)}finally{if(live)timer=setTimeout(()=>void poll(),1200)}}
    void poll();return()=>{live=false;++epoch.current;clearTimeout(timer)}
  },[projectId])
  async function action(workflow:Workflow,verb:'cancel'|'resume'){
    if(busy)return;setBusy(workflow.id);setError('')
    try{await api(`/projects/${workflow.project_id}/workflows/${workflow.id}/${verb}`,verb==='resume'?{ui_context:callbacks.current.getUiContext()}:{});await refresh()}
    catch(value){setError((value as Error).message)}finally{setBusy(null)}
  }
  const labels:Record<string,string>={queued:t('작업 대기'),running:t('단계 실행 중'),awaiting_job:t('생성 완료 대기'),awaiting_desktop:t('앱 작업 확인 대기'),awaiting_queue:t('목록 완료 대기'),completed:t('전체 작업 완료'),failed:t('작업 실패'),cancelled:t('작업 취소됨'),interrupted:t('앱 종료로 중단')}
  if(!workflows.length&&!error)return null
  return <section className="workflow-monitor" aria-label={t('자동 작업 진행')}><div className="workflow-items">{workflows.slice(-8).reverse().map(workflow=>{
    const completed=workflow.steps.filter(step=>step.state==='completed').length,current=workflow.steps.find(step=>step.id===workflow.current_step_id)
    return <article key={workflow.id} className={'workflow-item '+workflow.state}><div><strong>{labels[workflow.state]||t('앱 작업 처리 중')}</strong><span>{completed}/{workflow.steps.length}</span></div><progress max={Math.max(1,workflow.steps.length)} value={completed}/>{current&&<small>{t('현재 단계')}: {operationCaption(current.operation)}</small>}{(workflow.error||current?.error)&&<p role="alert">{workflow.error||current?.error}</p>}<footer>{activeStates.has(workflow.state)?<button type="button" className="text-button" disabled={busy===workflow.id} onClick={()=>void action(workflow,'cancel')}><Square size={12}/>{t('작업 중지')}</button>:['failed','interrupted','cancelled'].includes(workflow.state)&&<button type="button" className="text-button" disabled={busy===workflow.id} onClick={()=>void action(workflow,'resume')}><Play size={12}/>{t('남은 작업 재개')}</button>}</footer></article>
  })}</div>{error&&<p className="workflow-error" role="status">{error}</p>}</section>
}
