import {LoaderCircle} from 'lucide-react'
import {t} from '../lib/i18n'

export function ProjectLoading({percent,name}:{percent:number;name?:string}){
  const value=Math.max(0,Math.min(100,Math.round(percent)))
  return <div className="project-loading-panel" role="status" aria-live="polite">
    <div className="project-loading-label"><LoaderCircle size={18} aria-hidden="true"/><strong>{t('프로젝트 로딩 중')}</strong><span>{value}%</span></div>
    <progress aria-label={t('프로젝트 로딩 중')} max={100} value={value}/>
    <div className="project-loading-name">{name||t('목록을 불러오는 중')}</div>
  </div>
}
