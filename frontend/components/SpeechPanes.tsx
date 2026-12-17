import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'

const layoutKey = 'minigene.speech.panes.v1'
const defaults = [40, 66] as const
function saved(): [number, number] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(layoutKey) || 'null')
    if (Array.isArray(value) && value.length === 2 && value.every(n => typeof n === 'number' && Number.isFinite(n)) && value[0] > 0 && value[0] < value[1] && value[1] < 100) return [value[0], value[1]]
  } catch { /* Use the default widths when storage is unavailable. */ }
  return [...defaults]
}
function clamp(value: number, min: number, max: number) { return Math.min(max, Math.max(min, value)) }

export function SpeechPanes({ left, center, right, labels }: { left: ReactNode; center: ReactNode; right: ReactNode; labels: [string, string] }) {
  const container = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0), [layout, setLayout] = useState(saved)
  const [dragging, setDragging] = useState<number | null>(null)
  const available = Math.max(width - 18, 810)
  const first = clamp(layout[0], 300 / available * 100, 100 - 510 / available * 100)
  const second = clamp(layout[1], first + 230 / available * 100, 100 - 280 / available * 100)
  const boundaries = [first, second]
  useEffect(() => {
    const element = container.current!
    const observer = new ResizeObserver(() => setWidth(element.clientWidth))
    observer.observe(element)
    setWidth(element.clientWidth)
    return () => observer.disconnect()
  }, [])
  useEffect(() => { try { localStorage.setItem(layoutKey, JSON.stringify(layout)) } catch { /* Widths still work for this session. */ } }, [layout])
  function change(index: number, value: number) {
    setLayout(index === 0 ? [clamp(value, 300 / available * 100, second - 230 / available * 100), second]
      : [first, clamp(value, first + 230 / available * 100, 100 - 280 / available * 100)])
  }
  const style = { gridTemplateColumns: `${first / 100 * available}px 9px ${(second - first) / 100 * available}px 9px minmax(0, 1fr)` } as CSSProperties
  function handle(index: number) {
    const min = index === 0 ? 300 / available * 100 : first + 230 / available * 100
    const max = index === 0 ? second - 230 / available * 100 : 100 - 280 / available * 100
    return <div className="speech-splitter" role="separator" aria-orientation="vertical" aria-label={labels[index]} tabIndex={0}
      aria-valuenow={Math.round(boundaries[index])} aria-valuemin={Math.round(min)} aria-valuemax={Math.round(max)}
      onDoubleClick={() => setLayout([...defaults])}
      onPointerDown={event => { if (event.button !== 0) return; event.preventDefault(); setDragging(index); event.currentTarget.setPointerCapture(event.pointerId) }}
      onPointerMove={event => { if (dragging === index && container.current) change(index, (event.clientX - container.current.getBoundingClientRect().left - (index === 1 ? 9 : 0)) / available * 100) }}
      onPointerUp={event => { setDragging(null); if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId) }}
      onPointerCancel={() => setDragging(null)} onLostPointerCapture={() => setDragging(null)}
      onKeyDown={event => { const n = event.key === 'Home' ? min : event.key === 'End' ? max : event.key === 'ArrowLeft' ? boundaries[index] - 2 : event.key === 'ArrowRight' ? boundaries[index] + 2 : null; if (n !== null) { event.preventDefault(); change(index, n) } }}><span/></div>
  }
  return <div ref={container} className={`speech-panes${width > 0 && width < 850 ? ' speech-stacked' : ''}${dragging !== null ? ' speech-resizing' : ''}`} style={style}>
    <div className="speech-column speech-main">{left}</div>{handle(0)}
    <div className="speech-column speech-library">{center}</div>{handle(1)}
    <div className="speech-column speech-output">{right}</div>
  </div>
}
