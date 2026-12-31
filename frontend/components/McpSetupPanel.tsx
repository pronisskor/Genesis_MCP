import {useEffect,useState} from 'react'
import {api,type ProjectRecord} from '../lib/client'
import {getProjectNavigator} from '../lib/h3-project-navigation'
import {FeaturePreparation,featureInstalledEvent} from './FeaturePreparation'
import '../mcp-connections.css'
type ProjectScope='all'|'selected'
type Grant={id:string;name:string;projects:string[];project_scope?:ProjectScope;features:string[];allow_create:boolean;revoked:boolean;import_roots?:{id:string;name:string}[]}
type ImportRoot={id:string;path:string}
type Runtime={node_ready:boolean;codex_config?:string;registration_available:boolean}
type Description={server_id:string;command:string;args:string[];toml:string;json:string}
const clients={codex:'Codex',claude:'Claude Desktop',antigravity:'Antigravity',generic:'기타 로컬 MCP 앱'} as const
type Client=keyof typeof clients
function appendFolder(current:ImportRoot[],folder:string){
  if(current.some(root=>root.path===folder))return current
  const ids=new Set(current.map(root=>root.id));let number=1
  while(ids.has('folder-'+number))number++
  return [...current,{id:'folder-'+number,path:folder}]
}
const features=[['video','영상 생성'],['image','이미지 생성'],['voice','음성 생성'],['music','노래 생성'],['upscale','업스케일'],['cut','기존 컷 편집'],['editing','HyperFrames 편집']] as const
async function desktop<T>(value:Record<string,unknown>):Promise<T>{if(!window.genesis?.mcpSetup)throw Error('Genesis 데스크톱 앱에서 연결 설정을 열어주세요.');return await window.genesis.mcpSetup(value) as T}
function projectAccess(grant:Grant){
  if(grant.project_scope==='all')return '모든 프로젝트'
  if(grant.projects.length)return `지정한 프로젝트 ${grant.projects.length}개`
  return grant.allow_create?'이 연결로 만든 프로젝트만':'허용된 프로젝트 없음'
}
function connectionRequest(client:Client,description:Description){
  if(client==='generic')return description.json
  const settings=client==='codex'?description.toml:JSON.stringify({mcpServers:{
    [description.server_id]:{command:description.command,args:description.args},
  }},null,2)
  return `아래 Genesis MCP 연결을 이 PC의 ${clients[client]}에 등록해 주세요. 기존 설정을 보존하고 이 서버 항목만 추가한 뒤 Genesis 도구가 표시되는지 확인해 주세요.\n\n${settings}`
}
export function McpSetupPanel(){
  const [projects,setProjects]=useState<ProjectRecord[]>([]),[grants,setGrants]=useState<Grant[]>([]),[runtime,setRuntime]=useState<Runtime>({node_ready:false,registration_available:false})
  const [projectScope,setProjectScope]=useState<ProjectScope>('all')
  const [selected,setSelected]=useState<string[]>([]),[chosenFeatures,setChosenFeatures]=useState<string[]>(['video','editing']),[modify,setModify]=useState(false),[generate,setGenerate]=useState(false),[allowCreate,setAllowCreate]=useState(false)
  const [client,setClient]=useState<Client|''>('')
  const [name,setName]=useState(''),[roots,setRoots]=useState<ImportRoot[]>([]),[installPermission,setInstallPermission]=useState(false)
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[backend,setBackend]=useState(false)
  async function refresh(){
    const [projectRows,grantRows,health]=await Promise.all([getProjectNavigator().list(api),api<{items:Grant[]}>('/_gui/mcp/grants'),api<{backend_ready?:boolean;status:string}>('/health')])
    setProjects(projectRows);setGrants(grantRows.items);setBackend(health.backend_ready!==false&&health.status==='ready')
    if(window.genesis?.mcpSetup)setRuntime(await desktop<Runtime>({action:'status'}))
  }
  useEffect(()=>{
    let live=true
    const update=()=>void refresh().catch(e=>{if(live)setError(e.message)})
    const onInstalled=(event:Event)=>{if((event as CustomEvent<string>).detail==='mcp-node')update()}
    update()
    window.addEventListener(featureInstalledEvent,onInstalled)
    return()=>{live=false;window.removeEventListener(featureInstalledEvent,onInstalled)}
  },[])
  async function act(fn:()=>Promise<void>){setBusy(true);setError('');setNotice('');try{await fn()}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setBusy(false)}}
  const toggle=(list:string[],value:string)=>list.includes(value)?list.filter(v=>v!==value):[...list,value]
  const canChooseProject=projectScope==='all'||selected.length>0||allowCreate
  async function create(){
    if(!client||!canChooseProject)return
    const value=await api<Grant&{grant_token:string}>('/_gui/mcp/grants',{name:name.trim()||clients[client],project_scope:projectScope,projects:projectScope==='all'?[]:selected,features:chosenFeatures,rights:['read',...(modify?['write','edit']:allowCreate?['write']:[]),...(generate?['generate','cancel']:[]),...(installPermission?['install']:[])],setup_features:installPermission?[...chosenFeatures,'common-runtime','mcp-node',...(chosenFeatures.includes('editing')?['hyperframes']:[])]:[],allow_create:allowCreate,import_roots:roots})
    try{
      await desktop({action:'store',id:value.id,token:value.grant_token})
      setNotice(client==='codex'?'연결을 만들었습니다. 아래 목록에서 Codex에 연결하세요.':'연결을 만들었습니다. 아래 목록에서 연결값을 복사하세요.')
    }catch(error){
      await api('/_gui/mcp/revoke',{id:value.id})
      throw error
    }
    finally{delete (value as Partial<typeof value>).grant_token;await refresh()}
  }
  async function copy(id:string){
    if(!client)return
    const description=await desktop<Description>({action:'describe',id})
    const text=connectionRequest(client,description)
    if(window.genesis?.copyPrompt)await window.genesis.copyPrompt(text)
    else await navigator.clipboard.writeText(text)
    setNotice(client==='generic'?'연결값을 복사했습니다. 사용하는 앱의 MCP 설정에 넣으세요.'
      :`연결 요청을 복사했습니다. 이 PC의 ${clients[client]} 대화창에 붙여넣으세요.`)
  }
  async function allowAll(id:string){
    const updated=await api<Grant>('/_gui/mcp/project-scope',{id,project_scope:'all'})
    setGrants(current=>current.map(grant=>grant.id===id?updated:grant))
    setNotice('이 연결에서 현재 프로젝트와 앞으로 만드는 프로젝트를 사용할 수 있습니다.')
  }
  async function addFolder(id:string){
    const folder=await window.genesis?.chooseMaterialFolder()
    if(!folder)return
    const updated=await api<Grant>('/_gui/mcp/import-root',{id,path:folder})
    setGrants(current=>current.map(grant=>grant.id===id?updated:grant))
    setNotice('자료 폴더를 허용했습니다. 기존 연결에서 바로 사용할 수 있습니다.')
  }
  async function disconnect(id:string){
    await api('/_gui/mcp/revoke',{id})
    try{
      try{if(runtime.node_ready)await desktop({action:'unregister',id})}
      finally{await desktop({action:'forget',id})}
      setNotice('연결을 해제했습니다. 이미 시작된 생성은 계속됩니다.')
    }finally{await refresh()}
  }
  const activeGrants=grants.filter(grant=>!grant.revoked)
  return <section className="mcp-setup-panel" aria-label="MCP 연결 설정">
    <div className="mcp-setup-status"><strong>MCP 연결</strong><span>{backend?'앱 서비스 연결됨':'생성 환경 준비 필요'}</span><span>{runtime.node_ready?'MCP 실행 도구 있음':'MCP 실행 도구 준비 필요'}</span><button disabled={busy} onClick={()=>void act(refresh)}>새로 확인</button></div>
    <label>연결할 에이전트 <select value={client} onChange={event=>setClient(event.target.value as Client|'')}>
      <option value="">에이전트 선택</option>
      {Object.entries(clients).map(([id,label])=><option key={id} value={id}>{label}</option>)}
    </select></label>
    {client&&client!=='generic'&&<p>연결값을 복사한 뒤 이 PC의 {clients[client]} 대화창에 붙여넣으세요.</p>}
    {!runtime.node_ready&&<FeaturePreparation feature="mcp-node"/>}
    {runtime.node_ready&&<fieldset disabled={busy}><legend>새 연결</legend><label>연결 이름<input value={name} placeholder={client?clients[client]:'선택한 에이전트 이름'} maxLength={120} onChange={e=>setName(e.target.value)}/></label>
      <div className="mcp-setup-columns"><div><strong id="mcp-project-scope-label">허용 프로젝트</strong>
        <div className="mcp-project-scope" role="radiogroup" aria-labelledby="mcp-project-scope-label">
          <label><input type="radio" name="mcp-project-scope" checked={projectScope==='all'} onChange={()=>setProjectScope('all')}/>모든 프로젝트</label>
          {projectScope==='all'&&<small>앞으로 만드는 프로젝트도 자동으로 포함합니다.</small>}
          <label><input type="radio" name="mcp-project-scope" checked={projectScope==='selected'} onChange={()=>setProjectScope('selected')}/>선택한 프로젝트만</label>
        </div>
        {projectScope==='selected'&&<div className="mcp-project-choices">{projects.map(p=><label key={p.id}><input type="checkbox" checked={selected.includes(p.id)} onChange={()=>setSelected(v=>toggle(v,p.id))}/>{p.name}</label>)}{!projects.length&&<p>프로젝트를 먼저 만들거나 아래에서 새 프로젝트 만들기를 허용하세요.</p>}</div>}
        <label><input type="checkbox" checked={allowCreate} onChange={e=>setAllowCreate(e.target.checked)}/>새 프로젝트 만들기 허용</label></div>
      <div><strong>허용 기능</strong><div className="mcp-feature-choices">{features.map(([id,label])=><label key={id}><input type="checkbox" checked={chosenFeatures.includes(id)} onChange={()=>setChosenFeatures(v=>toggle(v,id))}/>{label}</label>)}</div></div></div>
      <div className="mcp-permission-choices"><span>기본: 조회</span><label><input type="checkbox" checked={modify} onChange={e=>setModify(e.target.checked)}/>목록 등록·편집 허용</label><label><input type="checkbox" checked={generate} onChange={e=>setGenerate(e.target.checked)}/>생성 시작·취소 허용</label><label><input type="checkbox" checked={installPermission} onChange={e=>setInstallPermission(e.target.checked)}/>선택한 기능 설치 허용</label></div>
      <div className="mcp-root-choices"><button disabled={roots.length>=20} onClick={()=>void act(async()=>{const folder=await window.genesis?.chooseMaterialFolder();if(folder)setRoots(v=>appendFolder(v,folder))})}>가져올 자료 폴더 허용</button>{roots.map(root=><span key={root.id}>{root.path.split(/[\\/]/).pop()} <button aria-label="자료 폴더 권한 제거" onClick={()=>setRoots(v=>v.filter(r=>r.id!==root.id))}>×</button></span>)}</div>
      <button className="primary" disabled={!client||!runtime.registration_available||!chosenFeatures.length||!canChooseProject} onClick={()=>void act(create)}>연결 만들기</button>
    </fieldset>}
    <div className="mcp-grant-list"><h4>만든 연결 {activeGrants.length}개</h4>
      {activeGrants.map(grant=><article key={grant.id}>
        <div><strong>{grant.name}</strong><small>{projectAccess(grant)} · 기능 {grant.features.length}개 · 자료 폴더 {grant.import_roots?.length??0}개</small></div>
        {grant.project_scope!=='all'&&<button disabled={busy} onClick={()=>void act(()=>allowAll(grant.id))}>모든 프로젝트 허용</button>}
        <button disabled={busy||(grant.import_roots?.length??0)>=20} onClick={()=>void act(()=>addFolder(grant.id))}>자료 폴더 추가</button>
        <button disabled={busy||!client||!runtime.node_ready} onClick={()=>void act(()=>copy(grant.id))}>연결값 복사</button>
        {client==='codex'&&<button disabled={busy||!runtime.node_ready} onClick={()=>void act(async()=>{
          await desktop({action:'register',id:grant.id})
          setNotice('Codex 설정에 등록했습니다. Codex를 다시 열어 Genesis 도구를 확인하세요.')
        })}>Codex에 바로 연결</button>}
        <button disabled={busy||!runtime.node_ready} onClick={()=>void act(async()=>{
          const status=await desktop<{backend_ready:boolean}>({action:'probe',id:grant.id})
          setNotice(status.backend_ready?'Genesis 연결 권한이 유효합니다.':'연결 권한이 유효합니다. 생성 환경은 해당 기능 탭에서 준비하세요.')
        })}>권한 확인</button>
        <button disabled={busy} onClick={()=>void act(()=>disconnect(grant.id))}>연결 해제</button>
      </article>)}
    </div>
    {notice&&<p role="status" className="mcp-setup-notice">{notice}</p>}{error&&<p role="alert" className="mcp-setup-error">{error}</p>}
  </section>
}
