import {useEffect,useRef,useState} from 'react'
import {Music2,Play,Square,Download,FolderOpen,Plus,Trash2,LoaderCircle} from 'lucide-react'
import {defaultMusic,musicApi,musicAudioUrl,musicPhases,type MusicRequest,type MusicJob,type MusicResult,type MusicHealth,type MusicQueue} from '../lib/music'

function MusicAudio({project,id}:{project:string;id:string}){
 const [url,setUrl]=useState('')
 useEffect(()=>{let live=true;void musicAudioUrl(project,id).then(v=>{if(live)setUrl(v)});return()=>{live=false}},[project,id])
 return url?<audio controls preload="none" src={url} aria-label="생성한 노래 듣기"/>:null
}
export function Music({projectId,visible,onBusy}:{projectId:string;visible:boolean;onBusy?:(busy:boolean)=>void}){
 const draftKey='minigene.music.draft.'+projectId,jobKey='minigene.music.job.'+projectId
 const [draft,setDraft]=useState<MusicRequest>(()=>{try{return {...defaultMusic(projectId),...JSON.parse(localStorage.getItem(draftKey)??'{}'),project_id:projectId}}catch{return defaultMusic(projectId)}})
 const [health,setHealth]=useState<MusicHealth|null>(null),[job,setJob]=useState<MusicJob|null>(null),[results,setResults]=useState<MusicResult[]>([])
 const [queue,setQueue]=useState<MusicQueue>({items:[],state:'idle',current_job:null}),[error,setError]=useState(''),[submitting,setSubmitting]=useState(false)
 const jobId=useRef<string|null>(sessionStorage.getItem(jobKey)),mounted=useRef(true),polling=useRef(false)
 const busy=!!job&&['running','cancelling'].includes(job.state)||queue.state!=='idle'
 useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;onBusy?.(false)}},[])
 useEffect(()=>{localStorage.setItem(draftKey,JSON.stringify(draft))},[draft,draftKey])
 useEffect(()=>{onBusy?.(busy||!!health?.active)},[busy,health?.active,onBusy])
 useEffect(()=>{
  let live=true
  async function poll(){
   if(polling.current)return;polling.current=true
   try{
    const [h,q,r]=await Promise.all([musicApi<MusicHealth>('/music/health'),musicApi<MusicQueue>(`/projects/${projectId}/music/queue`),musicApi<MusicResult[]>(`/projects/${projectId}/music/results`)])
    if(!live)return
    setHealth(h);setQueue(q);setResults(r)
    const id=q.current_job??jobId.current
    if(id){const value=await musicApi<MusicJob>('/music/jobs/'+id);if(live){setJob(value);if(!['running','cancelling'].includes(value.state)){jobId.current=null;sessionStorage.removeItem(jobKey)}}}
   }catch(e){if(live&&visible)setError((e as Error).message)}finally{polling.current=false}
  }
  void poll();const timer=setInterval(()=>void poll(),1000)
  return()=>{live=false;clearInterval(timer)}
 },[projectId,visible])
 const change=(patch:Partial<MusicRequest>)=>setDraft(v=>({...v,...patch}))
 async function act(run:()=>Promise<unknown>){setError('');try{await run()}catch(e){if(mounted.current)setError((e as Error).message)}}
 async function generate(){
  if(submitting||busy||!draft.caption.trim())return
  setSubmitting(true);setError('')
  try{const value=await musicApi<MusicJob>('/music/generate',draft);jobId.current=value.id;sessionStorage.setItem(jobKey,value.id);setJob(value)}
  catch(e){setError((e as Error).message)}finally{setSubmitting(false)}
 }
 async function save(id:string,kind:'wav'|'mp3'){if(!window.genesis?.saveMusic)throw Error('앱을 다시 실행한 뒤 저장해 주세요.');await window.genesis.saveMusic(projectId,id,kind)}
 const pending=queue.items.filter(v=>v.state==='pending').length
 return <div className="music-view" aria-label="노래 생성">
  <div className="music-intro"><div className="music-mark"><Music2 size={25}/></div><div><h2>어떤 노래를 만들까요?</h2><p>느낌과 가사를 적으면, 나만의 노래가 완성돼요.</p></div></div>
  <div className="music-columns"><section className="music-form">
   <label className="stacked-label" htmlFor="music-caption">노래 느낌</label>
   <textarea id="music-caption" className="prompt-input" placeholder="예: 따뜻한 어쿠스틱 발라드, 잔잔한 피아노와 부드러운 여성 목소리" maxLength={2000} value={draft.caption} onChange={e=>change({caption:e.target.value})}/>
   <div className="music-lyrics-heading"><label className="stacked-label" htmlFor="music-lyrics">가사 <span>선택</span></label><label className="music-check"><input type="checkbox" checked={draft.instrumental} onChange={e=>change({instrumental:e.target.checked})}/>연주곡으로 만들기</label></div>
   <textarea id="music-lyrics" className="prompt-input music-lyrics" placeholder={'노래로 부를 가사를 적어 주세요.\n가사를 비우면 연주곡으로 만들어요.'} maxLength={8000} disabled={draft.instrumental} value={draft.lyrics} onChange={e=>change({lyrics:e.target.value})}/>
   <div className="music-length"><label htmlFor="music-duration">노래 길이</label><select id="music-duration" value={draft.duration_seconds} onChange={e=>change({duration_seconds:Number(e.target.value)})}><option value={10}>10초</option><option value={30}>30초</option><option value={60}>1분</option><option value={120}>2분</option></select></div>
   <details className="music-settings"><summary>더 설정하기</summary><div className="music-settings-grid">
    <label>가사 언어<select value={draft.language} onChange={e=>change({language:e.target.value as MusicRequest['language']})}><option value="ko">한국어</option><option value="en">영어</option><option value="ja">일본어</option><option value="zh">중국어</option><option value="unknown">기타</option></select></label>
    <label>빠르기 (BPM)<input type="number" min={10} max={300} value={draft.bpm} onChange={e=>change({bpm:Number(e.target.value)})}/></label>
    <label>조성<select value={draft.keyscale} onChange={e=>change({keyscale:e.target.value})}>{['C','C#','D','Eb','E','F','F#','G','Ab','A','Bb','B'].flatMap(root=>['major','minor'].map(mode=><option key={root+' '+mode}>{root+' '+mode}</option>))}</select></label>
    <label>박자<select value={draft.timesignature} onChange={e=>change({timesignature:e.target.value as MusicRequest['timesignature']})}>{['2','3','4','6'].map(v=><option key={v}>{v}</option>)}</select></label>
    <label>시드 <small>비우면 자동</small><input type="text" inputMode="numeric" value={draft.seed??''} placeholder="자동" onChange={e=>{if(/^\d*$/.test(e.target.value))change({seed:e.target.value===''?null:Number(e.target.value)})}}/></label>
   </div></details>
   {health&&!health.ready&&<div className="music-setup"><p>{health.setup.active?'노래 모델을 준비하고 있어요. 처음 한 번만 필요해요.':'노래 생성에 필요한 모델을 준비해 주세요.'}</p>{health.setup.active?<><progress max={1} value={health.setup.progress}/><button className="secondary" onClick={()=>void act(()=>musicApi('/music/setup/cancel',{}))}>준비 중지</button></>:<button className="secondary" onClick={()=>void act(()=>musicApi('/music/setup',{}))}>노래 모델 준비</button>}{health.setup.error&&<p role="alert">{health.setup.error}</p>}</div>}
   {error&&<p className="music-error" role="alert">{error}</p>}
   {job&&<section className={'music-progress '+job.state} aria-live="polite"><strong>{musicPhases[job.phase]??musicPhases[job.state]??'노래를 준비하고 있어요'}</strong>{['running','cancelling'].includes(job.state)&&<><progress max={1} value={job.progress}/><span>{Math.round(job.progress*100)}%</span></>}{job.error&&<p role="alert">{job.error}</p>}</section>}
   <div className="music-actions"><button className="secondary" disabled={!draft.caption.trim()||submitting} onClick={()=>void act(async()=>{setQueue(await musicApi<MusicQueue>(`/projects/${projectId}/music/queue`,draft))})}><Plus size={15}/>목록에 추가</button>
    {busy?<button className="primary music-stop" disabled={job?.state==='cancelling'||queue.state==='stopping'} onClick={()=>void act(async()=>{if(queue.state!=='idle')setQueue(await musicApi<MusicQueue>(`/projects/${projectId}/music/queue/stop`,{}));else if(job)setJob(await musicApi<MusicJob>('/music/jobs/'+job.id+'/cancel',{}))})}><Square size={15}/>생성 중지</button>:<button className="primary" disabled={!draft.caption.trim()||!health?.ready||health?.busy||submitting} onClick={()=>void generate()}>{submitting?<LoaderCircle size={16} className="music-spin"/>:<Music2 size={16}/>}노래 생성</button>}
   </div>
   {health?.busy&&!busy&&<p className="music-hint">다른 생성 작업이 끝나면 노래를 만들 수 있어요.</p>}
   <details className="music-queue"><summary>생성 목록 <span>{pending}곡 대기</span></summary><div className="music-queue-actions">{queue.state==='idle'?<button className="secondary" disabled={!pending||health?.busy||!health?.ready} onClick={()=>void act(async()=>setQueue(await musicApi<MusicQueue>(`/projects/${projectId}/music/queue/start`,{})))}><Play size={14}/>목록 생성</button>:<span>목록을 생성하고 있어요</span>}</div>{queue.items.map(row=><div className="music-queue-row" key={row.id}><div><strong>{row.request.caption}</strong><small>{row.request.duration_seconds}초 · {({pending:'대기',running:'생성 중',completed:'완료',cancelled:'중지',failed:'실패',interrupted:'중단'} as Record<string,string>)[row.state]??row.state}</small>{row.error&&<span role="alert">{row.error}</span>}</div><button className="icon-button" disabled={queue.state!=='idle'} aria-label="목록에서 제거" onClick={()=>void act(async()=>setQueue(await musicApi<MusicQueue>(`/projects/${projectId}/music/queue/${row.id}`,undefined,'DELETE')))}><Trash2 size={15}/></button></div>)}</details>
  </section><section className="music-results"><h3>만든 노래 <span>{results.length}</span></h3>{!results.length&&<div className="music-empty"><Music2 size={38}/><h3>나의 첫 노래를 만들어 보세요</h3><p>완성된 노래는 여기에 모아 두고<br/>언제든 듣고 저장할 수 있어요.</p></div>}{results.map(row=><article className="music-result" key={row.id}><h4>{row.name}</h4><p>{row.duration_seconds}초 · {new Date(row.created_at).toLocaleDateString()}</p><MusicAudio project={projectId} id={row.id}/><div className="music-result-actions"><button className="secondary" onClick={()=>void act(()=>save(row.id,'mp3'))}><Download size={14}/>MP3 저장</button><button className="text-button" onClick={()=>void act(()=>save(row.id,'wav'))}>WAV 저장</button><button className="icon-button" aria-label="노래 저장 폴더 열기" onClick={()=>void act(async()=>{await window.genesis?.showMusic?.(projectId,row.id)})}><FolderOpen size={17}/></button></div></article>)}</section></div>
 </div>
}
