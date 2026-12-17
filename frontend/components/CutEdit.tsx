import {useEffect,useRef,useState} from 'react'
import {Scissors,Upload,FileText,RotateCcw,Square,Play,Search} from 'lucide-react'
import {t,errorText,displayText} from '../lib/i18n'
import {api,cutMediaUrl,type ProjectRecord,type JobSnapshot,type Material} from '../lib/client'
import {type CutRequest,type CutEdit as Edit,type CutRemoval,toggleCut,cutTime} from '../lib/cut-edit'
import {useCutEdit} from '../hooks/useCutEdit'
import {ComposerSplit} from './WorkspacePanes'
import {ResultGallery} from './ResultGallery'
import {CutEditSettings} from './CutEditSettings'
import {mediaRegistry} from '../lib/media-registry'
import {mediaKey} from '../lib/app-operations'

export function CutEdit({project,value,onChange,active,job,onRun,onCancel,selectedAnalysisId,onSelection}:{project:ProjectRecord;value:CutRequest;onChange:(v:CutRequest)=>void;active:boolean;job:JobSnapshot|null;onRun:(v:CutRequest)=>Promise<void>;onCancel:()=>void;selectedAnalysisId?:string;onSelection?:(value:{analysis_id?:string;edit_id?:string;edit_version?:number})=>void}){
  const {inventory,refresh,error,setError}=useCutEdit(project.id,job,project.updated_at)
  const [busy,setBusy]=useState(false),[scriptText,setScriptText]=useState(''),[materials,setMaterials]=useState<Material[]>([])
  const [materialDocument,setMaterialDocument]=useState(''),[analysisId,setAnalysisId]=useState(''),[page,setPage]=useState(0)
  const [undo,setUndo]=useState<CutRemoval[][]>([]),[words,setWords]=useState<{start:number;end:number;text:string;speaker:string;language:string;uncertain?:boolean}[]>([])
  const video=useRef<HTMLVideoElement>(null),sourceFile=useRef<HTMLInputElement>(null),scriptFile=useRef<HTMLInputElement>(null)
  const locked=active||busy,source=inventory.sources.find(s=>s.id===value.source_id)
  const analyses=inventory.analyses.filter(a=>a.source_id===value.source_id&&a.state==='completed')
  const analysis=analyses.find(a=>a.id===analysisId)||analyses.find(a=>a.script_id===(value.script_id||null))
  const edit=inventory.edits.find(e=>e.id===analysis?.edit_id)
  const cuts=edit?.removals||[],results=project.results.filter(r=>r.metadata?.kind==='cut')
  const currentJob=job?.kind==='cut'?job:null
  useEffect(()=>{if(selectedAnalysisId)setAnalysisId(selectedAnalysisId)},[selectedAnalysisId])
  useEffect(()=>{onSelection?.({analysis_id:analysis?.id,edit_id:edit?.id,edit_version:edit?.version})},[analysis?.id,edit?.id,edit?.version,onSelection])
  useEffect(()=>{if(source&&video.current)return mediaRegistry.register(mediaKey(project.id,'cut_source',source.id),video.current)},[project.id,source?.id])
  useEffect(()=>{setUndo([]);setAnalysisId(selectedAnalysisId??'');setPage(0);setWords([])},[value.source_id])
  useEffect(()=>{void api<Material[]>(`/projects/${project.id}/materials`).then(setMaterials).catch(e=>setError(e.message))},[project.id,project.updated_at])
  async function perform(action:()=>Promise<void>){if(locked)return;setBusy(true);setError('');try{await action()}catch(e){setError(displayText(errorText(e)))}finally{setBusy(false)}}
  async function importSource(file?:File){await perform(async()=>{if(!window.genesis)throw Error(t('데스크톱 앱에서 영상을 가져오세요.'));const saved=await window.genesis.importCutSource(project.id,file);if(saved){await refresh();onChange({...value,source_id:saved.id,analysis_id:null,edit_id:null,edit_version:null});setAnalysisId('')}})}
  async function importScript(file?:File){await perform(async()=>{if(!window.genesis)throw Error(t('데스크톱 앱에서 대본 파일을 가져오세요.'));const saved=await window.genesis.importCutScript(project.id,file);if(saved){await refresh();onChange({...value,script_id:saved.id});setAnalysisId('')}})}
  async function saveScript(){await perform(async()=>{const saved=await api<{id:string}>(`/projects/${project.id}/cut/scripts`,{text:scriptText,name:t('직접 입력한 대본')+'.txt'});await refresh();onChange({...value,script_id:saved.id});setScriptText('');setAnalysisId('')})}
  async function saveMaterial(){await perform(async()=>{const [material_id,document_id]=materialDocument.split(':');const saved=await api<{id:string}>(`/projects/${project.id}/cut/scripts`,{material_id,document_id});await refresh();onChange({...value,script_id:saved.id});setAnalysisId('')})}
  async function update(next:CutRemoval[],remember=true){if(!edit)return;await perform(async()=>{await api<Edit>(`/projects/${project.id}/cut/edits/${edit.id}`,{version:edit.version,removals:next},'PUT');if(remember)setUndo(stack=>[...stack,structuredClone(cuts)]);await refresh()})}
  async function undoLast(){const previous=undo.at(-1);if(previous){await update(previous,false);setUndo(stack=>stack.slice(0,-1))}}
  async function inspect(start:number,end:number){if(!analysis)return;video.current&&(video.current.currentTime=start);try{const page=await api<{words:typeof words}>(`/projects/${project.id}/cut/analyses/${analysis.id}/words?start=${Math.max(0,start-2)}&end=${end+2}&limit=100`);setWords(page.words)}catch(e){setError(displayText(errorText(e)))}}
  const phases:Record<string,string>={queued:'작업 준비 중',audio:'음성 준비 중',analyzing:'말소리 분석 중',edit:'편집안 정리 중',rendering:'컷 영상 출력 중',saving:'결과 저장 중',completed:'처리 완료',failed:'처리 실패',cancelling:'취소 처리 중',cancelled:'취소됨'}
  return <div className="generation-page cut-page"><div className="upscale-columns"><section className="composer cut-composer">
    <div className="composer-heading"><p className="eyebrow">{t('KEEP THE GOOD TAKES')}</p><h2>{t('컷 편집')}</h2><p className="muted">{t('불필요한 쉼과 더듬기를 정리하고 좋은 대사를 이어 붙입니다.')}</p></div>
    <label className="stacked-label">{t('원본 영상')}<select aria-label={t('컷 원본 영상')} disabled={locked} value={value.source_id} onChange={e=>onChange({...value,source_id:e.target.value,analysis_id:null,edit_id:null,edit_version:null})}><option value="">{t('영상을 가져오거나 프로젝트 결과를 선택하세요.')}</option>{inventory.sources.map(s=><option key={s.id} value={s.id}>{s.name} · {cutTime(s.duration)}</option>)}</select></label>
    <input ref={sourceFile} hidden type="file" accept="video/*,.mkv,.avi" aria-label={t('컷 영상 파일 선택')} onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void importSource(file)}}/>
    <button className="cut-import" disabled={locked} onClick={()=>void importSource()} onDragOver={e=>{e.preventDefault();e.dataTransfer.dropEffect=locked?'none':'copy'}} onDrop={e=>{e.preventDefault();e.stopPropagation();const file=e.dataTransfer.files[0];if(file)void importSource(file)}}><Upload size={17}/>{t('영상 가져오기')}</button>
    <label className="stacked-label">{t('프로젝트 영상 결과')}<select aria-label={t('컷 프로젝트 결과 선택')} disabled={locked} value="" onChange={e=>{if(e.target.value)void perform(async()=>{const saved=await api<{id:string}>(`/projects/${project.id}/cut/sources`,{result_id:e.target.value});await refresh();onChange({...value,source_id:saved.id});setAnalysisId('')})}}><option value="">{t('결과에서 원본 추가')}</option>{project.results.filter(r=>r.media_type==='video/mp4').map(r=><option key={r.id} value={r.id}>Genesis_{r.id.slice(0,8)} · {String(r.metadata?.duration||r.metadata?.duration_seconds||'')}{t('초')}</option>)}</select></label>
    {source&&<div className="cut-source"><video ref={video} controls preload="metadata" src={cutMediaUrl(project.id,source.id)}/><small>{source.width} × {source.height} · {cutTime(source.duration)} · {source.has_audio?t('음성 포함'):t('음성 없음')}</small></div>}
    <CutEditSettings value={value} inventory={inventory} disabled={locked} onChange={v=>{onChange(v);setAnalysisId('')}}/>
    <details className="cut-script-input"><summary><FileText size={16}/>{t('대본 추가 · 선택사항')}</summary><p className="muted">{t('대본은 참고 자료입니다. 빠진 문장이나 애드리브를 강제로 삭제하지 않습니다.')}</p><textarea aria-label={t('컷 대본 입력')} rows={6} disabled={locked} value={scriptText} onChange={e=>setScriptText(e.target.value)} placeholder={t('대본을 입력하거나 붙여 넣으세요.')}/><div className="cut-inline"><button className="secondary" disabled={locked||!scriptText.trim()} onClick={()=>void saveScript()}>{t('대본 등록')}</button><button className="secondary" disabled={locked} onClick={()=>void importScript()}>{t('TXT·MD 가져오기')}</button></div><input ref={scriptFile} type="file" hidden accept=".txt,.md" aria-label={t('컷 대본 파일 선택')} onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void importScript(file)}}/>
    <select aria-label={t('등록 자료에서 대본 선택')} disabled={locked} value={materialDocument} onChange={e=>setMaterialDocument(e.target.value)}><option value="">{t('등록한 문서에서 선택')}</option>{materials.flatMap(m=>m.files.filter(f=>f.kind==='document').map(f=><option key={m.id+f.id} value={m.id+':'+f.id}>{m.name} / {f.name}</option>))}</select><button className="text-button" disabled={locked||!materialDocument} onClick={()=>void saveMaterial()}>{t('선택 문서를 대본으로 등록')}</button></details>
    <p className="cut-auto-note">{t('언어와 음성 그룹은 자동으로 구분합니다. 애매하거나 말이 겹친 구간은 보존합니다.')}</p>
  </section><ComposerSplit label={t('컷 설정과 결과 폭 조절')}/><section className="results-panel cut-results">
    <div className="results-heading"><span>{t('편집안과 결과')}</span><span>{t('원본 파일은 유지됩니다')}</span></div>
    {currentJob&&<div className="upscale-progress" role="status"><div><strong>{t(phases[currentJob.phase||'queued']||'처리 중')}</strong><span>{Math.round((currentJob.progress||0)*100)}%</span></div><progress max={1} value={currentJob.progress||0}/></div>}
    {inventory.analyses.some(a=>a.source_id===value.source_id&&a.state==='interrupted')&&<p className="cut-info">{t('앱 종료로 중단된 분석이 있습니다. 다시 분석하면 처음부터 처리하며 완료된 편집안은 유지됩니다.')}</p>}
    {analyses.length>0&&<label className="cut-analysis-select">{t('완료된 분석')}<select aria-label={t('컷 분석 선택')} disabled={locked} value={analysis?.id||''} onChange={e=>{setAnalysisId(e.target.value);setUndo([]);setPage(0)}}>{analyses.map(a=><option key={a.id} value={a.id}>{new Date(a.created_at).toLocaleString()} · {String(a.summary.removals||0)}{t('개 구간')}</option>)}</select></label>}
    {edit?<div className="cut-review"><div className="cut-review-heading"><strong>{t('구간 검토')} · v{edit.version}</strong><span>{t('예상 결과')} {cutTime(edit.timeline.at(-1)?.output_end||0)}</span><button className="text-button" disabled={locked||!undo.length} onClick={()=>void undoLast()}><RotateCcw size={14}/>{t('최근 변경 되돌리기')}</button></div>
      <p className="muted">{t('삭제 구간을 누르면 원본 위치와 앞뒤 대사를 확인합니다. 복원한 구간은 다음 출력에 포함됩니다.')}</p>
      {!cuts.length&&<p>{t('확실하게 삭제할 구간을 찾지 못해 원본을 유지합니다.')}</p>}
      {cuts.slice(page*30,(page+1)*30).map((row,n)=>{const index=page*30+n;return <article className={`cut-row ${row.enabled?'':'restored'}`} key={index}><button className="cut-range" onClick={()=>void inspect(row.start,row.end)}><Play size={13}/>{cutTime(row.start)} → {cutTime(row.end)}<small>{t(({silence:'불필요한 쉼',restart:'다시 말한 앞부분',stutter:'더듬기',manual:'직접 편집'} as Record<string,string>)[row.reason]||row.reason)}{row.uncertain?' · '+t('확인 필요'):''}</small></button><button className="secondary" aria-label={t('{index}번 구간 {action}',{index:index+1,action:row.enabled?t('복원'):t('다시 삭제')})} disabled={locked} onClick={()=>void update(toggleCut(edit,index))}>{row.enabled?t('복원'):t('다시 삭제')}</button></article>})}
      {cuts.length>30&&<div className="cut-pagination"><button disabled={page===0} onClick={()=>setPage(p=>p-1)}>{t('이전')}</button><span>{page+1}/{Math.ceil(cuts.length/30)}</span><button disabled={(page+1)*30>=cuts.length} onClick={()=>setPage(p=>p+1)}>{t('다음')}</button></div>}
      {words.length>0&&<div className="cut-transcript">{words.map((w,n)=><button key={n} title={`${cutTime(w.start)} · ${w.speaker} (${t('추정')}) · ${w.language}${w.uncertain?' · '+t('확인 필요'):''}`} onClick={()=>{if(video.current)video.current.currentTime=w.start}}>{w.text}</button>)}</div>}
      <button className="primary cut-render" disabled={locked} onClick={()=>void onRun({...value,operation:'render',analysis_id:edit.analysis_id,edit_id:edit.id,edit_version:edit.version})}><Scissors size={16}/>{t('현재 편집안 출력')}</button>
    </div>:<div className="cut-empty"><Scissors size={34}/><h3>{t('좋은 대사만 자연스럽게')}</h3><p>{t('분석 후 삭제 이유를 확인하거나 자동 편집으로 바로 결과를 만들 수 있습니다.')}</p></div>}
    {results.length>0&&<ResultGallery projectId={project.id} results={results}/>}
    {error&&<p className="inline-error" role="alert">{error}</p>}
  </section></div><footer className="generation-toolbar"><span className="muted">{t('쇼츠·롱폼 · 입력 길이 제한 없음')}</span>{active?<button className="secondary" disabled={currentJob?.state==='cancelling'} onClick={onCancel}><Square size={15}/>{t('작업 취소')}</button>:<div className="cut-inline"><button className="secondary" disabled={locked||!source} onClick={()=>void onRun({...value,operation:'analyze'})}><Search size={16}/>{t('분석만 하기')}</button><button className="primary" disabled={locked||!source} onClick={()=>void onRun({...value,operation:'auto'})}><Scissors size={17}/>{t('자동 편집')}</button></div>}</footer></div>
}
