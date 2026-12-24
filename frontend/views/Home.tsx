import { t } from '../lib/i18n'
import { ArrowRight, Plus } from 'lucide-react'
import type { ProjectRecord } from '../lib/client'
import { ProjectCards } from '../components/ProjectCards'

export function Home({ projects, onOpen, onNew, onDelete, disabled, loading }: { projects: ProjectRecord[]; onOpen: (project: ProjectRecord) => void; onNew: () => void;onDelete:(project:ProjectRecord)=>void;disabled?:boolean;loading?:boolean }) {
  return <div className="home-page"><div className="home-intro"><div><p className="eyebrow">{t("A SPACE FOR YOUR IDEAS")}</p><h1>{t("상상에서, 장면으로.")}</h1><p>{t("이미지와 비디오를 만들고, 프로젝트마다 모아두세요.")}</p></div><button className="primary" onClick={onNew}><Plus size={17}/>{t("새 프로젝트")}</button></div>
    <div className="home-banner"><div><span className="banner-tag">{t("GENESIS STUDIO")}</span><h2>{t("당신의 다음 장면을")}<br/>{t("여기서 시작하세요.")}</h2><button onClick={onNew}>{t("새롭게 만들기")}<ArrowRight size={17}/></button></div><div className="banner-art"><div/><div/><div/><span>{t("G")}</span></div></div>
    <div className="section-heading"><h2>{t("내 프로젝트")}</h2><span>{loading?t('목록을 불러오는 중'):t("{count}개 프로젝트",{count:projects.length})}</span></div>
    {!loading&&<ProjectCards projects={projects} onOpen={onOpen} onNew={onNew} onDelete={onDelete} disabled={disabled}/>}
  </div>
}
