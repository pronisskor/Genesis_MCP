import { t, errorText, useUiMessage } from '../lib/i18n'
import { useState } from 'react'
import { X,Trash2 } from 'lucide-react'
import type { ProjectRecord } from '../lib/client'

export function DeleteProjectDialog({project,onDelete,onClose}:{project:ProjectRecord;onDelete:(project:ProjectRecord)=>Promise<void>;onClose:()=>void}){
  const [busy,setBusy]=useState(false),[error,setError]=useUiMessage()
  async function remove(){if(busy)return;setBusy(true);setError('');try{await onDelete(project)}catch(e){setError(errorText((e as Error)))}finally{setBusy(false)}}
  return <div className="modal-overlay"><section className="modal small-modal project-delete-dialog" role="dialog" aria-modal="true" aria-labelledby="delete-project-title"><button className="icon-button close" disabled={busy} aria-label={t("프로젝트 삭제 닫기")} onClick={onClose}><X size={19}/></button><p className="eyebrow">{t("PROJECT")}</p><h2 id="delete-project-title">{t("프로젝트를 삭제할까요?")}</h2><p className="delete-project-name">{project.name}</p><p className="muted">{t("이 프로젝트의 대화와 기억, 생성 목록, 앱에 보관한 사진과 생성 결과가 함께 삭제됩니다. 삭제한 내용은 되돌릴 수 없습니다.")}</p><p className="hint">{t("공용 레퍼런스, 원본 사진과 외부 폴더에 따로 저장한 결과는 유지됩니다.")}</p>{error&&<p className="error-text" role="alert">{error}</p>}<footer className="modal-footer"><button className="secondary" disabled={busy} onClick={onClose}>{t("취소")}</button><button className="primary danger-button" disabled={busy} onClick={()=>void remove()}><Trash2 size={16}/>{busy?t("삭제 중…"):t("프로젝트 삭제")}</button></footer></section></div>
}
