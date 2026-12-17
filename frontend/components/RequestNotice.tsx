import {useSyncExternalStore} from 'react'
import {X} from 'lucide-react'
import {t} from '../lib/i18n'
import {getRequestIssue,subscribeRequestIssues,dismissRequestIssue,REQUEST_OPERATIONS} from '../lib/request-status'

export function RequestNotice(){
  const issue=useSyncExternalStore(subscribeRequestIssues,getRequestIssue,getRequestIssue)
  if(!issue)return null
  const operation=t(REQUEST_OPERATIONS[issue.operation])
  const message=issue.kind==='network'?t('앱과 연결하지 못해 {operation} 요청을 완료하지 못했습니다. 다시 시도해 주세요.',{operation}):
    issue.kind==='response'?t('{operation} 응답을 읽지 못했습니다. 다시 시도해 주세요.',{operation}):
    t('{operation} 요청에 실패했습니다. (오류 {status})',{operation,status:issue.status})
  return <div className="app-error request-error" role="alert" data-operation={issue.operation} data-error-kind={issue.kind}>
    <span>{message}{issue.kind==='http'&&issue.detail&&<small className="request-error-detail">{issue.detail}</small>}</span>
    <button className="icon-button" aria-label={t('알림 닫기')} onClick={dismissRequestIssue}><X size={16}/></button>
  </div>
}
