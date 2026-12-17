import {useEffect,useState} from 'react'
import {api,type ProjectRecord} from '../lib/client'
import {getProjectNavigator} from '../lib/h3-project-navigation'
import {FeaturePreparation,featureInstalledEvent} from './FeaturePreparation'
import '../mcp-connections.css'
type Grant={id:string;name:string;projects:string[];features:string[];rights:string[];revoked:boolean;created_at:string}
type Runtime={node_ready:boolean;codex_config?:string;registration_available:boolean}
type Description={server_id:string;command:string;args:string[];toml:string;json:string;cli:string}
const features=[['video','영상 생성'],['image','이미지 생성'],['voice','음성 생성'],['music','노래 생성'],['upscale','업스케일'],['cut','기존 컷 편집'],['editing','HyperFrames 편집']] as const
async function desktop<T>(value:Record<string,unknown>):Promise<T>{if(!window.genesis?.mcpSetup)throw Error('Genesis 데스크톱 앱에서 연결 설정을 열어주세요.');return await window.genesis.mcpSetup(value) as T}
export function McpSetupPanel(){
  const [projects,setProjects]=useState<ProjectRecord[]>([]),[grants,setGrants]=useState<Grant[]>([]),[runtime,setRuntime]=useState<Runtime>({node_ready:false,registration_available:false})
  const [selected,setSelected]=useState<string[]>([]),[chosenFeatures,setChosenFeatures]=useState<string[]>(['video','editing']),[modify,setModify]=useState(false),[generate,setGenerate]=useState(false),[allowCreate,setAllowCreate]=useState(false)
  const [client,setClient]=useState<'generic'|'codex'|'claude'|'antigravity'>('generic')
  const [name,setName]=useState('MCP 연결'),[roots,setRoots]=useState<{id:string;path:string}[]>([]),[description,setDescription]=useState<Description|null>(null),[chosen,setChosen]=useState(''),[installPermission,setInstallPermission]=useState(false)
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
  async function create(){
    if(!selected.length&&!allowCreate)throw Error('허용할 프로젝트를 선택하거나 새 프로젝트 만들기를 허용하세요.')
    const value=await api<Grant&{grant_token:string}>('/_gui/mcp/grants',{name,projects:selected,features:chosenFeatures,rights:['read',...(modify?['write','edit']:allowCreate?['write']:[]),...(generate?['generate','cancel']:[]),...(installPermission?['install']:[])],setup_features:installPermission?[...chosenFeatures,'common-runtime','mcp-node',...(chosenFeatures.includes('editing')?['hyperframes']:[])]:[],allow_create:allowCreate,import_roots:roots})
    try{await desktop({action:'store',id:value.id,token:value.grant_token});setChosen(value.id);setDescription(await desktop<Description>({action:'describe',id:value.id}));setNotice('연결 권한을 만들었습니다. 사용할 클라이언트에 맞는 설정을 선택하세요.')}
    finally{delete (value as Partial<typeof value>).grant_token;await refresh()}
  }
  async function select(id:string){setChosen(id);setDescription(await desktop<Description>({action:'describe',id}))}
  async function copy(text:string){if(window.genesis?.copyPrompt)await window.genesis.copyPrompt(text);else await navigator.clipboard.writeText(text);setNotice('연결 설정을 복사했습니다. 계정 키와 앱 권한값은 포함되지 않습니다.')}
  async function revoke(id:string){await api('/_gui/mcp/revoke',{id});if(id===chosen){setChosen('');setDescription(null)}await refresh();setNotice('권한을 회수했습니다. 이미 접수된 생성은 계속되며 새 도구 호출은 차단됩니다.')}
  async function disconnect(id:string){await api('/_gui/mcp/revoke',{id});try{await desktop({action:'unregister',id});await desktop({action:'forget',id});setNotice('연결 권한을 회수하고 우리 등록과 로컬 연결 파일을 제거했습니다.')}finally{if(id===chosen){setChosen('');setDescription(null)}await refresh()}}
  const entry=description&&{command:description.command,args:description.args}
  const connectionSettings=description&&(client==='codex'?description.toml:client==='generic'?description.json:JSON.stringify({mcpServers:{[description.server_id]:entry}},null,2))
  return <section className="mcp-setup-panel" aria-label="MCP 연결 설정">
    <div className="mcp-setup-status"><strong>MCP 연결</strong><span>{backend?'앱 서비스 연결됨':'생성 환경 준비 필요'}</span><span>{runtime.node_ready?'MCP 실행 도구 있음':'MCP 실행 도구 준비 필요'}</span><button disabled={busy} onClick={()=>void act(refresh)}>새로 확인</button></div>
    <p>로컬 MCP를 지원하는 에이전트에 연결할 프로젝트와 기능을 지정할 수 있습니다.</p>
    {!runtime.node_ready&&<FeaturePreparation feature="mcp-node"/>}
    {runtime.node_ready&&<fieldset disabled={busy}><legend>새 연결 권한</legend><label>연결 이름<input value={name} maxLength={120} onChange={e=>setName(e.target.value)}/></label>
      <div className="mcp-setup-columns"><div><strong>허용 프로젝트</strong><div className="mcp-project-choices">{projects.map(p=><label key={p.id}><input type="checkbox" checked={selected.includes(p.id)} onChange={()=>setSelected(v=>toggle(v,p.id))}/>{p.name}</label>)}{!projects.length&&<p>프로젝트를 먼저 만들거나 아래에서 새 프로젝트 만들기를 허용하세요.</p>}</div><label><input type="checkbox" checked={allowCreate} onChange={e=>setAllowCreate(e.target.checked)}/>새 프로젝트 만들기 허용</label></div>
      <div><strong>허용 기능</strong><div className="mcp-feature-choices">{features.map(([id,label])=><label key={id}><input type="checkbox" checked={chosenFeatures.includes(id)} onChange={()=>setChosenFeatures(v=>toggle(v,id))}/>{label}</label>)}</div></div></div>
      <div className="mcp-permission-choices"><span>기본: 조회</span><label><input type="checkbox" checked={modify} onChange={e=>setModify(e.target.checked)}/>목록 등록·편집 허용</label><label><input type="checkbox" checked={generate} onChange={e=>setGenerate(e.target.checked)}/>생성 시작·취소 허용</label><label><input type="checkbox" checked={installPermission} onChange={e=>setInstallPermission(e.target.checked)}/>선택한 기능 설치 허용</label></div>
      <div className="mcp-root-choices"><button onClick={()=>void act(async()=>{const folder=await window.genesis?.chooseMaterialFolder();if(folder)setRoots(v=>[...v,{id:'folder-'+(v.length+1),path:folder}])})}>가져올 자료 폴더 허용</button>{roots.map(root=><span key={root.id}>{root.path.split(/[\\/]/).pop()} <button aria-label="자료 폴더 권한 제거" onClick={()=>setRoots(v=>v.filter(r=>r.id!==root.id))}>×</button></span>)}</div>
      <button className="primary" disabled={!runtime.node_ready||!runtime.registration_available||!name.trim()||!chosenFeatures.length||(!selected.length&&!allowCreate)} onClick={()=>void act(create)}>연결 권한 만들기</button>
    </fieldset>}
    <div className="mcp-grant-list"><h4>만든 연결 {grants.filter(g=>!g.revoked).length}개</h4>{grants.map(grant=><article key={grant.id} className={grant.revoked?'revoked':''}><div><strong>{grant.name}</strong><small>{grant.revoked?'권한 회수됨':`프로젝트 ${grant.projects.length}개 · 기능 ${grant.features.length}개`}</small></div>{!grant.revoked&&<><button disabled={busy||!runtime.node_ready} onClick={()=>void act(()=>select(grant.id))}>연결 설정</button><button disabled={busy} onClick={()=>void act(async()=>{const status=await desktop<{permission_valid:boolean;backend_ready:boolean}>({action:'probe',id:grant.id});setNotice(status.backend_ready?'앱 연결 권한이 유효합니다. 접속 상태는 사용 중인 클라이언트의 MCP 목록에서 확인하세요.':'MCP 연결 권한이 유효합니다. 생성하려면 해당 기능의 환경을 준비하세요.')})}>권한 확인</button><button disabled={busy} onClick={()=>void act(()=>revoke(grant.id))}>권한 회수</button></>}<button disabled={busy||!runtime.node_ready} onClick={()=>void act(()=>disconnect(grant.id))}>연결 해제</button></article>)}</div>
    {description&&connectionSettings&&<section className="mcp-client-setup">
      <h4>클라이언트 연결 설정</h4>
      <label>사용할 클라이언트 <select value={client} onChange={event=>setClient(event.target.value as typeof client)}>
        <option value="generic">기타 로컬 MCP 클라이언트</option><option value="codex">Codex</option>
        <option value="claude">Claude</option><option value="antigravity">Antigravity</option>
      </select></label>
      <pre>{connectionSettings}</pre>
      <div className="mcp-setup-actions">
        <button disabled={busy} onClick={()=>void act(()=>copy(connectionSettings))}>설정 복사</button>
        {client==='codex'&&<><button disabled={busy} onClick={()=>void act(async()=>{await desktop({action:'register',id:chosen});setNotice('Codex 설정에 이 연결을 등록했습니다.')})}>Codex 설정에 등록</button>
        <button disabled={busy} onClick={()=>void act(async()=>{await desktop({action:'unregister',id:chosen});setNotice('Genesis가 등록한 연결 항목을 제거했습니다.')})}>등록 제거</button></>}
      </div>
      <small>{client==='codex'?'설정 복사로 직접 등록하거나 자동 등록을 선택할 수 있습니다.':'클라이언트의 로컬 MCP 설정에 복사해 연결하세요.'}</small>
    </section>}
    {notice&&<p role="status" className="mcp-setup-notice">{notice}</p>}{error&&<p role="alert" className="mcp-setup-error">{error}</p>}
  </section>
}
