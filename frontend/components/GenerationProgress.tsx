import { t } from '../lib/i18n'
import { Loader2 } from 'lucide-react'
import type { JobSnapshot } from '../lib/client'
import { JobElapsed } from './JobElapsed'

export function GenerationProgress({ job, active, onCancel }: { job: JobSnapshot | null; active: boolean; onCancel: () => void }) {
  if (!job) return null
  const phases: Record<string,string> = { encoding_text:t("문장 처리 중"),loading_image_model:t("이미지 모델 준비 중"),generating_image:t("이미지 생성 중"),sampling:t("영상 생성 중"),decode:t("영상 복원 중"),saving:t("결과 저장 중"),queued:t("준비 중"),completed:t("생성 완료"),cancelled:t("취소됨"),failed:t("생성 실패") }
  return <div className={`job-progress ${active?'active':''}`} aria-live="polite"><div><span>{active&&<Loader2 size={15} className="spin"/>}{job.state==='cancelling'?t("취소 처리 중"):phases[job.phase||'']||t("생성 중")}</span><strong>{Math.round((job.progress||0)*100)}%</strong></div>
    <div className="progress-track"><i style={{ width:`${Math.round((job.progress||0)*100)}%` }}/></div>
    <JobElapsed job={job}/>
    {active&&<button className="text-button" disabled={job.state==='cancelling'} onClick={onCancel}>{t("생성 취소")}</button>}
  </div>
}
