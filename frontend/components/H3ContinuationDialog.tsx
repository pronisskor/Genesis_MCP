import {useEffect, useRef, useState, type FormEvent} from 'react'
import {Film, X} from 'lucide-react'
import {api, type MediaInfo, type ResultRecord, type VideoContinuationRequest} from '../lib/client'
import {resultName} from '../lib/generation-time'
import {t} from '../lib/i18n'

export function H3ContinuationDialog({projectId, result, duration, onClose, onSubmit}: {
  projectId: string
  result: ResultRecord
  duration: number
  onClose: () => void
  onSubmit: (request: VideoContinuationRequest) => Promise<boolean>
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const busy = useRef(false)
  const [info, setInfo] = useState<MediaInfo|null>(null)
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [seed] = useState(() => crypto.getRandomValues(new Uint32Array(1))[0])

  useEffect(() => {
    let live = true
    const element = dialog.current
    const previous = document.activeElement as HTMLElement|null
    element?.showModal()
    element?.querySelector('textarea')?.focus()
    void api<MediaInfo>(`/projects/${projectId}/video/continuation/${result.id}`)
      .then(value => { if (live) setInfo(value) })
      .catch(value => { if (live) setError((value as Error).message) })
    return () => { live = false; element?.close(); previous?.focus() }
  }, [projectId, result.id])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!info || busy.current) return
    const values = new FormData(event.currentTarget)
    const prompt = String(values.get('prompt') ?? '')
    const requestedSeed = Number(values.get('seed'))
    if (!prompt.trim() || !Number.isSafeInteger(requestedSeed) || requestedSeed < 0) {
      setError(t('프롬프트와 시드를 확인하세요.'))
      return
    }
    busy.current = true
    setSubmitting(true)
    setError('')
    try {
      const accepted = await onSubmit({project_id: projectId, source_result_id: result.id, prompt,
        duration_seconds: Number(values.get('duration')), seed: requestedSeed, negative_prompt: '', sampler: 'euler'})
      if (accepted) onClose()
      else setError(t('생성을 시작하지 못했습니다. 설정과 생성 상태를 확인하세요.'))
    } catch (value) {
      setError((value as Error).message)
    } finally {
      busy.current = false
      setSubmitting(false)
    }
  }

  return <dialog ref={dialog} className="modal continuation-modal h3-continuation-modal" aria-labelledby="h3-continuation-title"
    onCancel={event => { event.preventDefault(); if (!busy.current) onClose() }}>
    <form onSubmit={event => void submit(event)}>
      <button type="button" className="icon-button close" aria-label={t('닫기')} disabled={submitting} onClick={onClose}><X size={18}/></button>
      <h2 id="h3-continuation-title"><Film size={20}/>{t('이어서 만들기')} · MiniMax H3</h2>
      <p className="muted">{t('마지막 화면을 참조해 MiniMax H3로 새 장면을 만들고 원본 영상에 연결합니다.')}
        {' '}{t('프롬프트에서 마지막 화면은 {0}로 참조할 수 있습니다.', {0: '<Picture 1>'})}</p>
      <div className="continuation-source"><strong>{resultName(result.path, result.metadata)}</strong>
        <span>{info ? `${info.width} × ${info.height} · ${info.fps} FPS` : t('원본 확인 중')}</span></div>
      <label className="stacked-label" htmlFor="h3-continuation-prompt">{t('긍정 프롬프트')}</label>
      <textarea id="h3-continuation-prompt" name="prompt" rows={5} required disabled={submitting}/>
      <div className="continuation-controls">
        <label>{t('추가 영상 길이')}<input name="duration" type="number" min={5} max={15} step="any" required
          defaultValue={Math.max(5, Math.min(15, duration))} disabled={submitting}/><small>{t('초')}</small></label>
        <label>{t('시드')}<input name="seed" type="text" inputMode="numeric" pattern="[0-9]+" required defaultValue={seed} disabled={submitting}/></label>
      </div>
      {error && <p className="error-text" role="alert">{error}</p>}
      <footer className="modal-footer">
        <button type="button" className="secondary" disabled={submitting} onClick={onClose}>{t('취소')}</button>
        <button type="submit" className="primary" disabled={!info || submitting}>{t(submitting ? '요청 처리 중…' : '생성하고 연결')}</button>
      </footer>
    </form>
  </dialog>
}
