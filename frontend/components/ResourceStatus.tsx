import { useEffect, useId, useRef, useState } from 'react'
import { LoaderCircle, Trash2 } from 'lucide-react'
import { api, type ResourceSnapshot } from '../lib/client'
import { formatMemory, formatPercent, formatTemperature, memoryPercent } from '../lib/resource-display'
import { errorText, t, uiText, useUiMessage } from '../lib/i18n'
import { ApiRequestError } from '../lib/request-status'

function MiniMetric({ label, value, temperature }: { label: string; value: number | null | undefined; temperature?: number | null }) {
  const available = typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100
  const percent = available ? value : undefined
  return <span className="resource-mini" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100}
    aria-valuenow={percent} aria-valuetext={formatPercent(percent)} data-available={available}>
    <span className="resource-mini-caption"><span>{label}</span><b>{formatPercent(percent)}</b>
      {typeof temperature === 'number' && formatTemperature(temperature) !== '—' && <small>{formatTemperature(temperature)}</small>}
    </span>
    <span className="resource-mini-track"><span style={{ width: `${percent ?? 0}%` }}/></span>
  </span>
}

export function ResourceStatus({ value, readyLabel = t('준비됨') }: { value: ResourceSnapshot | null; readyLabel?: string }) {
  const host = useRef<HTMLSpanElement>(null)
  const detailsId = useId()
  const [layout, setLayout] = useState({ width: 384, folded: false })
  const [open, setOpen] = useState(false)
  const [pinned, setPinned] = useState(false)
  const [clearing, setClearing] = useState<'memory' | 'vram' | null>(null)
  const [message, setMessage] = useUiMessage()
  async function clearCache(kind: 'memory' | 'vram') {
    if (clearing) return
    setClearing(kind)
    setMessage('')
    setPinned(true)
    setOpen(true)
    try {
      const result = await api<{ cleared: boolean }>(`/system/cache/${kind}`, {})
      setMessage(uiText(kind === 'memory' ? '앱 메모리 캐시를 정리했습니다.'
        : result.cleared ? 'VRAM 캐시를 삭제했습니다.' : '삭제할 VRAM 캐시가 없습니다.'))
    } catch (error) {
      setMessage(error instanceof ApiRequestError
        ? uiText(error.issue.detail || '캐시를 삭제하지 못했습니다. 다시 시도해 주세요.')
        : errorText(error))
    }
    finally { setClearing(null) }
  }
  const cacheButton = (kind: 'memory' | 'vram') => <button type="button" className="resource-cache-button"
    aria-disabled={clearing !== null} aria-busy={clearing === kind}
    aria-label={t(kind === 'memory' ? '메모리 캐시 삭제' : 'VRAM 캐시 삭제')}
    title={t(clearing === kind ? '삭제 중…' : kind === 'memory' ? '앱의 메모리 캐시 삭제' : '앱의 미사용 VRAM 캐시 삭제')}
    onClick={() => void clearCache(kind)}>{clearing === kind
      ? <LoaderCircle size={13} className="spin" aria-hidden="true"/>
      : <Trash2 size={13} aria-hidden="true"/>}</button>
  const stale = !value || value.status === 'stale' || value.status === 'unavailable'
  const gpu = value?.gpus?.find(item => item.adapter_id === value.selected_gpu_id)
  const note = !value ? t('측정 연결 중') : value.status === 'warming_up' ? t('측정 준비 중')
    : value.status === 'stale' ? t('측정 중단') : value.status === 'unavailable' ? t('측정 불가')
      : value.status === 'partial' ? t('일부 측정 불가') : ''
  const cpu = stale ? null : value?.cpu_percent
  const ram = stale ? null : value?.ram_percent
  const gpuUsage = stale ? null : gpu?.utilization_percent
  const vram = stale ? null : memoryPercent(gpu?.dedicated_used_bytes, gpu?.dedicated_total_bytes)
  const gpuTemperature = stale ? null : gpu?.temperature_c
  const unavailableTemperatures = value?.temperature_unavailable ?? []
  const temperature = (reading: unknown, unsupported: string) => {
    const formatted = formatTemperature(stale ? null : reading)
    if (formatted !== '—') return formatted
    return !stale && unavailableTemperatures.includes(unsupported) ? t('온도 지원 안 됨') : t('온도 측정 불가')
  }

  useEffect(() => {
    const element = host.current
    const header = element?.closest<HTMLElement>('.app-header')
    if (!element || !header) return
    const label = header.querySelector<HTMLElement>('.header-status-label')
    const tabs = header.querySelector<HTMLElement>('.generation-tabs')
    const breadcrumb = header.querySelector<HTMLElement>('.breadcrumb')
    const measure = () => {
      const edge = header.getBoundingClientRect().right - (parseFloat(getComputedStyle(header).paddingRight) || 0)
      const currentTabs = header.querySelector<HTMLElement>('.generation-tabs')
      const previous = (currentTabs ?? breadcrumb)?.getBoundingClientRect().right ?? edge - 384
      const available = Math.max(0, Math.floor(edge - previous - 8))
      const folded = available < 300
      const reserved = label?.getBoundingClientRect().width ?? 40
      const width = folded ? Math.max(24, Math.min(reserved, available)) : Math.min(384, available)
      setLayout(current => current.width === width && current.folded === folded ? current : { width, folded })
    }
    measure()
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure)
    for (const target of [header, label, tabs, breadcrumb]) if (target) observer?.observe(target)
    // Opening a project adds tabs to the home header without remounting this component.
    const children = new MutationObserver(measure)
    children.observe(header, { childList: true })
    window.addEventListener('resize', measure)
    return () => { observer?.disconnect(); children.disconnect(); window.removeEventListener('resize', measure) }
  }, [readyLabel])

  useEffect(() => {
    if (!open) return
    const dismiss = (event: PointerEvent) => {
      if (event.target instanceof Node && !host.current?.contains(event.target)) { setOpen(false); setPinned(false) }
    }
    document.addEventListener('pointerdown', dismiss)
    return () => document.removeEventListener('pointerdown', dismiss)
  }, [open])

  return <span ref={host} className={`resource-monitor${layout.folded ? ' is-folded' : ''}`} style={{ width: layout.width }}
    onMouseEnter={() => setOpen(true)} onMouseLeave={() => {
      if (!pinned && !host.current?.contains(document.activeElement)) setOpen(false)
    }} onFocus={() => setOpen(true)} onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) { setOpen(false); setPinned(false) }
    }} onKeyDown={event => { if (event.key === 'Escape') { setOpen(false); setPinned(false); event.stopPropagation() } }}>
    <button type="button" className="resource-monitor-toggle" aria-label={`${t('PC 자원 사용량')} · ${note || readyLabel}`}
      aria-expanded={open} aria-controls={open ? detailsId : undefined} aria-haspopup="dialog"
      title={`${note || readyLabel} · ${t('PC 자원 사용량')}`} onClick={() => { setPinned(!pinned); setOpen(!pinned) }}>
      <span className="resource-monitor-state" data-live={value?.status === 'ready' || value?.status === 'partial'}>
        <span className="resource-monitor-dot"/>
      </span>
      {layout.folded && <span className="resource-monitor-folded-label">PC <span aria-hidden="true">▥</span></span>}
    </button>
    {!layout.folded && <span className="resource-monitor-meters">
      <MiniMetric label="CPU" value={cpu}/><MiniMetric label="GPU" value={gpuUsage} temperature={gpuTemperature}/>
      <MiniMetric label="RAM" value={ram}/>{cacheButton('memory')}
      <MiniMetric label="VRAM" value={vram}/>{cacheButton('vram')}
    </span>}
    {open && <span id={detailsId} className="resource-monitor-details" role="dialog" aria-label={t('PC 자원 사용량')}>
      <strong className="resource-monitor-heading">{t('PC 전체')}<small>{readyLabel}</small></strong>
      <span className="resource-monitor-detail-row"><strong>CPU</strong><b>{formatPercent(cpu)}</b>
        <small>{temperature(value?.cpu_temperature_c, 'cpu_temperature_unsupported')}</small></span>
      <span className="resource-monitor-detail-row"><strong>RAM</strong><b>{formatPercent(ram)}</b>
        <span>{formatMemory(stale ? null : value?.ram_used_bytes)} / {formatMemory(value?.ram_total_bytes)}</span>
        <small>{temperature(value?.ram_temperature_c, 'ram_temperature_unsupported')}</small></span>
      <span className="resource-monitor-detail-row"><strong title={gpu?.name || t('NVIDIA GPU 확인 불가')}>GPU</strong><b>{formatPercent(gpuUsage)}</b>
        <small>{temperature(gpuTemperature, 'gpu_temperature_unsupported')}</small></span>
      <span className="resource-monitor-detail-row"><strong>VRAM</strong><b>{formatPercent(vram)}</b>
        <span>{t('전용')} {formatMemory(stale ? null : gpu?.dedicated_used_bytes)} / {formatMemory(gpu?.dedicated_total_bytes)}</span>
        <span>{t('공유')} {formatMemory(stale ? null : gpu?.shared_used_bytes)} / {formatMemory(gpu?.shared_limit_bytes)}</span>
        <small>{temperature(gpu?.memory_temperature_c, 'vram_temperature_unsupported')}</small></span>
      {gpu?.name && <span className="resource-monitor-device">{gpu.name}</span>}
      <span className="resource-monitor-footnote">{note || t('온도는 확인 가능한 센서만 표시합니다')}</span>
      {layout.folded && <span className="resource-cache-actions">{cacheButton('memory')}{cacheButton('vram')}</span>}
      <span className="resource-cache-message" role="status" aria-live="polite">{clearing ? t('삭제 중…') : message}</span>
    </span>}
  </span>
}
