import {GenesisLogo} from './GenesisLogo'
import {useEffect,useState} from 'react'
import {X,Sun,Moon,Monitor,FolderOpen,Globe,Bell,Info,Bot,Settings as SettingsIcon} from 'lucide-react'
import {api,type Health,type AppPreferences,type AboutInfo} from '../lib/client'
import {t,uiText,useUiMessage,errorText,UiError} from '../lib/i18n'
import {McpConnectionSettings} from './McpConnectionSettings'
import {UpdateSettings} from './UpdateSettings'

export function AppSettings({health,prefs,onChange,onClose,initialTab='general',onTabChange}:{health:Health;prefs:AppPreferences;onChange:(patch:Partial<AppPreferences>)=>Promise<void>;onClose:()=>void;initialTab?:'general'|'agent'|'about';onTabChange?:(tab:'general'|'agent'|'about')=>void}){
  const [tab,setTab]=useState<'general'|'agent'|'about'>(initialTab),[busy,setBusy]=useState(false)
  useEffect(()=>setTab(initialTab),[initialTab])
  const [directory,setDirectory]=useState<string|null>(null),[outputReady,setOutputReady]=useState(false),[info,setInfo]=useState<AboutInfo|null>(null)
  const [folderInput,setFolderInput]=useState('')
  const [error,setError]=useUiMessage(),[notice,setNotice]=useUiMessage()
  useEffect(()=>{let live=true;void window.genesis?.about().then(about=>{if(live)setInfo(about)}).catch(()=>{if(live)setError(uiText('앱 정보를 불러오지 못했습니다.'))});return()=>{live=false}},[setError])
  useEffect(()=>{
    if(health.status!=='ready'||health.backend_ready===false)return
    let live=true
    void api<{directory:string|null}>('/preferences/output').then(output=>{
      if(live){setDirectory(output.directory);setFolderInput(output.directory||'');setOutputReady(true)}
    }).catch(()=>{if(live)setError(uiText('저장 폴더 설정을 불러오지 못했습니다.'))})
    return()=>{live=false}
  },[health.status,health.backend_ready,setError])
  async function act(work:()=>Promise<void>){setBusy(true);setError('');setNotice('');try{await work()}catch(e){setError(errorText(e))}finally{setBusy(false)}}
  function change(patch:Partial<AppPreferences>){void act(()=>onChange(patch))}
  async function saveFolder(value:string|null){const saved=await api<{directory:string|null}>('/preferences/output',{directory:value},'PUT');setDirectory(saved.directory);setFolderInput(saved.directory||'');setNotice(uiText('설정이 저장되었습니다.'))}
  async function choose(){if(!window.genesis)throw new UiError('Genesis 앱에서 폴더를 선택해 주세요.');const folder=await window.genesis.chooseOutputFolder();if(folder)await saveFolder(folder)}
  const tabs=[['general',SettingsIcon,'일반'],['agent',Bot,'MCP 연결'],['about',Info,'앱 정보']] as const
  return <div className="modal-overlay"><section className="modal app-settings-modal" role="dialog" aria-modal="true" aria-label={t('앱 설정')}>
    <header className="app-settings-header"><div><p className="eyebrow">YOUR SETUP</p><h2>{t('설정')}</h2></div><button className="icon-button" aria-label={t('설정 닫기')} disabled={busy} onClick={onClose}><X size={20}/></button></header>
    <div className="app-settings-layout"><nav className="app-settings-tabs" aria-label={t('설정')}>{tabs.map(([id,Icon,label])=><button key={id} className={tab===id?'selected':''} aria-pressed={tab===id} disabled={busy} onClick={()=>{setTab(id);onTabChange?.(id);setError('');setNotice('')}}><Icon size={17}/>{t(label)}</button>)}</nav>
    <div className="app-settings-content">
      {tab==='general'&&<><p className="muted">{t('화면 설정과 저장·알림을 관리하세요.')}</p>
        <section className="preference-section"><h3><Globe size={17}/>{t('언어')}</h3><label className="preference-row" htmlFor="app-language"><span>{t('언어')}</span><select id="app-language" disabled={busy} value={prefs.language} onChange={e=>change({language:e.target.value as AppPreferences['language']})}><option value="ko">한국어</option><option value="en">English</option></select></label></section>
        <section className="preference-section appearance-settings"><h3><Monitor size={17}/>{t('화면')}</h3><div className="theme-options" role="group" aria-label={t('화면 테마 선택')}>{([['light',Sun,'라이트'],['dark',Moon,'다크'],['system',Monitor,'시스템 설정']] as const).map(([value,Icon,label])=><button key={value} aria-pressed={prefs.theme===value} disabled={busy} onClick={()=>change({theme:value})}><Icon size={16}/>{t(label)}</button>)}</div><label className="preference-row" htmlFor="app-zoom"><span>{t('화면 배율')}</span><select id="app-zoom" disabled={busy} value={prefs.zoom} onChange={e=>change({zoom:Number(e.target.value)})}>{[80,90,100,110,125].map(n=><option key={n} value={n}>{n}%</option>)}</select></label></section>
        <section className="preference-section"><h3><FolderOpen size={17}/>{t('결과 저장')}</h3><label className="stacked-label" htmlFor="app-output-folder">{t('자동 저장 폴더')}</label><input id="app-output-folder" disabled={busy||!outputReady} value={folderInput} placeholder={t('프로젝트 내부 폴더')} onChange={e=>setFolderInput(e.target.value)} title={directory||t('프로젝트 내부 폴더')}/><div className="preference-actions"><button id="app-save-output" className="primary" disabled={busy||!outputReady||folderInput.trim()===(directory||'')} onClick={()=>void act(()=>saveFolder(folderInput.trim()||null))}>{t('경로 저장')}</button><button className="secondary" disabled={busy||!outputReady} onClick={()=>void act(choose)}>{t('폴더 선택')}</button><button className="secondary" disabled={busy||!outputReady||!directory} onClick={()=>void act(()=>saveFolder(null))}>{t('기본값 복원')}</button><button className="text-button" disabled={busy||!outputReady} onClick={()=>void act(async()=>{await window.genesis?.openAppFolder('output')})}>{t('폴더 열기')}</button></div><p className="hint">{t('새 결과는 프로젝트에 보관하고 선택한 폴더에도 저장합니다. 기존 결과는 이동하지 않습니다.')}</p><p className="hint">{t('에이전트에게 별도 폴더를 지정하면 해당 작업에만 적용됩니다.')}</p></section>
        <section className="preference-section"><h3><Bell size={17}/>{t('알림')}</h3>{([['completed','작업 완료 알림'],['failed','작업 실패 알림'],['sound','알림 소리']] as const).map(([key,label])=><label className="preference-toggle" key={key}><span>{t(label)}</span><input type="checkbox" id={'notify-'+key} disabled={busy} checked={prefs.notifications[key]} onChange={e=>change({notifications:{...prefs.notifications,[key]:e.target.checked}})}/></label>)}<p className="hint">{t(info?.notificationSupported===false?'이 환경은 시스템 알림을 지원하지 않습니다. 앱 안에서 작업 상태를 확인하세요.':'Windows 알림 설정에 따라 표시나 소리가 제한될 수 있습니다.')}</p><button className="secondary" disabled={busy||!window.genesis||info?.notificationSupported===false} onClick={()=>void act(async()=>{const result=await window.genesis!.notificationTest();setNotice(uiText(result.supported?'알림을 요청했습니다. 표시와 소리는 Windows 알림 설정을 따릅니다.':'시스템 알림을 사용할 수 없습니다.'))})}>{t('알림 시험')}</button></section>
        <p className="hint settings-autosave">{t('설정은 변경 즉시 저장됩니다.')}</p>
      </>}
      {tab==='agent'&&<McpConnectionSettings/>}
      {tab==='about'&&<><div className="about-brand"><GenesisLogo decorative/><div><h2>Genesis</h2><p className="muted">{t('로컬 이미지·영상 제작 스튜디오')}</p></div></div><dl className="about-details"><dt>{t('버전')}</dt><dd>{info?.version||'—'}</dd>{info?.releaseTrack&&<><dt>{t('배포 계열')}</dt><dd>{info.releaseTrack==='base'?t('기본 배포본'):t('확장 배포본')}</dd></>}{info?.buildId&&<><dt>{t('빌드 번호')}</dt><dd>{info.buildId}</dd></>}<dt>{t('빌드 일시')}</dt><dd>{info?.buildTime?new Date(info.buildTime).toLocaleString(prefs.language==='ko'?'ko-KR':'en-US'):t('개발 실행')}</dd></dl><UpdateSettings/><section className="preference-section"><h3>{t('로그 폴더')}</h3><p className="hint">{t('앱 로그에는 시작·종료·알림과 요청 종류·오류 코드만 기록합니다.')}</p><button className="secondary" disabled={busy||!window.genesis} onClick={()=>void act(async()=>{await window.genesis!.openAppFolder('logs')})}>{t('로그 폴더 열기')}</button></section><details className="license-details"><summary>{t('라이선스 안내')}</summary><pre>{info?.licenses||t('라이선스 안내를 읽지 못했습니다.')}</pre></details></>}
      {error&&<p className="error-text" role="alert">{error}</p>}{notice&&<p role="status" className="settings-notice">{notice}</p>}
    </div></div>
  </section></div>
}



