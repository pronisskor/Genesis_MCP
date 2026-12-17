import { t, uiText, errorText, useUiMessage } from '../lib/i18n'
import { useEffect, useRef, useState } from 'react'
import { api, type JobSnapshot, type VideoContinuationRequest } from '../lib/client'

export function useJob(onComplete: () => void) {
  const [job, setJob] = useState<JobSnapshot | null>(null)
  const [error, setError]=useUiMessage()
  const [starting,setStarting]=useState(false),submitting=useRef(false)
  const jobActive = !!job && !['completed', 'failed', 'cancelled'].includes(job.state || '')
  const active = starting||jobActive
  useEffect(() => {
    if (!jobActive || !job) return
    let live = true
    let timer: ReturnType<typeof setTimeout> | undefined
    const poll = () => {
      void api<JobSnapshot>(`/jobs/${job.id}`).then(next => {
        if (!live) return
        setJob(next)
        if (next.state === 'completed') onComplete()
        if (next.state === 'failed') setError(next.error || uiText('생성에 실패했습니다.'))
        if (!['completed', 'failed', 'cancelled'].includes(next.state || '')) timer = setTimeout(poll, 750)
      }).catch(value => { if (live) { setError(errorText(value)); timer = setTimeout(poll, 750) } })
    }
    timer = setTimeout(poll, 750)
    return () => { live = false; clearTimeout(timer) }
  }, [jobActive, job?.id, onComplete])
  return { job, active, error, setError, observe:setJob,
    start: async (kind: 'video' | 'image' | 'upscale' | 'cut', request: unknown) => {
      if(submitting.current)return false
      submitting.current=true;setStarting(true);setError('')
      try { setJob(await api<JobSnapshot>(`/jobs/${kind}`, request));return true }
      catch (value) { setError(errorText((value as Error)));return false }
      finally{submitting.current=false;setStarting(false)}
    },
    continueVideo: async (request:VideoContinuationRequest) => {
      if(submitting.current)return false
      submitting.current=true;setStarting(true)
      setError('')
      try { setJob(await api<JobSnapshot>('/jobs/video/continue',request)); return true }
      catch(value) {setError(errorText(value));return false}
      finally{submitting.current=false;setStarting(false)}
    },
    cancel: async () => { if (job) setJob(await api<JobSnapshot>(`/jobs/${job.id}/cancel`, {})) },
  }
}
