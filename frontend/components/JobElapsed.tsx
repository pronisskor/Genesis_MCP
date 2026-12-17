import { useEffect, useRef, useState } from 'react'
import type { JobSnapshot } from '../lib/client'
import { ElapsedClock, formatDuration } from '../lib/generation-time'
import { t } from '../lib/i18n'

export function JobElapsed({ job }: { job: JobSnapshot }) {
  const clock = useRef(new ElapsedClock())
  const [, tick] = useState(0)
  clock.current.observe(job, performance.now())
  useEffect(() => {
    if (['completed', 'failed', 'cancelled'].includes(job.state || '')) return
    const timer = window.setInterval(() => tick(value => value + 1), 1000)
    return () => window.clearInterval(timer)
  }, [job.id, job.state])
  const duration = formatDuration(clock.current.seconds(performance.now()))
  return <span className="job-elapsed" aria-label={t('작업 경과시간')}>{t('경과')} {duration ?? '—'}</span>
}
