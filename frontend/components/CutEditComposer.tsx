import {useState} from 'react'
import {X} from 'lucide-react'
import {t,errorText,displayText} from '../lib/i18n'
import type {ProjectRecord,QueueItem} from '../lib/client'
import {cutEntry,defaultCut,type CutRequest} from '../lib/cut-edit'
import {useCutEdit} from '../hooks/useCutEdit'
import {CutEditSettings} from './CutEditSettings'

export function CutEditComposer({project,item,initialValue,onSave,onClose}:{project:ProjectRecord;item:QueueItem|null;initialValue:CutRequest|null;onSave:(v:ReturnType<typeof cutEntry>,id?:string)=>Promise<void>;onClose:()=>void}){
  const [value,setValue]=useState<CutRequest>(()=>structuredClone(item?.kind==='cut'?item.request as CutRequest:initialValue||defaultCut(project.id)))
  const {inventory,error:loadError}=useCutEdit(project.id,null,project.updated_at)
  const [busy,setBusy]=useState(false),[error,setError]=useState('')
  const source=inventory.sources.find(s=>s.id===value.source_id)
  const edits=inventory.edits.filter(e=>e.source_id===value.source_id)
  async function save(){setBusy(true);try{await onSave(cutEntry(value,source),item?.id);onClose()}catch(e){setError(displayText(errorText(e)))}finally{setBusy(false)}}
  return <div className="modal-overlay"><section className="modal upscale-modal" role="dialog" aria-label={t('컷 편집 목록 설정')}><button className="icon-button close" aria-label={t('컷 목록 닫기')} disabled={busy} onClick={onClose}><X size={19}/></button><h2>{t('컷 편집 목록 설정')}</h2><label className="stacked-label">{t('원본 영상')}<select aria-label={t('목록 컷 원본')} disabled={busy} value={value.source_id} onChange={e=>setValue({...value,source_id:e.target.value,operation:'auto',analysis_id:null,edit_id:null,edit_version:null})}><option value="">{t('원본 선택')}</option>{inventory.sources.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label><CutEditSettings value={value} inventory={inventory} disabled={busy} onChange={setValue}/><label className="stacked-label">{t('처리 방식')}<select aria-label={t('컷 목록 처리 방식')} disabled={busy} value={value.operation} onChange={e=>{const operation=e.target.value as CutRequest['operation'],edit=edits[0];setValue({...value,operation,analysis_id:operation==='render'?edit?.analysis_id:null,edit_id:operation==='render'?edit?.id:null,edit_version:operation==='render'?edit?.version:null})}}><option value="auto">{t('자동 편집')}</option><option value="analyze">{t('분석만 하기')}</option><option value="render" disabled={!edits.length}>{t('현재 편집안 출력')}</option></select></label>{value.operation==='render'&&<p className="muted">{t('저장한 편집안 버전을 출력합니다. 편집안이 바뀌면 목록도 다시 저장하세요.')}</p>}{(error||loadError)&&<p className="inline-error" role="alert">{error||loadError}</p>}<footer className="modal-footer"><button className="secondary" disabled={busy} onClick={onClose}>{t('취소')}</button><button className="primary" disabled={busy||!source||(value.operation==='render'&&!value.edit_id)} onClick={()=>void save()}>{t('목록에 저장')}</button></footer></section></div>
}
