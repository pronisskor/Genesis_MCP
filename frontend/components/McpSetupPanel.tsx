import {useEffect,useState} from 'react'
import {api,type ProjectRecord} from '../lib/client'
import {getProjectNavigator} from '../lib/h3-project-navigation'
import {appReady} from '../lib/mcp-readiness'
import type {Health} from '../lib/client'
import '../mcp-connections.css'
type Grant={id:string;name:string;projects:string[];features:string[];rights:string[];revoked:boolean;created_at:string}
type Runtime={node_ready:boolean;codex_config?:string;registration_available:boolean}
type Description={server_id:string;command:string;args:string[];toml:string;json:string;cli:string}
const features=[['video','영상 생성'],['image','이미지 생성'],['voice','음성 생성'],['music','노래 생성'],['upscale','업스케일'],['cut','기존 컷 편집'],['editing','HyperFrames 편집']] as const
type InstallManifest={feature:string;title:string;ready:boolean;source?:string|null;available:boolean;reason:string|null;download_bytes:number;additional_space_bytes:number;components:{id:string;version:string|null;url:string;bytes:number;sha256:string;license:string;license_url:string|null}[]}
type InstallStatus={feature:string;ready:boolean;state:string;phase?:string|null;progress:number;error?:string|null}
const activeInstallStates=['running','downloading','installing','validating','waiting_for_idle','applying']
const phaseLabels:Record<string,string>={downloading:'파일 내려받는 중',copying_runtime:'실행환경 준비 중',installing_libraries:'라이브러리 설치 중',hashing_inventory:'파일 검증 중',validating_runtime:'실행 확인 중',unpacking_tools:'실행 도구 준비 중',waiting_for_idle:'진행 중인 작업이 끝나기를 기다리는 중',applying:'설치 적용 중'}
const installErrors:Record<string,string>={INSUFFICIENT_SPACE:'설치할 드라이브의 여유 공간이 부족합니다.',DOWNLOAD_FAILED:'파일을 받지 못했습니다. 연결을 확인하고 다시 시도하세요.',DOWNLOAD_INTEGRITY_FAILED:'받은 파일 검증에 실패했습니다. 다시 시도하면 새로 받습니다.',INSTALL_COMMAND_FAILED:'실행환경 준비에 실패했습니다. 설치 기록을 확인하거나 다시 시도하세요.',CANCELLED:'취소됐습니다. 다시 시도하면 받은 파일을 이어서 사용합니다.'}
const installChoices=['common-runtime','mcp-node','video','image','voice','music','hyperframes','upscale','cut','asr']
const bytes=(n:number)=>n>=1024**3?(n/1024**3).toFixed(2)+' GB':(n/1024**2).toFixed(1)+' MB'
export function FeatureInstaller({standalone=false}:{standalone?:boolean}){
 const [items,setItems]=useState<InstallManifest[]>([]),[statuses,setStatuses]=useState<Record<string,InstallStatus>>({}),[health,setHealth]=useState<Health|null>(null),[error,setError]=useState(''),[selected,setSelected]=useState(''),[details,setDetails]=useState('')
 const refresh=async()=>{const [rows,nextHealth]=await Promise.all([Promise.all(installChoices.map(feature=>api<InstallStatus>('/_gui/mcp/setup',{action:'status',feature}))),api<Health>('/health')]);setStatuses(Object.fromEntries(rows.map(r=>[r.feature,r])));setHealth(nextHealth)}
 useEffect(()=>{let live=true;void Promise.all(installChoices.map(feature=>api<InstallManifest>('/_gui/mcp/setup',{action:'manifest',feature}))).then(rows=>{if(live)setItems(rows)},e=>{if(live)setError(e.message)});void refresh().catch(e=>{if(live)setError(e.message)});const timer=setInterval(()=>{if(live)void refresh().catch(()=>{})},1500);return()=>{live=false;clearInterval(timer)}},[])
 async function install(feature:string,action:'install'|'cancel'){setError('');setSelected(feature);try{await api('/_gui/mcp/setup',{action,feature,request_key:'gui-'+feature+'-'+Date.now()});await refresh()}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setSelected('')}}
 const pending=Object.values(statuses).some(s=>activeInstallStates.includes(s.state))
 return <section aria-label="선택 설치" style={{maxWidth:960,margin:'0 auto',padding:standalone?28:0,color:'var(--setup-text,inherit)'}}>
  <h2 style={{margin:'0 0 10px'}}>Genesis MCP · 필요한 기능만 준비하세요</h2><p>Python과 모델은 사용할 기능을 선택한 뒤 내려받습니다. 같은 Python 환경을 함께 사용하며 시스템 설정은 바꾸지 않습니다.</p>
  <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(280px,1fr))',gap:12}}>{items.map(item=>{const status=statuses[item.feature],applying=status?.state==='applying',running=activeInstallStates.includes(status?.state),ready=status?.ready||false;return <article key={item.feature} style={{padding:16,border:'1px solid var(--setup-border,#37405a)',borderRadius:12,background:'var(--setup-card,transparent)',minWidth:0}}>
   <strong>{item.title}</strong><span style={{float:'right'}}>{ready?'준비됨':running?'준비 중':'선택 설치'}</span><p style={{fontSize:13,margin:'10px 0'}}>{ready&&item.source==='validated-local-link'?'검증된 로컬 파일에 연결됐습니다. 추가 다운로드가 필요하지 않습니다.':<>다운로드 최대 {bytes(item.download_bytes)} · 여유 공간 {bytes(item.additional_space_bytes)}</>}</p>
   {running&&<><progress style={{width:'100%'}} max={1} value={status.progress}/><small>{phaseLabels[status.phase||'']||'준비 중'}</small></>}{!item.available&&!ready&&<p style={{fontSize:13}}>{item.reason}</p>}{status?.error&&<p role="alert">{installErrors[status.error]||'준비를 마치지 못했습니다. 다시 시도하거나 설치 기록을 확인하세요.'}</p>}
   <div style={{display:'flex',gap:8,flexWrap:'wrap'}}><button disabled={!!selected||ready||!item.available||applying||(pending&&!running)} onClick={()=>void install(item.feature,running?'cancel':'install')}>{applying?'설치 적용 중':running?'설치 취소':ready?'설치 완료':['failed','cancelled','interrupted'].includes(status?.state)?'다시 시도':'이 기능 준비'}</button><button onClick={()=>setDetails(v=>v===item.feature?'':item.feature)}>설치 내용</button></div>
   {details===item.feature&&<div style={{fontSize:12,overflowWrap:'anywhere',marginTop:12,maxHeight:220,overflowY:'auto'}}>{item.components.map(row=><p key={row.id}><b>{row.id}{row.version?' '+row.version:''}</b><br/>{bytes(row.bytes)} · {row.license}<br/>{row.url}<br/>SHA256 {row.sha256}</p>)}</div>}
  </article>})}</div>
  {error&&<p role="alert">{error}</p>}{standalone&&<p><button disabled={!appReady(health)} onClick={()=>void desktop({action:'open-program'}).catch(e=>setError(e.message))}>프로그램 열기</button> <small role="status">{appReady(health)?'프로그램이 준비됐습니다. 필요한 생성 모델은 설정에서 선택할 수 있습니다.':health?.backend_error?'실행환경을 시작하지 못했습니다. 프로그램을 다시 실행해 주세요.':health?.setup_required?'기본 실행환경을 먼저 준비해 주세요.':'프로그램을 준비하고 있습니다. 잠시 기다려 주세요.'}</small></p>}
 </section>
}
async function desktop<T>(value:Record<string,unknown>):Promise<T>{if(!window.genesis?.mcpSetup)throw Error('Genesis 데스크톱 앱에서 연결 설정을 열어주세요.');return await window.genesis.mcpSetup(value) as T}
export function McpSetupPanel(){
  const [projects,setProjects]=useState<ProjectRecord[]>([]),[grants,setGrants]=useState<Grant[]>([]),[runtime,setRuntime]=useState<Runtime>({node_ready:false,registration_available:false})
  const [selected,setSelected]=useState<string[]>([]),[chosenFeatures,setChosenFeatures]=useState<string[]>(['video','editing']),[modify,setModify]=useState(false),[generate,setGenerate]=useState(false),[allowCreate,setAllowCreate]=useState(false)
  const [name,setName]=useState('Codex 연결'),[roots,setRoots]=useState<{id:string;path:string}[]>([]),[description,setDescription]=useState<Description|null>(null),[chosen,setChosen]=useState(''),[installPermission,setInstallPermission]=useState(false)
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[backend,setBackend]=useState(false)
  async function refresh(){
    const [projectRows,grantRows,health]=await Promise.all([getProjectNavigator().list(api),api<{items:Grant[]}>('/_gui/mcp/grants'),api<{backend_ready?:boolean;status:string}>('/health')])
    setProjects(projectRows);setGrants(grantRows.items);setBackend(health.backend_ready!==false&&health.status==='ready')
    if(window.genesis?.mcpSetup)setRuntime(await desktop<Runtime>({action:'status'}))
  }
  useEffect(()=>{let live=true;void refresh().catch(e=>{if(live)setError(e.message)});return()=>{live=false}},[])
  async function act(fn:()=>Promise<void>){setBusy(true);setError('');setNotice('');try{await fn()}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setBusy(false)}}
  const toggle=(list:string[],value:string)=>list.includes(value)?list.filter(v=>v!==value):[...list,value]
  async function create(){
    if(!selected.length&&!allowCreate)throw Error('허용할 프로젝트를 선택하거나 새 프로젝트 만들기를 허용하세요.')
    const value=await api<Grant&{grant_token:string}>('/_gui/mcp/grants',{name,projects:selected,features:chosenFeatures,rights:['read',...(modify?['write','edit']:allowCreate?['write']:[]),...(generate?['generate','cancel']:[]),...(installPermission?['install']:[])],setup_features:installPermission?[...chosenFeatures,'common-runtime','mcp-node',...(chosenFeatures.includes('editing')?['hyperframes']:[])]:[],allow_create:allowCreate,import_roots:roots})
    try{await desktop({action:'store',id:value.id,token:value.grant_token});setChosen(value.id);setDescription(await desktop<Description>({action:'describe',id:value.id}));setNotice('연결 권한을 만들었습니다. 아래 설정을 Codex에 복사하거나 등록하세요.')}
    finally{delete (value as Partial<typeof value>).grant_token;await refresh()}
  }
  async function select(id:string){setChosen(id);setDescription(await desktop<Description>({action:'describe',id}))}
  async function copy(text:string){if(window.genesis?.copyPrompt)await window.genesis.copyPrompt(text);else await navigator.clipboard.writeText(text);setNotice('연결 설정을 복사했습니다. 계정 키와 앱 권한값은 포함되지 않습니다.')}
  async function revoke(id:string){await api('/_gui/mcp/revoke',{id});if(id===chosen){setChosen('');setDescription(null)}await refresh();setNotice('권한을 회수했습니다. 이미 접수된 생성은 계속되며 새 도구 호출은 차단됩니다.')}
  async function disconnect(id:string){await api('/_gui/mcp/revoke',{id});try{await desktop({action:'unregister',id});await desktop({action:'forget',id});setNotice('연결 권한을 회수하고 우리 등록과 로컬 연결 파일을 제거했습니다.')}finally{if(id===chosen){setChosen('');setDescription(null)}await refresh()}}
  return <section className="mcp-setup-panel" aria-label="MCP 연결 설정">
    <FeatureInstaller/>
    <div className="mcp-setup-status"><strong>MCP 연결</strong><span>{backend?'앱 서비스 연결됨':'생성 환경 준비 필요'}</span><span>{runtime.node_ready?'MCP 실행 도구 있음':'MCP 실행 도구 준비 필요'}</span><button disabled={busy} onClick={()=>void act(refresh)}>새로 확인</button></div>
    <p>내 컴퓨터의 Codex를 연결해 선택한 프로젝트를 작업합니다. 에이전트의 계정과 이용 요금은 Codex에서 관리합니다.</p>
    {!runtime.node_ready&&<div className="mcp-setup-needed"><p>먼저 프로그램 전용 MCP 실행 도구를 준비하세요. Python과 생성 모델은 작업할 기능을 선택할 때 설치합니다.</p><button disabled={busy||!window.genesis?.mcpSetup} onClick={()=>void act(async()=>{await api('/_gui/mcp/setup',{action:'install',feature:'mcp-node',request_key:'gui-mcp-node-'+Date.now()});setNotice('MCP 실행 도구 준비를 접수했습니다. 준비가 끝나면 새로 확인을 누르세요.');await refresh()})}>MCP 실행 도구 준비</button></div>}
    <fieldset disabled={busy}><legend>새 연결 권한</legend><label>연결 이름<input value={name} maxLength={120} onChange={e=>setName(e.target.value)}/></label>
      <div className="mcp-setup-columns"><div><strong>허용 프로젝트</strong><div className="mcp-project-choices">{projects.map(p=><label key={p.id}><input type="checkbox" checked={selected.includes(p.id)} onChange={()=>setSelected(v=>toggle(v,p.id))}/>{p.name}</label>)}{!projects.length&&<p>프로젝트를 먼저 만들거나 아래에서 새 프로젝트 만들기를 허용하세요.</p>}</div><label><input type="checkbox" checked={allowCreate} onChange={e=>setAllowCreate(e.target.checked)}/>새 프로젝트 만들기 허용</label></div>
      <div><strong>허용 기능</strong><div className="mcp-feature-choices">{features.map(([id,label])=><label key={id}><input type="checkbox" checked={chosenFeatures.includes(id)} onChange={()=>setChosenFeatures(v=>toggle(v,id))}/>{label}</label>)}</div></div></div>
      <div className="mcp-permission-choices"><span>기본: 조회</span><label><input type="checkbox" checked={modify} onChange={e=>setModify(e.target.checked)}/>목록 등록·편집 허용</label><label><input type="checkbox" checked={generate} onChange={e=>setGenerate(e.target.checked)}/>생성 시작·취소 허용</label><label><input type="checkbox" checked={installPermission} onChange={e=>setInstallPermission(e.target.checked)}/>선택한 기능 설치 허용</label></div>
      <div className="mcp-root-choices"><button onClick={()=>void act(async()=>{const folder=await window.genesis?.chooseMaterialFolder();if(folder)setRoots(v=>[...v,{id:'folder-'+(v.length+1),path:folder}])})}>가져올 자료 폴더 허용</button>{roots.map(root=><span key={root.id}>{root.path.split(/[\\/]/).pop()} <button aria-label="자료 폴더 권한 제거" onClick={()=>setRoots(v=>v.filter(r=>r.id!==root.id))}>×</button></span>)}</div>
      <button className="primary" disabled={!runtime.node_ready||!runtime.registration_available||!name.trim()||!chosenFeatures.length||(!selected.length&&!allowCreate)} onClick={()=>void act(create)}>연결 권한 만들기</button>
    </fieldset>
    <div className="mcp-grant-list"><h4>만든 연결 {grants.filter(g=>!g.revoked).length}개</h4>{grants.map(grant=><article key={grant.id} className={grant.revoked?'revoked':''}><div><strong>{grant.name}</strong><small>{grant.revoked?'권한 회수됨':`프로젝트 ${grant.projects.length}개 · 기능 ${grant.features.length}개`}</small></div>{!grant.revoked&&<><button disabled={busy||!runtime.node_ready} onClick={()=>void act(()=>select(grant.id))}>연결 설정</button><button disabled={busy} onClick={()=>void act(async()=>{const status=await desktop<{permission_valid:boolean;backend_ready:boolean}>({action:'probe',id:grant.id});setNotice(status.backend_ready?'앱 연결 권한이 유효합니다. 외부 클라이언트 접속은 Codex의 MCP 목록에서 확인하세요.':'MCP 연결 권한이 유효합니다. 생성하려면 해당 기능의 환경을 준비하세요.')})}>권한 확인</button><button disabled={busy} onClick={()=>void act(()=>revoke(grant.id))}>권한 회수</button></>}<button disabled={busy||!runtime.node_ready} onClick={()=>void act(()=>disconnect(grant.id))}>연결 해제</button></article>)}</div>
    {description&&<section className="mcp-client-setup"><h4>Codex 연결 설정</h4><p>명령과 인자는 설치 위치에 맞춰 만들어졌습니다. 이미 열린 Codex는 등록 후 다시 연결하세요.</p><pre>{description.toml}</pre><div className="mcp-setup-actions"><button disabled={busy} onClick={()=>void act(()=>copy(description.toml))}>Codex 설정 복사</button><button disabled={busy} onClick={()=>void act(()=>copy(description.json))}>command / args 복사</button><button disabled={busy} onClick={()=>void act(async()=>{await desktop({action:'register',id:chosen});setNotice('다른 설정을 보존·백업하고 이 연결만 등록했습니다. Codex에서 MCP 목록을 새로 확인하세요.')})}>Codex 설정에 등록</button><button disabled={busy} onClick={()=>void act(async()=>{await desktop({action:'unregister',id:chosen});setNotice('이 프로그램이 등록한 항목만 제거했습니다. 앱 권한도 끊으려면 권한 회수를 누르세요.')})}>우리 등록만 제거</button></div><small>등록 버튼을 누를 때만 {runtime.codex_config||'Codex config.toml'}에 항목을 추가하고 기존 파일을 백업합니다. 다른 MCP·계정 설정은 유지합니다.</small></section>}
    {notice&&<p role="status" className="mcp-setup-notice">{notice}</p>}{error&&<p role="alert" className="mcp-setup-error">{error}</p>}
  </section>
}
