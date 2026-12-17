import { getLanguage, t } from '../lib/i18n'
import { ArrowUpRight, Film, Plus, Trash2 } from 'lucide-react'
import { resultUrl, type ProjectRecord } from '../lib/client'

export function ProjectCards({ projects, onOpen, onNew, onDelete, disabled=false }: { projects: ProjectRecord[]; onOpen: (project: ProjectRecord) => void; onNew: () => void;onDelete:(project:ProjectRecord)=>void;disabled?:boolean }) {
  return <div className="project-grid"><button className="new-project-card" onClick={onNew}><div><Plus size={25}/></div><strong>{t("새 프로젝트")}</strong><span>{t("다음 아이디어를 시작하세요")}</span></button>
    {projects.map((project,index) => <article className="project-card" key={project.id}><button className="project-open" disabled={disabled} onClick={() => onOpen(project)}><div className={`project-cover cover-${index%3}`}>
      {project.results?.length&&project.results[0].media_type.startsWith('image')?<img src={resultUrl(project.id,project.results[0].id)} alt=""/>:<><span className="cover-line"/><Film size={30}/></>}
      <span className="result-count">{t("{count}개 결과",{count:project.results?.length||0})}</span></div><div className="project-caption"><strong>{project.name}</strong><ArrowUpRight size={19}/><span>{new Date(project.updated_at).toLocaleDateString(getLanguage()==='ko'?'ko-KR':'en-US')}</span></div></button><button className="icon-button project-delete-card" disabled={disabled} aria-label={t("{0} 프로젝트 삭제",{0:project.name})} title={t("프로젝트 삭제")} onClick={()=>onDelete(project)}><Trash2 size={16}/></button></article>)}
  </div>
}
