import { t, errorText, useUiMessage } from '../lib/i18n'
import { useState } from 'react'
import { X } from 'lucide-react'
import type { MediaInfo, ProjectRecord, QueueItem, UpscaleRequest } from '../lib/client'
import { defaultUpscale, upscaleEntry, upscaleError } from '../lib/upscale'
import { UpscaleSettings, type UpscaleSourcesProps } from './UpscaleSettings'

export function UpscaleComposer({ project, item, initialValue, sources, onImport, onSave, onClose, onPhotoImport, onReference,onReferenceSelection }: { project: ProjectRecord; item: QueueItem | null; initialValue: UpscaleRequest | null; sources: MediaInfo[]; onImport: (file?: File) => Promise<MediaInfo | null>; onSave: (entry: ReturnType<typeof upscaleEntry>, id?: string) => Promise<void>; onClose: () => void } & UpscaleSourcesProps) {
  const [value, setValue] = useState<UpscaleRequest>(() => item?.kind === 'upscale' ? structuredClone(item.request) as UpscaleRequest : initialValue ? structuredClone(initialValue) : { ...defaultUpscale(project.id), ...project.requests.upscale })
  const [busy, setBusy] = useState(false), [error, setError]=useUiMessage()
  const source = sources.find(s => s.id === value.source_id)
  async function save() { if (busy) return; setBusy(true); setError(''); try { await onSave(upscaleEntry(value, source), item?.id); onClose() } catch (e) { setError(errorText((e as Error))) } finally { setBusy(false) } }
  return <div className="modal-overlay"><section className="modal upscale-modal" role="dialog" aria-label={t("업스케일 목록 설정")}><button className="icon-button close" disabled={busy} aria-label={t("업스케일 목록 닫기")} onClick={onClose}><X size={19}/></button><p className="eyebrow">{t("PREPARE YOUR NEXT DETAIL")}</p><h2>{item ? t("업스케일 항목 수정") : t("업스케일 목록에 추가")}</h2><UpscaleSettings onReferenceSelection={onReferenceSelection} value={value} sources={sources} disabled={busy} onChange={setValue} onImport={onImport} onPhotoImport={onPhotoImport} onReference={onReference}/>{error && <p className="inline-error" role="alert">{error}</p>}<footer className="modal-footer"><button className="secondary" disabled={busy} onClick={onClose}>{t("취소")}</button><button className="primary" disabled={busy || !!upscaleError(value, source)} onClick={() => void save()}>{busy ? t("저장 중…") : item ? t("수정 저장") : t("목록에 저장")}</button></footer></section></div>
}
