import { useEffect, useId, useRef } from 'react'
import { FilePenLine, Play, RotateCcw, Square, Trash2, X } from 'lucide-react'
import { ages, deliveryStyles, genders, voiceTypes } from '../lib/speech'
import { speechQueueCounts, type SpeechClip, type SpeechQueueFilter, type SpeechQueueItem, type SpeechQueueSnapshot } from '../lib/speech-queue'

export function SpeechQueue({ queue, clips, filter, english, blocked, pendingAction, error, onFilter, onClose, onLoad, onStart, onStop, onRemove, onClear, onRemoveOutput }: {
  queue: SpeechQueueSnapshot; clips: SpeechClip[]; filter: SpeechQueueFilter; english: boolean; blocked: boolean; pendingAction: boolean; error: string | null
  onFilter: (value: SpeechQueueFilter) => void; onClose: () => void; onLoad: (item: SpeechQueueItem) => void
  onStart: (ids?: string[]) => void; onStop: () => void; onRemove: (id: string) => void
  onClear: () => void; onRemoveOutput: (id: string) => void
}) {
  const tr = (ko: string, en: string) => english ? en : ko, language = english ? 1 : 0
  const dialog = useRef<HTMLElement>(null), heading = useId()
  const counts = speechQueueCounts(queue, clips), active = queue.state !== 'idle'
  const labels = { pending: tr('대기', 'Waiting'), running: tr('생성 중', 'Generating'), completed: tr('완료', 'Complete'), failed: tr('실패', 'Failed'), cancelled: tr('중지됨', 'Stopped') }
  const tabs: [SpeechQueueFilter, string][] = [['all', tr('생성 목록', 'Generation list')], ['pending', tr('생성대기', 'Waiting')], ['completed', tr('생성완료', 'Completed')]]
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    dialog.current?.querySelector<HTMLButtonElement>('button')?.focus()
    return () => previous?.focus()
  }, [])
  return <div className="speech-queue-overlay" onClick={event => { if (event.target === event.currentTarget) onClose() }}>
    <section ref={dialog} className="speech-queue-dialog" role="dialog" aria-modal="true" aria-labelledby={heading} onKeyDown={event => {
      if (event.key === 'Escape') { event.preventDefault(); onClose() }
      if (event.key !== 'Tab') return
      const controls = [...event.currentTarget.querySelectorAll<HTMLElement>('button:not(:disabled), [href], [tabindex="0"]')]
      const first = controls[0], last = controls.at(-1)
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
    }}>
      <header><h2 id={heading}>{tr('생성 목록', 'Generation list')}</h2><button className="icon-button" onClick={onClose} aria-label={tr('생성 목록 닫기', 'Close generation list')}><X size={19}/></button></header>
      <div className="speech-queue-tabs" role="tablist" aria-label={tr('생성 상태', 'Generation status')}>{tabs.map(([key, label]) => <button key={key} role="tab" aria-selected={filter === key} onClick={() => onFilter(key)}>{label}<span>{counts[key]}</span></button>)}</div>
      <div className="speech-queue-items" role="tabpanel" aria-label={tabs.find(([key]) => key === filter)?.[1]}>
        {queue.items.filter(item => filter === 'all' || (filter === 'completed' ? item.state === 'completed' : item.state !== 'completed')).map(item => {
          const request = item.request
          return <article key={item.id} className="speech-queue-item" data-state={item.state} data-queue-id={item.id}>
            <div className="speech-queue-item-heading"><strong>{labels[item.state]}</strong><small>{new Date(item.created_at).toLocaleString(english ? 'en' : 'ko')}</small></div>
            <p>{request.text}</p><small>{[genders[request.gender]?.[language], ages[request.age]?.[language], voiceTypes[request.voice_type]?.[language], deliveryStyles[request.style_preset]?.[language]].filter(Boolean).join(' · ')}</small>
            {item.error && <p className="speech-error">{item.error}</p>}
            <div className="speech-queue-row-actions"><button className="secondary" disabled={blocked} onClick={() => onLoad(item)}><FilePenLine size={14}/>{tr('불러오기', 'Load')}</button>
              {(item.state === 'failed' || item.state === 'cancelled') && <button className="secondary" disabled={blocked || active || pendingAction} onClick={() => onStart([item.id])}><RotateCcw size={14}/>{tr('다시 생성', 'Retry')}</button>}
              <button className="icon-button" disabled={active || item.state === 'running' || pendingAction} aria-label={tr('목록에서 삭제', 'Remove from list')} onClick={() => onRemove(item.id)}><Trash2 size={15}/></button></div>
          </article>
        })}
        {filter !== 'pending' && counts.historic.map(clip => <article key={clip.id} className="speech-queue-item" data-state="completed"><div className="speech-queue-item-heading"><strong>{labels.completed}</strong><small>{new Date(clip.created_at).toLocaleString(english ? 'en' : 'ko')}</small></div><p>{clip.text}</p><button className="icon-button" disabled={active || pendingAction} onClick={() => onRemoveOutput(clip.id)} aria-label={tr('목록에서 삭제','Remove from list')}><Trash2 size={15}/></button></article>)}
        {counts[filter] === 0 && <p className="speech-empty">{tr('목록이 비어 있습니다.', 'The list is empty.')}</p>}
      </div>
      {error && <p className="speech-error" role="alert">{error}</p>}
      <footer><button className="secondary" disabled={active || pendingAction || counts[filter] === 0} onClick={onClear}><Trash2 size={15}/>{tr('전체 삭제','Delete all')}</button>{active ? <button className="secondary" disabled={queue.state === 'stopping' || pendingAction} onClick={onStop}><Square size={15}/>{queue.state === 'stopping' ? tr('중지 중…', 'Stopping…') : tr('목록 중지', 'Stop queue')}</button>
        : <button className="primary" disabled={blocked || pendingAction || !queue.items.some(item => item.state === 'pending')} onClick={() => onStart()}><Play size={15}/>{tr('순서대로 생성', 'Generate in order')}</button>}</footer>
    </section>
  </div>
}
